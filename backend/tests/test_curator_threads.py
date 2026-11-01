from eqa import curator
from eqa.store import Store


def test_deleted_question_leaves_the_list_and_can_come_back(tmp_path):
    store = Store(tmp_path / 'app.db')
    try:
        thread_id = curator.new_thread(store, '사진 전시 추천해줘')
        assert curator.set_deleted(store, thread_id, True)
        assert curator.threads(store) == []
        assert curator.set_deleted(store, thread_id, False)
        assert [t['id'] for t in curator.threads(store)] == [thread_id]
        assert not curator.set_deleted(store, 999, True)
    finally:
        store.close()
