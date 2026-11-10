from datetime import date

import pytest

from eqa.ingest import ingest
from eqa.store import Store

TODAY = date(2026, 11, 1)


class FakeJudge:
    def __init__(self, same=0.0, other=0.0):
        self.same, self.other, self.asked = same, other, []

    def same_exhibition(self, a, b):
        self.asked.append(('same', a['title'], b['title']))
        return self.same

    def is_other_than_exhibition(self, item):
        return self.other


class FakeMap:
    """places.locate stand-in: a fixed answer, and a record of what was looked up."""
    def __init__(self, region=None, address='서울 중구 덕수궁길 61'):
        self.region, self.address, self.asked = region, address, []

    def __call__(self, name):
        self.asked.append(name)
        return {'region': self.region, 'address': self.address, 'by': 'kakao'} if self.region else None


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
    result = ingest(store, source(store), reading(end_date=''), today=TODAY)   # a start without an end
    item = store.exhibition(result['id'])
    assert item['status'] == 'proposed' and item['review_reasons'] == ['period_incomplete']


def test_no_period_at_all_is_permanent_for_a_month(store):
    """2026-11-01, the user: 상설·상시 displays print no period; list them for a month from the sighting."""
    result = ingest(store, source(store), reading(title='야외조각전시', start_date='', end_date=''), today=TODAY)
    item = store.exhibition(result['id'])
    assert item['status'] == 'candidate' and item['permanent']
    assert (item['start_date'], item['start_date_assumed'], item['end_date']) == ('2026-11-01', True, '2026-12-01')


def test_permanent_display_seen_again_runs_another_month(store):
    from datetime import timedelta
    from eqa import fast
    src = source(store)
    saved = ingest(store, src, reading(start_date='', end_date=''), today=TODAY)
    later = TODAY + timedelta(days=20)
    ingest(store, source(store, name='culture'), reading(start_date='', end_date='', page_url='https://example.org/e/4'),
           today=later)
    assert store.exhibition(saved['id'])['end_date'] == '2026-12-21'
    with store.write():
        store.extend_permanent(saved['id'], '2027-01-15')
    assert store.exhibition(saved['id'])['end_date'] == '2027-01-15'


def test_title_calling_itself_permanent_keeps_its_printed_end(store):
    result = ingest(store, source(store), reading(title='레픽 아나돌의 최초 상설전시', end_date='2099-12-31'), today=TODAY)
    item = store.exhibition(result['id'])
    assert item['permanent'] and item['end_date'] == '2099-12-31'


def test_script_path_screens_kind(store):
    src = source(store)
    assert ingest(store, src, reading(), judge=FakeJudge(other=0.9), check_kind=True,
                  today=TODAY)['reason'] == 'not_an_exhibition'


def test_address_in_the_text_places_the_venue(store):
    result = ingest(store, source(store), reading(venue='호암미술관', description='경기도 용인시 처인구 에버랜드로 562번길 38'),
                    locate=FakeMap('seoul'), today=TODAY)
    assert result['reason'] == 'outside_seoul'
    venue = store.venue_for('호암미술관')
    assert (venue['region'], venue['region_by']) == ('outside', 'address')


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


def test_venue_site_branch_outside_seoul_is_skipped_and_remembered(store):
    """2026-11-01: the MMCA site lists 과천 and 청주; venue sites are placed too, by the map."""
    src = source(store, kind='venue_site', name='mmca')
    first_map = FakeMap('outside', '경기 과천시 광명로 313')
    assert ingest(store, src, reading(venue='국립현대미술관 과천'), locate=first_map, today=TODAY)['reason'] == 'outside_seoul'
    venue = store.venue_for('국립현대미술관 과천')
    assert (venue['region'], venue['region_by'], venue['address']) == ('outside', 'kakao', '경기 과천시 광명로 313')

    second_map = FakeMap('seoul')
    again = ingest(store, src, reading(venue='국립현대미술관 과천', page_url='https://example.org/e/2'),
                   locate=second_map, today=TODAY)
    assert again['reason'] == 'outside_seoul' and second_map.asked == []


def test_venue_is_looked_up_once_and_unknown_stays_listed(store):
    src = source(store)
    found = FakeMap('seoul')
    ingest(store, src, reading(), locate=found, today=TODAY)
    ingest(store, src, reading(title='다른 전시', page_url='https://example.org/e/2'), locate=found, today=TODAY)
    assert found.asked == ['서울시립미술관']

    nowhere = FakeMap(None)
    result = ingest(store, src, reading(venue='합', page_url='https://example.org/e/3'), locate=nowhere, today=TODAY)
    assert result['status'] == 'new' and store.venue_for('합')['region'] is None


def test_the_users_choice_is_not_replaced_by_a_lookup(store):
    venue = store.venue_for('박서보미술관')
    with store.write():
        store.set_venue_region(venue['id'], 'seoul', 'user')
        store.set_venue_region(venue['id'], 'outside', 'osm')
    assert store.venue(venue['id'])['region'] == 'seoul'


def test_exhibitions_at_a_venue_placed_outside_are_hidden_not_deleted(store):
    from eqa import views
    saved = ingest(store, source(store), reading(), today=TODAY)
    with store.write():
        store.set_venue_region(store.venue_for('서울시립미술관')['id'], 'outside', 'user')
    assert views.exhibitions(store, 'now', TODAY) == []
    assert store.exhibition(saved['id'])['status'] == 'candidate'


def test_same_exhibition_under_a_branch_name_is_one(store):
    """2026-11-01: '신한갤러리' and '신한갤러리_역삼' held one exhibition twice."""
    first = ingest(store, source(store), reading(venue='신한갤러리'), today=TODAY)
    second = ingest(store, source(store, name='culture'),
                    reading(venue='신한갤러리_역삼', title='《오윤》', page_url='https://example.org/e/9'), today=TODAY)
    assert second == {'status': 'merged', 'id': first['id'], 'reason': 'same_metadata'}
    assert store.venue_for('신한갤러리')['id'] != store.venue_for('신한갤러리_역삼')['id']   # places stay apart


def test_rekey_joins_rooms_of_one_venue_and_remove_skips_its_pages(store):
    src = source(store)
    # Rows written under the earlier key rule: a floor of the museum was its own venue.
    with store.write():
        store.db.execute("INSERT INTO venues (id, name, created_at) VALUES (90, '소마미술관 1관', 'x')")
        store.db.execute("INSERT INTO venue_keys (key, venue_id) VALUES ('소마미술관1관', 90)")
    lobby = ingest(store, src, reading(venue='소마미술관'), today=TODAY)
    with store.write():
        store.db.execute('UPDATE exhibitions SET venue_id=90 WHERE id=?', (lobby['id'],))
    assert store.rekey_venues() == [('소마미술관 1관', ['소마미술관'])]
    assert store.exhibition(lobby['id'])['venue_id'] == 90

    store.remove_exhibition(lobby['id'], 'outside_seoul')
    assert store.exhibition(lobby['id']) is None
    assert store.skipped_pages(src['id']) == {'https://example.org/e/1'}


def test_same_period_elsewhere_is_asked_about(store):
    """2026-11-01: 《시선의 결》 at two spellings of one place stayed two exhibitions."""
    first = ingest(store, source(store), reading(venue='노원아트뮤지엄 노원 문화예술회관', title='자치구 협력전시 《SeMA Collection: 시선의 결》'),
                   today=TODAY)
    judge = FakeJudge(same=0.95)
    second = ingest(store, source(store, name='culture'),
                    reading(venue='노원문화예술회관', title='서울시립미술관 & 노원문화재단 협력전시 《SeMA Collection: 시선의 결》',
                            page_url='https://example.org/e/7'), judge=judge, check_kind=True, today=TODAY)
    assert second == {'status': 'merged', 'id': first['id'], 'reason': 'judged_same'}


def test_a_leading_place_tag_names_the_venue(store):
    ingest(store, source(store), reading(venue='서울공예박물관', title='안동별궁, 시간의 겹'), today=TODAY)
    tagged = ingest(store, source(store, name='culture'), reading(venue='', title='[서울공예박물관] 공예협력전시 [안동별궁, 시간의 겹]',
                    page_url='https://example.org/e/8', start_date='2026-04-28'), today=TODAY)
    assert store.exhibition(tagged['id'])['venue'] == '서울공예박물관'


def test_absorbing_shows_the_title_without_a_place_tag(store):
    a = ingest(store, source(store), reading(title='[서울기록원] 전시 [어느 도시의 탑승록]', venue='서울기록원'), today=TODAY)
    b = ingest(store, source(store, name='visit'), reading(title='서울기록원 전시 : 어느 도시의 탑승록', venue='서울기록원',
               page_url='https://example.org/e/5', start_date='2026-10-02'), today=TODAY)
    store.absorb_exhibition(a['id'], b['id'])
    kept = store.exhibition(a['id'])
    assert kept['title'] == '서울기록원 전시 : 어느 도시의 탑승록'
    assert '[서울기록원] 전시 [어느 도시의 탑승록]' in kept['title_aliases']


def test_address_the_source_prints_is_kept_with_its_point(store):
    src = source(store)
    asked = []

    def point(address):
        asked.append(address)
        return 37.5727, 126.9881

    ingest(store, src, reading(venue='낙원412', address='서울 종로구 삼일대로 428, 낙원상가 412호'),
           locate=FakeMap(None), point=point, today=TODAY)
    venue = store.venue_for('낙원412')
    assert (venue['region'], venue['region_by'], venue['address']) == ('seoul', 'address', '서울 종로구 삼일대로 428')
    assert (venue['lat'], venue['lng']) == (37.5727, 126.9881) and asked == ['서울 종로구 삼일대로 428']
