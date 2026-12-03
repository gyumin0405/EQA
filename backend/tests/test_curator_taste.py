"""Taste in the curator (docs/taste-design.md, step 4): principles and summary in its instructions,
[p]/[t] citations checked against what it was shown, and the offer to keep a taste from the chat."""
from fastapi.testclient import TestClient

from eqa import curator, taste, web
from eqa.store import Store


def test_the_instructions_carry_principles_and_summary_with_their_ids(tmp_path):
    store = Store(tmp_path / 'app.db')
    plain = curator.system_text(taste=curator.taste_snapshot(store))
    assert "The user's taste" not in plain and 'TASTE:' in plain        # nothing to show, offer still on
    principle = store.add_principle('대형 미디어아트는 빼 줘')
    note = store.add_note('빛을 쓰는 설치가 좋다')
    taste.accept(store, [{'text': '빛과 공간을 쓰는 설치에 관심', 'basis': [note]}])
    snap = curator.taste_snapshot(store)
    assert snap == {'principles': [{'id': 'p%d' % principle, 'text': '대형 미디어아트는 빼 줘'}],
                    'claims': [{'id': 't1', 'text': '빛과 공간을 쓰는 설치에 관심'}]}
    text = curator.system_text(taste=snap)
    assert '[p%d] 대형 미디어아트는 빼 줘' % principle in text and '[t1] 빛과 공간을 쓰는 설치에 관심' in text
    assert text.index('[p%d]' % principle) < text.index('[t1]')
    store.close()


def test_taste_citations_count_only_if_they_were_shown(tmp_path):
    store = Store(tmp_path / 'app.db')
    snap = {'principles': [{'id': 'p4', 'text': '작은 공간을 먼저'}], 'claims': [{'id': 't1', 'text': '조용한 회화에 관심'}]}
    text, cites = curator.check_citations(store, '조용한 쪽으로 골랐습니다 [t1, p4]. 이건 [t9] 아닙니다 [p1].', snap)
    assert text == '조용한 쪽으로 골랐습니다 [t1, p4]. 이건  아닙니다 .'
    assert [(c['id'], c['kind'], c['title'], c['passage']) for c in cites] == [
        ('t1', 'taste', '취향 요약', '조용한 회화에 관심'), ('p4', 'taste', '내 원칙', '작은 공간을 먼저')]
    assert curator.check_citations(store, '[t1]')[0] == ''              # no snapshot: no taste citations
    store.close()


def test_the_taste_line_is_taken_out_of_the_answer():
    answer = '이런 전시가 있습니다 [c3].\n\nTASTE: 조용한 회화 전시가 좋다'
    assert curator.taste_suggestion(answer) == ('이런 전시가 있습니다 [c3].', '조용한 회화 전시가 좋다')
    assert curator.taste_suggestion('**TASTE:** “사진전이 좋다”')[1] == '사진전이 좋다'
    assert curator.taste_suggestion('취향 이야기는 없습니다.') == ('취향 이야기는 없습니다.', None)


def test_keeping_a_suggested_taste_makes_one_chat_note_and_can_be_taken_back(tmp_path):
    store = Store(tmp_path / 'app.db')
    thread = curator.new_thread(store, '조용한 회화가 좋아. 추천해줘')
    curator.add_message(store, thread, 'user', '조용한 회화가 좋아. 추천해줘')
    curator.add_message(store, thread, 'assistant', '답', taste_suggestion='조용한 회화 전시가 좋다')
    curator.add_message(store, thread, 'assistant', '취향 없는 답')
    offered, plain = [m['id'] for m in curator.thread(store, thread)['messages'] if m['role'] == 'assistant']
    web.app.dependency_overrides[web.store] = lambda: store
    try:
        client = TestClient(web.app)
        body = client.put('/api/curator/messages/%d/taste' % offered).json()
        kept = [m for m in body['messages'] if m['id'] == offered][0]
        assert kept['taste_signal_id'] and kept['taste_suggestion'] == '조용한 회화 전시가 좋다'
        client.put('/api/curator/messages/%d/taste' % offered)                 # twice: still one record
        notes = [s for s in store.taste_signals() if s['kind'] == 'note']
        assert [(n['note'], n['origin']) for n in notes] == [('조용한 회화 전시가 좋다', 'chat')]
        assert client.put('/api/curator/messages/%d/taste' % plain).status_code == 404
        body = client.delete('/api/curator/messages/%d/taste' % offered).json()
        assert [m for m in body['messages'] if m['id'] == offered][0]['taste_signal_id'] is None
        assert [s for s in store.taste_signals() if s['kind'] == 'note'] == []
        assert client.delete('/api/curator/messages/%d/taste' % offered).status_code == 404
    finally:
        web.app.dependency_overrides.clear()
        store.close()
