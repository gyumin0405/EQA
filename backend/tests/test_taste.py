"""Taste records, step 1 (docs/taste-design.md): stars as interest, reactions with a line of why."""
import sqlite3
from datetime import date

from fastapi.testclient import TestClient

from eqa import web
from eqa.ingest import ingest
from eqa.store import Store

TODAY = date(2026, 11, 16)


def saved(store, n, title='전시'):
    source = store.source(store.add_source('https://example.org/%d' % n, 's%d' % n, 'portal'))
    return ingest(store, source, {'page_url': 'https://example.org/e/%d' % n, 'title': '%s %d' % (title, n),
                                  'venue': '갤러리 %d' % n, 'start_date': '2026-11-01', 'end_date': '2026-12-31'},
                  today=TODAY)['id']


def kinds(store, include_deleted=False):
    return [(s['exhibition_id'], s['kind'], s['note']) for s in store.taste_signals(include_deleted=include_deleted)]


def test_a_star_is_an_interest_record_and_taking_it_off_withdraws_it(tmp_path):
    store = Store(tmp_path / 'app.db')
    a = saved(store, 1)
    store.set_bookmark(a, True)
    store.set_bookmark(a, True)   # twice: still one record
    assert kinds(store) == [(a, 'interest', '')]
    store.set_bookmark(a, False)
    assert kinds(store) == [] and kinds(store, include_deleted=True) == [(a, 'interest', '')]
    store.close()


def test_one_live_reaction_per_exhibition_and_the_old_one_is_kept_as_history(tmp_path):
    store = Store(tmp_path / 'app.db')
    a = saved(store, 1)
    store.set_reaction(a, 'want')
    store.set_reaction(a, 'liked', '  공간을 비워 둔 게 좋았다 ')
    same = store.set_reaction(a, 'liked', '공간을 비워 둔 게 좋았다')   # same again: no new record
    assert same['kind'] == 'liked' and same['note'] == '공간을 비워 둔 게 좋았다'
    assert kinds(store) == [(a, 'liked', '공간을 비워 둔 게 좋았다')]
    assert len(store.taste_signals(include_deleted=True)) == 2
    store.set_reaction(a, None)
    assert store.reaction(a) is None and kinds(store) == []
    store.close()


def test_a_star_and_a_reaction_are_separate_records(tmp_path):
    store = Store(tmp_path / 'app.db')
    a = saved(store, 1)
    store.set_bookmark(a, True)
    store.set_reaction(a, 'disliked', '너무 시끄러웠다')
    assert sorted(k for _, k, _ in kinds(store)) == ['disliked', 'interest']
    store.close()


def test_records_outlive_the_exhibition_and_follow_a_merge(tmp_path):
    store = Store(tmp_path / 'app.db')
    a, b, c = saved(store, 1, '남는 전시'), saved(store, 2, '합쳐질 전시'), saved(store, 3, '빠질 전시')
    store.set_reaction(a, 'want')
    store.set_reaction(b, 'liked', '좋았다')
    store.set_bookmark(b, True)
    store.absorb_exhibition(a, b)
    live = kinds(store)
    assert (a, 'liked', '좋았다') in live and (a, 'interest', '') in live
    assert [k for i, k, _ in live if i == a and k in ('liked', 'disliked', 'want')] == ['liked']
    store.set_reaction(c, 'disliked', '별로')
    store.remove_exhibition(c, 'not_an_exhibition')
    gone = [s for s in store.taste_signals() if s['kind'] == 'disliked'][0]
    assert gone['exhibition_id'] is None and gone['title'] == '빠질 전시 3' and gone['note'] == '별로'
    store.close()


def test_stars_given_before_taste_records_become_interest(tmp_path):
    path = tmp_path / 'app.db'
    Store(path).close()
    db = sqlite3.connect(path)
    db.execute("INSERT INTO exhibitions (title, venue_name, status, bookmarked_at, created_at, updated_at) "
               "VALUES ('예전 별표', '갤러리', 'candidate', '2026-11-05T00:00:00+00:00', 'x', 'x')")
    db.execute('PRAGMA user_version=8')   # as before taste records (v9) and principles (v10)
    db.execute('DROP TABLE taste_signals')
    db.execute('DROP TABLE taste_principles')
    db.execute('DROP TABLE taste_profiles')
    db.execute('DROP TABLE taste_rejections')
    db.execute('ALTER TABLE curator_messages DROP COLUMN taste_suggestion')
    db.execute('ALTER TABLE curator_messages DROP COLUMN taste_signal_id')
    db.commit()
    db.close()
    store = Store(path)
    assert [(s['title'], s['kind'], s['origin']) for s in store.taste_signals()] == [('예전 별표', 'interest', 'star')]
    store.close()


def test_the_sheet_sets_and_clears_a_reaction(tmp_path):
    store = Store(tmp_path / 'app.db')
    a = saved(store, 1)
    web.app.dependency_overrides[web.store] = lambda: store
    try:
        client = TestClient(web.app)
        path = '/api/exhibitions/%d' % a
        assert client.get(path).json()['reaction'] is None
        body = client.put(path + '/reaction', json={'kind': 'liked', 'note': '조용해서 좋았다'}).json()
        assert body['reaction']['kind'] == 'liked' and body['reaction']['note'] == '조용해서 좋았다' and body['pages']
        assert client.put(path + '/reaction', json={'kind': 'love'}).status_code == 422
        assert client.put('/api/exhibitions/99999/reaction', json={'kind': 'liked'}).status_code == 404
        assert [s['kind'] for s in client.get('/api/taste/signals').json()] == ['liked']
        assert client.delete(path + '/reaction').json()['reaction'] is None
    finally:
        web.app.dependency_overrides.clear()
        store.close()


def test_principles_are_written_ordered_edited_and_deleted_with_undo(tmp_path):
    store = Store(tmp_path / 'app.db')
    a = store.add_principle(' 대형 몰입형 미디어아트는 빼 줘 ')
    b = store.add_principle('작은 대안공간 개인전을 먼저')
    assert [p['text'] for p in store.principles()] == ['대형 몰입형 미디어아트는 빼 줘', '작은 대안공간 개인전을 먼저']
    store.order_principles([b, a])
    assert [p['id'] for p in store.principles()] == [b, a]
    assert store.update_principle(a, '몰입형 미디어아트는 빼 줘')
    store.set_principle_deleted(b, True)
    assert [p['text'] for p in store.principles()] == ['몰입형 미디어아트는 빼 줘']
    store.set_principle_deleted(b, False)
    assert [p['id'] for p in store.principles()] == [b, a]
    c = store.add_principle('새 원칙')   # a new one goes last
    assert store.principles()[-1]['id'] == c
    for bad in (lambda: store.add_principle('  '), lambda: store.order_principles([a, b])):
        try:
            bad()
            raise AssertionError('should refuse')
        except ValueError:
            pass
    store.close()


def test_a_free_note_is_a_record_without_an_exhibition(tmp_path):
    store = Store(tmp_path / 'app.db')
    note = store.add_note('빛을 쓰는 설치가 좋다')
    assert kinds(store) == [(None, 'note', '빛을 쓰는 설치가 좋다')]
    assert store.set_note_deleted(note, True) and kinds(store) == []
    assert store.set_note_deleted(note, False) and len(kinds(store)) == 1
    a = saved(store, 1)
    store.set_reaction(a, 'liked')
    reaction = store.reaction(a)['id']
    assert not store.set_note_deleted(reaction, True)   # reactions change on their exhibition
    store.close()


def test_the_taste_page_api_and_its_markdown(tmp_path):
    store = Store(tmp_path / 'app.db')
    a = saved(store, 1, '조용한 회화')
    store.set_reaction(a, 'liked', '여백이 좋았다')
    web.app.dependency_overrides[web.store] = lambda: store
    try:
        client = TestClient(web.app)
        page = client.post('/api/taste/principles', json={'text': '작은 공간을 먼저'}).json()
        first = page['principles'][0]['id']
        page = client.post('/api/taste/principles', json={'text': '미디어아트는 빼 줘'}).json()
        second = page['principles'][1]['id']
        assert client.post('/api/taste/principles', json={'text': ' '}).status_code == 422
        page = client.put('/api/taste/principles/order', json={'ids': [second, first]}).json()
        assert [p['id'] for p in page['principles']] == [second, first]
        assert client.put('/api/taste/principles/order', json={'ids': [first]}).status_code == 409
        assert client.put('/api/taste/principles/%d' % first, json={'text': '작은 대안공간을 먼저'}).status_code == 200
        assert client.put('/api/taste/principles/99999', json={'text': 'x'}).status_code == 404
        page = client.delete('/api/taste/principles/%d' % second).json()
        assert [p['text'] for p in page['principles']] == ['작은 대안공간을 먼저']
        client.post('/api/taste/principles/%d/restore' % second)
        page = client.post('/api/taste/notes', json={'text': '빛을 쓰는 설치'}).json()
        note = [s for s in page['signals'] if s['kind'] == 'note'][0]['id']
        assert {s['kind'] for s in page['signals']} == {'note', 'liked'}
        assert client.delete('/api/taste/notes/%d' % note).status_code == 200
        assert client.post('/api/taste/notes/%d/restore' % note).status_code == 200
        response = client.get('/api/taste/export.md')
        text = response.text
        assert response.headers['content-type'].startswith('text/markdown')
        assert text.index('1. 미디어아트는 빼 줘') < text.index('2. 작은 대안공간을 먼저')
        assert '**좋았음** 조용한 회화 1 — 갤러리 1: 여백이 좋았다' in text and '**메모** 빛을 쓰는 설치' in text
    finally:
        web.app.dependency_overrides.clear()
        store.close()


# step 3: the summary -------------------------------------------------------------------------
from datetime import datetime, timedelta, timezone  # noqa: E402

from eqa import taste  # noqa: E402


def records(store, n=3):
    ids = [saved(store, i + 1, '전시') for i in range(n)]
    for i in ids:
        store.set_reaction(i, 'liked', '조용해서 좋았다')
    return [store.reaction(i)['id'] for i in ids]


def test_a_claim_counts_only_with_live_records_and_never_repeats_a_principle(tmp_path):
    store = Store(tmp_path / 'app.db')
    s1, s2, s3 = records(store)
    store.add_principle('대형 미디어아트는 빼 줘')
    result = taste.accept(store, [
        {'text': '조용한 회화를 좋아하는 것 같음', 'basis': [s1, 's%d' % s2, 99999]},
        {'text': '근거 없는 주장', 'basis': [99999]},
        {'text': '대형 미디어아트는 빼 줘', 'basis': [s3]},
        {'text': '조용한  회화를 좋아하는 것 같음!', 'basis': [s3]},
        {'text': '', 'basis': [s1]},
    ])
    assert result['saved'] == 1
    assert sorted(d['reason'] for d in result['dropped']) == ['duplicate', 'empty', 'no_basis', 'repeats_a_principle']
    claims = taste.current(store)['claims']
    assert claims == [{'id': 't1', 'text': '조용한 회화를 좋아하는 것 같음', 'basis': [s1, s2]}]
    rejection = taste.reject(store, 't1')                  # a plain delete: undo puts it back,
    assert taste.current(store)['claims'] == []
    assert taste.unreject(store, rejection) and taste.current(store)['claims'][0]['text'] == '조용한 회화를 좋아하는 것 같음'
    taste.reject(store, 't1')                              # and the agent may say it again later
    assert 'rejected_claims' not in taste.for_agent(store)
    assert taste.accept(store, [{'text': '조용한 회화를 좋아하는 것 같음', 'basis': [s1]}])['saved'] == 1
    store.close()


def test_nothing_valid_leaves_the_current_summary_alone(tmp_path):
    store = Store(tmp_path / 'app.db')
    s1, _, _ = records(store)
    taste.accept(store, [{'text': '첫 요약', 'basis': [s1]}])
    assert taste.accept(store, [{'text': '근거 없음', 'basis': []}])['saved'] == 0
    assert taste.current(store)['claims'][0]['text'] == '첫 요약'
    store.close()


def test_the_summary_is_due_after_enough_changes_and_not_while_running_or_just_failed(tmp_path):
    store = Store(tmp_path / 'app.db')
    a, b = saved(store, 1), saved(store, 2)
    store.set_reaction(a, 'liked')
    store.set_reaction(b, 'disliked')
    assert not taste.due(store)                       # two records: too few
    store.add_note('빛을 쓰는 설치')
    assert taste.due(store)
    run = store.start_run('taste')
    assert not taste.due(store)                       # one at a time
    store.finish_run(run, 'failed', error='x')
    assert not taste.due(store)                       # just failed: wait
    later = datetime.now(timezone.utc) + taste.FAILED_PAUSE + timedelta(minutes=1)
    assert taste.due(store, at=later)
    taste.accept(store, [{'text': '빛을 쓰는 설치에 끌림', 'basis': [store.taste_signals()[0]['id']]}])
    assert taste.changes_since(store) == 0 and not taste.due(store)
    store.set_reaction(a, 'want')                     # withdraw + add = 2 changes
    assert taste.changes_since(store) == 2 and not taste.due(store)
    store.add_note('작은 공간')
    assert taste.due(store, at=later)                 # (the failed run above is still recent)
    store.close()


def test_revert_goes_back_one_summary_and_is_not_rewritten_at_once(tmp_path):
    store = Store(tmp_path / 'app.db')
    s1, s2, s3 = records(store)
    taste.accept(store, [{'text': '첫 요약', 'basis': [s1]}])
    taste.accept(store, [{'text': '둘째 요약', 'basis': [s2]}, {'text': '첫 요약', 'basis': [s1]}])
    page = taste.view(store)
    assert [(c['text'], c['new']) for c in page['claims']] == [('둘째 요약', True), ('첫 요약', False)]
    assert page['can_revert'] and page['claims'][0]['evidence'][0]['kind'] == 'liked'
    assert taste.revert(store)
    assert [c['text'] for c in taste.current(store)['claims']] == ['첫 요약']
    assert not taste.revert(store)                    # nothing before the first
    assert taste.changes_since(store) == 0            # adopted again now
    store.close()


def test_a_claim_taken_as_a_principle_leaves_the_summary(tmp_path):
    store = Store(tmp_path / 'app.db')
    s1, _, _ = records(store)
    taste.accept(store, [{'text': '작은 공간의 개인전을 먼저 봄', 'basis': [s1]}, {'text': '다른 주장', 'basis': [s1]}])
    assert taste.to_principle(store, 't1')
    assert [p['text'] for p in store.principles()] == ['작은 공간의 개인전을 먼저 봄']
    assert [(c['id'], c['text']) for c in taste.current(store)['claims']] == [('t1', '다른 주장')]
    store.close()


def test_taste_runs_are_a_run_kind_and_old_databases_migrate(tmp_path):
    path = tmp_path / 'app.db'
    Store(path).close()
    db = sqlite3.connect(path)
    assert "'taste'" in db.execute("SELECT sql FROM sqlite_master WHERE name='runs'").fetchone()[0]
    db.close()
    store = Store(path)
    run = store.start_run('taste')
    assert store.run(run)['kind'] == 'taste'
    assert store.db.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
    store.close()


def test_summary_api_and_the_automatic_trigger(tmp_path, monkeypatch):
    store = Store(tmp_path / 'app.db')
    s1, s2, _ = records(store)
    started = []
    monkeypatch.setattr(web.runs, 'taste', lambda: started.append(1) or 7)
    monkeypatch.setattr(web, 'hermes_missing', lambda: None)
    monkeypatch.setattr(web.config, 'TASTE_AUTO', True)
    web.app.dependency_overrides[web.store] = lambda: store
    try:
        client = TestClient(web.app)
        assert client.post('/api/taste/notes', json={'text': '빛을 쓰는 설치'}).status_code == 201
        assert started == [1]                          # 4 records, 4 changes: written again on its own
        assert client.post('/api/taste/summary/refresh').json() == {'run_id': 7}
        taste.accept(store, [{'text': '조용한 회화', 'basis': [s1]}])
        taste.accept(store, [{'text': '여백 있는 설치', 'basis': [s2]}])
        page = client.get('/api/taste').json()
        assert page['summary']['claims'][0]['text'] == '여백 있는 설치' and page['summary']['dropped'] == ['조용한 회화']
        rejected = client.post('/api/taste/claims/t1/reject').json()
        assert rejected['summary']['claims'] == [] and 'rejected' not in rejected['summary']
        undone = client.delete('/api/taste/rejections/%d' % rejected['rejection_id']).json()
        assert [c['text'] for c in undone['summary']['claims']] == ['여백 있는 설치']
        assert client.post('/api/taste/claims/t9/reject').status_code == 404
        page = client.post('/api/taste/summary/revert').json()
        assert [c['text'] for c in page['summary']['claims']] == ['조용한 회화']
        assert client.post('/api/taste/summary/revert').status_code == 409
        page = client.post('/api/taste/claims/t1/principle').json()
        assert page['principles'][0]['text'] == '조용한 회화' and page['summary']['claims'] == []
    finally:
        web.app.dependency_overrides.clear()
        store.close()
