from eqa import places


def test_region_of_text_reads_addresses_only():
    assert places.region_of_text('주소: 서울 종로구 율곡로 83') == 'seoul'
    assert places.region_of_text('경기도 용인시 처인구 에버랜드로 562번길') == 'outside'
    assert places.region_of_text('충북갤러리에서 서울시민과 함께') is None      # names are not addresses
    assert places.region_of_text('서울 중구 덕수궁길 61 / 부산 해운대구 APEC로 58') is None   # two places: unsure


def test_same_place_name_needs_more_than_a_shared_syllable():
    assert places.same_place_name('국립현대미술관 과천', '국립현대미술관 과천관')
    assert places.same_place_name('합', '합')
    assert not places.same_place_name('합', '합 원서점')
    assert not places.same_place_name('페리지갤러리', '페리지')


def kakao(documents):
    """An httpx client whose every GET answers {'documents': documents}."""
    import httpx
    return httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200, json={'documents': documents})))


def test_short_name_is_believed_only_for_an_art_place():
    """2026-11-01: '방도' matched a place in 당진 that was not the gallery."""
    village = {'place_name': '방도', 'category_name': '지명 > 마을', 'road_address_name': '충남 당진시 송악읍 방도길 1'}
    assert places._kakao_place(kakao([village]), '방도', 'k') is None
    gallery = {**village, 'category_name': '문화,예술 > 갤러리', 'road_address_name': '서울 종로구 자하문로 1'}
    assert places._kakao_place(kakao([village, gallery]), '방도', 'k')['region'] == 'seoul'


def test_web_search_needs_two_results_that_name_the_venue_and_agree():
    hit = lambda text, url: {'title': '페리지갤러리', 'contents': text, 'url': url}
    found = places._web_search(kakao([
        hit('주소 <b>서울 서초구 반포대로 18</b> 지하', 'https://a'),
        hit('페리지갤러리 서울 서초구 반포대로 18', 'https://b'),
        {'title': '다른 곳', 'contents': '부산 해운대구 APEC로 58', 'url': 'https://c'}]), '페리지갤러리', 'k')
    assert found == {'region': 'seoul', 'address': '서울 서초구 반포대로 18', 'by': 'search', 'url': 'https://a'}
    assert places._web_search(kakao([hit('서울 서초구 반포대로 18', 'https://a')]), '페리지갤러리', 'k') is None


def test_short_names_are_not_searched_on_the_web(monkeypatch):
    monkeypatch.setattr(places, 'secret', lambda name: 'k')
    page = {'title': '합', 'contents': '경상북도 김천시 대항면 합 마을', 'url': 'https://x'}
    assert places.locate('합', client=kakao([page])) is None


def test_shorter_names_drop_rooms_and_generic_words():
    assert places.shorter_names('갤러리현대 신관') == ['갤러리현대']
    assert '국립중앙박물관' in places.shorter_names('국립중앙박물관 상설전시관 고대 그리스·로마실')
    assert places.shorter_names('온라인 전시') == []


def test_a_name_inside_the_name_is_believed_only_in_seoul(monkeypatch):
    """A part may be a bigger place elsewhere; hiding a Seoul exhibition is the worse mistake."""
    answers = {'갤러리현대 신관': None, '갤러리현대': {'region': 'seoul', 'address': '서울 종로구 삼청로 14', 'by': 'kakao'},
               '북한산국립공원 나눔터 갤러리': None, '북한산국립공원 나눔터': None, '나눔터 갤러리': None,
               '북한산국립공원': {'region': 'outside', 'address': '경기 고양시 덕양구', 'by': 'kakao'}}
    monkeypatch.setattr(places, '_lookup', lambda client, name: answers.get(name))
    assert places.locate('갤러리현대 신관', client=kakao([]))['from_name'] == '갤러리현대'
    assert places.locate('북한산국립공원 나눔터 갤러리', client=kakao([])) is None


def test_city_words_are_neither_names_nor_districts():
    """2026-11-01: 'OKNP Seoul' was cut to 'Seoul', and '서울특별시 영어로' read as an address."""
    assert places.shorter_names('OKNP Seoul') == ['OKNP']
    assert places.addresses('서울특별시 영어로') == []
    assert places.addresses('서울특별시 종로구 세종대로 175') == [('seoul', '서울특별시 종로구 세종대로 175')]
