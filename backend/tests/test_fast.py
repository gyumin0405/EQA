from datetime import date

import pytest

from eqa import fast, runner
from eqa.store import Store

TODAY = date(2026, 11, 1)
SCRIPT = '''
import json, sys
ITEMS = [{"title": "오윤", "page_url": "https://example.org/e/%EC%98%A4%EC%9C%A4"},
         {"title": "조숙진", "page_url": "https://example.org/e/2", "start_date": "2026-10-01",
          "end_date": "2026-12-01", "description": "소개"}]
if sys.argv[1:2] == ["list"]:
    print(json.dumps(ITEMS))
elif sys.argv[1:2] == ["detail"]:
    print(json.dumps({"title": "오윤", "page_url": sys.argv[2], "start_date": "2026-10-02",
                      "end_date": "2026-11-30", "description": "상세"}))
'''


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, 'SKILLS', tmp_path)
    folder = tmp_path / 'venue-x' / 'scripts'
    folder.mkdir(parents=True)
    (folder / 'extract.py').write_text(SCRIPT, encoding='utf-8')
    store = Store(tmp_path / 'app.db')
    source_id = store.add_source('https://example.org/', '예시 갤러리', 'venue_site')
    store.update_source(source_id, skill_name='venue-x', status='active')
    yield store, source_id
    store.close()


def test_fast_check_saves_new_and_fetches_detail_only_when_needed(setup):
    store, source_id = setup
    result = fast.check(store, source_id, today=TODAY)
    assert result['ok'] and result['mode'] == 'list' and result['new'] == 2
    titles = {e['title']: e for e in store.exhibitions()}
    assert titles['오윤']['description'] == '상세' and titles['오윤']['venue'] == '예시 갤러리'
    again = fast.check(store, source_id, today=TODAY)
    assert again['new'] == 0   # percent-encoded and plain spellings are one page


def test_broken_script_is_never_read_as_nothing_new(setup):
    store, source_id = setup
    (runner.SKILLS / 'venue-x' / 'scripts' / 'extract.py').write_text('print("[]")', encoding='utf-8')
    result = fast.check(store, source_id, today=TODAY)
    assert result == {'ok': False, 'needs_repair': True, 'error': 'script returned no exhibitions'}
    assert store.source(source_id)['status'] == 'broken'


class SaysNotAnExhibition:
    def is_other_than_exhibition(self, item):
        return 0.95 if item['title'] == '오윤' else 0.0

    def outside_seoul(self, item):
        return 0.0

    def same_exhibition(self, a, b):
        return 0.0


def test_skipped_pages_are_not_judged_again(setup):
    store, source_id = setup
    first = fast.check(store, source_id, judge=SaysNotAnExhibition(), today=TODAY)
    assert [r['status'] for r in first['results']].count('skipped') == 1
    assert fast.check(store, source_id, judge=SaysNotAnExhibition(), today=TODAY)['new'] == 0
