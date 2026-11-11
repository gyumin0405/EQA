from datetime import date

from fastapi.testclient import TestClient

from eqa import web
from eqa.ingest import ingest
from eqa.store import Store


def test_actions_on_an_exhibition_return_the_detail_the_sheet_shows(tmp_path):
    """2026-11-01: '확인했어요' returned the raw row; the sheet read its missing pages and went blank."""
    store = Store(tmp_path / 'app.db')
    source = store.source(store.add_source('https://example.org/a', 'a', 'portal'))
    saved = ingest(store, source, {'page_url': 'https://example.org/e/1', 'title': '오윤', 'venue': '서울시립미술관',
                                   'start_date': '2026-10-01', 'end_date': '2026-12-01'}, today=date(2026, 11, 1))
    web.app.dependency_overrides[web.store] = lambda: store
    try:
        client = TestClient(web.app)
        detail = client.get('/api/exhibitions/%d' % saved['id']).json()
        reviewed = client.post('/api/exhibitions/%d/reviewed' % saved['id']).json()
        assert set(detail) <= set(reviewed) and reviewed['pages'] and reviewed['reviewed_at']
        assert client.post('/api/exhibitions/99999/reviewed').status_code == 404
    finally:
        web.app.dependency_overrides.clear()
        store.close()


def test_the_user_sets_how_often_a_source_is_looked_at_again(tmp_path):
    store = Store(tmp_path / 'app.db')
    source_id = store.add_source('https://example.org/a', 'a', 'portal')
    web.app.dependency_overrides[web.store] = lambda: store
    try:
        client = TestClient(web.app)
        assert client.patch('/api/sources/%d' % source_id, json={'schedule_days': 3}).json()['schedule_days'] == 3
        assert store.source(source_id)['schedule_days'] == 3
        assert client.patch('/api/sources/%d' % source_id, json={'schedule_days': 0}).status_code == 422
        assert client.patch('/api/sources/99999', json={'schedule_days': 3}).status_code == 404
    finally:
        web.app.dependency_overrides.clear()
        store.close()


def test_a_starred_exhibition_is_kept_and_a_new_one_is_marked_until_opened(tmp_path):
    store = Store(tmp_path / 'app.db')
    source = store.source(store.add_source('https://example.org/a', 'a', 'portal'))
    saved = ingest(store, source, {'page_url': 'https://example.org/e/1', 'title': '오윤', 'venue': '서울시립미술관',
                                   'start_date': '2026-10-01', 'end_date': '2026-12-01'}, today=date(2026, 11, 1))
    web.app.dependency_overrides[web.store] = lambda: store
    try:
        client = TestClient(web.app)
        path = '/api/exhibitions/%d' % saved['id']
        assert client.get(path).json()['new'] is True
        client.post(path + '/opened')
        assert client.get(path).json()['new'] is False
        assert client.get('/api/bookmarks').json() == []
        assert client.put(path + '/bookmark').json()['bookmarked'] is True
        assert [x['id'] for x in client.get('/api/bookmarks').json()] == [saved['id']]
        assert client.delete(path + '/bookmark').json()['bookmarked'] is False
        assert client.get('/api/bookmarks').json() == []
        assert client.put('/api/exhibitions/99999/bookmark').status_code == 404
    finally:
        web.app.dependency_overrides.clear()
        store.close()
