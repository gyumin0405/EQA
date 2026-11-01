from datetime import date

import pytest

from eqa.ingest import ingest
from eqa.store import Store

TODAY = date(2026, 11, 1)


class FakeJudge:
    def __init__(self, same=0.0, other=0.0, outside=0.0):
        self.same, self.other, self.outside, self.asked = same, other, outside, []

    def same_exhibition(self, a, b):
        self.asked.append(('same', a['title'], b['title']))
        return self.same

    def is_other_than_exhibition(self, item):
        return self.other

    def outside_seoul(self, item):
        return self.outside


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / 'app.db')
    yield s
    s.close()


def source(store, kind='portal', name='artbava'):
    return store.source(store.add_source('https://example.org/' + name, name, kind))


def reading(**kw):
    return {'page_url': 'https://example.org/e/1', 'title': '오윤', 'venue': '서울시립미술관',
            'start_date': '2026-10-01', 'end_date': '2026-12-01', 'description': '소개', **kw}


def test_whole_reading_is_auto_registered(store):
    result = ingest(store, source(store), reading(), today=TODAY)
    assert result['status'] == 'new' and result['auto_registered']
    item = store.exhibition(result['id'])
    assert item['status'] == 'candidate' and item['auto_registered_at']


def test_same_page_again_is_known_and_fills_real_start(store):
    src = source(store)
    first = ingest(store, src, reading(start_date=''), today=TODAY)
    assert store.exhibition(first['id'])['start_date_assumed']
    again = ingest(store, src, reading(), today=TODAY)
    assert again == {'status': 'known', 'id': first['id']}
    item = store.exhibition(first['id'])
    assert item['start_date'] == '2026-10-01' and not item['start_date_assumed']


def test_percent_encoded_page_is_the_same_page(store):
    src = source(store)
    first = ingest(store, src, reading(page_url='https://example.org/e/오윤'), today=TODAY)
    again = ingest(store, src, reading(page_url='https://example.org/e/%EC%98%A4%EC%9C%A4'), today=TODAY)
    assert again['status'] == 'known' and again['id'] == first['id']


def test_other_source_same_metadata_merges(store):
    first = ingest(store, source(store), reading(), today=TODAY)
    other = ingest(store, source(store, 'venue_site', 'sema'), reading(page_url='https://sema.example/1'), today=TODAY)
    assert other == {'status': 'merged', 'id': first['id'], 'reason': 'same_metadata'}


def test_judge_decides_same_under_another_title(store):
    first = ingest(store, source(store), reading(title='조숙진: 지나가는 자리'), today=TODAY)
    judge = FakeJudge(same=0.9)
    other = ingest(store, source(store, 'venue_site', 'sema'),
                   reading(page_url='https://sema.example/2', title='한국 대표 조각가전 조숙진 지나가는 자리',
                           start_date='2026-09-20'), judge=judge, today=TODAY)
    assert other['status'] == 'merged' and other['id'] == first['id']
    assert store.exhibition(first['id'])['title_aliases'] == ['한국 대표 조각가전 조숙진 지나가는 자리']


def test_ended_and_deleted_are_not_saved(store):
    src = source(store)
    assert ingest(store, src, reading(end_date='2026-10-31'), today=TODAY)['reason'] == 'already_ended'
    first = ingest(store, src, reading(), today=TODAY)
    store.delete_exhibition(first['id'])
    again = ingest(store, source(store, 'venue_site', 'sema'), reading(page_url='https://sema.example/1'), today=TODAY)
    assert again == {'status': 'skipped', 'reason': 'dismissed_before'}


def test_incomplete_period_waits_for_review(store):
    result = ingest(store, source(store), reading(start_date='', end_date=''), today=TODAY)
    item = store.exhibition(result['id'])
    assert item['status'] == 'proposed' and item['review_reasons'] == ['period_incomplete']


def test_script_path_screens_kind_and_region(store):
    src = source(store)
    assert ingest(store, src, reading(), judge=FakeJudge(other=0.9), check_kind=True,
                  today=TODAY)['reason'] == 'not_an_exhibition'
    assert ingest(store, src, reading(), judge=FakeJudge(outside=0.9), check_kind=True,
                  today=TODAY)['reason'] == 'outside_seoul'


def test_private_urls_are_refused(store):
    with pytest.raises(ValueError):
        ingest(store, source(store), reading(page_url='http://127.0.0.1/x'), today=TODAY)


def test_same_page_saved_meanwhile_is_not_duplicated(store):
    """2026-11-01: a scheduled and a manual check raced while the judge was being asked."""
    src = source(store)

    class RacingJudge(FakeJudge):
        def is_other_than_exhibition(self, item):
            ingest(store, src, reading(), today=TODAY)   # the other check saves the page now
            return 0.0

    first = ingest(store, src, reading(), judge=RacingJudge(), check_kind=True, today=TODAY)
    assert first['status'] == 'known'
    assert len(store.exhibitions()) == 1
