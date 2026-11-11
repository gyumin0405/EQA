import hashlib
import math
from datetime import date

import pytest

from eqa import curator, index
from eqa.ingest import ingest
from eqa.store import Store

TODAY = date(2026, 11, 1)


class BagOfCharacters:
    """Deterministic stand-in for E5: texts sharing characters land near each other."""
    dimension = 384

    def encode(self, texts, *, query=False):
        vectors = []
        for text in texts:
            v = [0.0] * self.dimension
            for a, b in zip(text, text[1:]):
                v[int(hashlib.md5((a + b).encode()).hexdigest(), 16) % self.dimension] += 1.0
            norm = math.sqrt(sum(x * x for x in v)) or 1.0
            vectors.append([x / norm for x in v])
        return vectors


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / 'app.db')
    source = s.source(s.add_source('https://example.org/', 'portal', 'portal'))
    for n, (title, text, start) in enumerate([
        ('도시의 기억', '재개발로 사라진 골목과 도시의 기억을 기록한 사진 전시입니다.', '2026-10-01'),
        ('숲의 시간', '생태와 비인간 존재의 관계를 다루는 설치 작업.', '2026-10-01'),
        ('곧 열릴 전시', '판화와 드로잉으로 본 도시 풍경.', '2026-11-20'),
        ('설명 없는 전시', '', '2026-10-01'),
    ]):
        ingest(s, source, {'page_url': 'https://example.org/%d' % n, 'title': title, 'venue': '갤러리 %d' % n,
                           'start_date': start, 'end_date': '2026-12-31', 'description': text}, today=TODAY)
    index.refresh(s, BagOfCharacters())
    yield s
    s.close()


def test_chunks_respect_paragraphs_and_length():
    text = '첫 문단.\n\n' + '가나다라. ' * 200
    chunks = index.chunks_of(text)
    assert chunks[0].startswith('첫 문단') and all(len(c) <= index.CHUNK_CHARS + 2 for c in chunks)


def test_search_finds_by_meaning_and_words_one_passage_each(store):
    found = index.search(store, '재개발 도시의 기억', embedder=BagOfCharacters(), today=TODAY)
    assert found[0]['exhibition']['title'] == '도시의 기억'
    assert len({r['exhibition']['id'] for r in found}) == len(found)


def test_when_filters_and_metadata_only_exhibitions(store):
    upcoming = index.search(store, '도시 풍경', embedder=BagOfCharacters(), when='upcoming', today=TODAY)
    assert [r['exhibition']['title'] for r in upcoming] == ['곧 열릴 전시']
    meta = index.search(store, '설명 없는 전시', embedder=BagOfCharacters(), today=TODAY)
    assert meta[0]['exhibition']['title'] == '설명 없는 전시' and meta[0]['passage_kind'] == 'meta'


def test_deleted_exhibitions_leave_the_index(store):
    target = next(e for e in store.exhibitions() if e['title'] == '숲의 시간')
    store.delete_exhibition(target['id'])
    assert index.refresh(store, BagOfCharacters())['removed'] == 1
    found = index.search(store, '생태 비인간', embedder=BagOfCharacters(), today=TODAY)
    assert all(r['exhibition']['title'] != '숲의 시간' for r in found)


def test_refresh_is_idempotent(store):
    assert index.refresh(store, BagOfCharacters())['reindexed'] == 0


def test_citations_must_point_at_listed_passages(store):
    chunk = store.db.execute('SELECT id FROM chunks LIMIT 1').fetchone()['id']
    text, cited = curator.check_citations(store, '이 전시는 골목을 다룹니다 [c%d, c99999]. 근거 없음 [c88888].' % chunk)
    assert text == '이 전시는 골목을 다룹니다 [c%d]. 근거 없음 .' % chunk
    assert [c['id'] for c in cited] == ['c%d' % chunk] and cited[0]['pages']


def test_thread_history_alternates_roles(store):
    thread_id = curator.new_thread(store, '도시 전시?')
    curator.add_message(store, thread_id, 'user', '도시 전시?')
    curator.add_message(store, thread_id, 'assistant', '도시의 기억이 있습니다.')
    assert curator.history(store, thread_id) == [{'role': 'user', 'content': '도시 전시?'},
                                                 {'role': 'assistant', 'content': '도시의 기억이 있습니다.'}]


def test_place_filters_by_district_and_distance(store):
    venues = {r['name']: r['id'] for r in store.db.execute('SELECT id, name FROM venues')}
    with store.write():   # 갤러리 0 in 종로 near 안국역, 갤러리 1 in 성수; the others have no known place
        store.set_venue_region(venues['갤러리 0'], 'seoul', 'address', '서울 종로구 율곡로 83')
        store.set_venue_point(venues['갤러리 0'], 37.5771, 126.9860)
        store.set_venue_region(venues['갤러리 1'], 'seoul', 'address', '서울 성동구 왕십리로 16')
        store.set_venue_point(venues['갤러리 1'], 37.5447, 127.0440)
    anguk = (37.5765, 126.9855)
    titles = lambda ids: sorted(store.exhibition(i)['title'] for i in ids)
    assert titles(index.visible(store, when='any', district='종로구', today=TODAY)) == ['도시의 기억']
    assert titles(index.visible(store, when='any', near=anguk, within_km=1.0, today=TODAY)) == ['도시의 기억']
    assert titles(index.visible(store, when='any', near=anguk, within_km=8.0, today=TODAY)) == ['도시의 기억', '숲의 시간']
    found = index.search(store, '도시의 기억', embedder=BagOfCharacters(), near=anguk, within_km=1.0, today=TODAY)
    assert [r['exhibition']['title'] for r in found] == ['도시의 기억']
    assert found[0]['exhibition']['district'] == '종로구' and found[0]['exhibition']['distance_km'] < 0.2
    assert index.district_of('서울특별시 강남구 언주로 827') == '강남구' and index.district_of(None) is None
