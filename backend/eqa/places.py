"""Where a venue is, from an address: never from a model's guess.

The user decided (2026-11-01) that Jev does not know Seoul's geography well enough (it could not
place 호암미술관 in 용인). Order: an address printed in the exhibition's text, then with
KAKAO_REST_API_KEY a Kakao place search and, failing that, a web search for the venue's address
(the user's idea: search the gallery, read its address, keep it); without the key OpenStreetMap.
What is found is kept on the venue, so one venue is looked up once. Unknown ones go to the user.
"""
import html
import re
import threading
import time
import unicodedata
from collections import Counter

import httpx

from . import domain
from .config import secret

SEOUL = r'서울특별시|서울시|서울'
OTHER = (r'경기도|경기|인천광역시|인천|부산광역시|부산|대구광역시|대구|광주광역시|대전광역시|대전|울산광역시|울산|'
         r'세종특별자치시|세종|강원특별자치도|강원도|강원|충청북도|충북|충청남도|충남|전북특별자치도|전라북도|전북|'
         r'전라남도|전남|경상북도|경북|경상남도|경남|제주특별자치도|제주도|제주')
# A province, a district and a road or neighbourhood, then the number if any:
# '서울 종로구 율곡로 83', '경기도 용인시 처인구 에버랜드로562번길 38'.
ADDRESS = re.compile(r'(?<![가-힣])(?P<sido>%s|%s)\s*(?![가-힣]*(?:특별|광역|자치))[가-힣]{1,4}(?:구|시|군)\s+[가-힣A-Za-z0-9]+(?:로|길|동|읍|면|구)'
                     r'(?:\s*\d+(?:-\d+)?)?' % (SEOUL, OTHER))
KAKAO_PLACES = 'https://dapi.kakao.com/v2/local/search/keyword.json'
KAKAO_ADDRESS = 'https://dapi.kakao.com/v2/local/search/address.json'
KAKAO_WEB = 'https://dapi.kakao.com/v2/search/web'
OSM = 'https://nominatim.openstreetmap.org/search'
AGENT = 'EQA personal exhibition app (local, one user)'
# A short name ('방도', '합') matches many places; it is believed only for an art place
# (2026-11-01: OpenStreetMap placed '방도' in 당진, a village, not the gallery).
SHORT = 5
ART_WORDS = ('미술', '갤러리', '화랑', '박물관', '전시', '문화', '예술', '아트')
OSM_ART = {('tourism', 'museum'), ('tourism', 'gallery'), ('amenity', 'arts_centre'),
           ('amenity', 'exhibition_centre'), ('amenity', 'community_centre'), ('shop', 'art')}
# Words that name no place on their own when a long name is cut down.
GENERIC = {'서울', 'seoul', 'korea', '한국', '갤러리', '미술관', '박물관', '전시', '전시관', '아트', '센터', '공간', '스페이스', '홀', '본점', '본관', '신관',
           '별관', '온라인', '일원', '내', '및', '야외', '외벽', '전면', '팝업존'}
MAX_SHORTER = 6
_osm_lock, _osm_last = threading.Lock(), [0.0]


def addresses(text):
    """[(region, address)] for each address printed in the text."""
    return [('seoul' if re.fullmatch(SEOUL, m['sido']) else 'outside', m.group(0))
            for m in ADDRESS.finditer(text or '')]


def region_of_text(text):
    """'seoul' or 'outside' when every address in the text agrees, else None."""
    regions = {region for region, _ in addresses(text)}
    return regions.pop() if len(regions) == 1 else None


def region_of_address(address):
    return 'seoul' if re.match(SEOUL, (address or '').strip()) else 'outside'


def same_place_name(query, found):
    """Whether a result is this venue, not a place that merely shares part of its name.

    Compared by venue key (rooms and floors left out). Short names ('합', '봄') must match
    exactly; a longer one may sit inside the result's name ('국립현대미술관 과천' in
    '국립현대미술관 과천관'), never the reverse ('페리지' is not '페리지갤러리').
    """
    q, f = domain.venue_identity(query), domain.venue_identity(found)
    if not q or not f:
        return False
    return q == f if len(q) < 3 else q in f


def shorter_names(name):
    """Names inside a long venue name, longest first: the building without the room, a part
    before a comma ('갤러리현대 신관' -> '갤러리현대', '국립중앙박물관 상설전시관 고대 그리스·로마실'
    -> ... '국립중앙박물관'). Generic words and names too short to mean one place are left out.
    """
    value = re.sub(r'[(\[（][^)\]）]*[)\]）]', ' ', unicodedata.normalize('NFKC', name or ''))
    names = []
    for part in re.split(r'[,/]', value):
        words = part.split()
        for i, word in enumerate(words):
            if i and domain.ROOM.fullmatch(word.casefold().rstrip(',')):
                words = words[:i]
                break
        for size in range(len(words), 0, -1):
            for start in range(len(words) - size + 1):
                candidate = ' '.join(words[start:start + size])
                if (len(domain.venue_identity(candidate)) >= 3 and candidate not in names
                        and not all(w.casefold() in GENERIC for w in words[start:start + size])):
                    names.append(candidate)
    full = domain.venue_identity(name)
    return [n for n in names if domain.venue_identity(n) != full][:MAX_SHORTER]


def locate(name, client=None):
    """{'region', 'address', 'by', 'url'} for a venue name, or None when nothing trustworthy is found.

    When the whole name finds nothing, names inside it are tried; what they find is believed
    only when it is in Seoul, since a part ('북한산국립공원' of '북한산국립공원 나눔터 갤러리') may be a
    bigger place whose address is elsewhere, and hiding a Seoul exhibition is the worse mistake.
    """
    own = client is None
    client = client or httpx.Client(timeout=15, headers={'User-Agent': AGENT})
    try:
        found = _lookup(client, name)
        if found:
            return _with_point(client, found)
        for shorter in shorter_names(name):
            found = _lookup(client, shorter)
            if found:
                return _with_point(client, {**found, 'from_name': shorter}) if found['region'] == 'seoul' else None
        return None
    except httpx.HTTPError:
        return None
    finally:
        if own:
            client.close()


def _with_point(client, found):
    """Adds 'lat' and 'lng' for the map when the lookup gave an address but no point."""
    if found.get('lat') is None and found.get('address'):
        point = point_of_address(found['address'], client)
        if point:
            return {**found, 'lat': point[0], 'lng': point[1]}
    return found


def point_of_address(address, client=None):
    """(lat, lng) of an address from the Kakao address search, or None. Needs KAKAO_REST_API_KEY."""
    key = secret('KAKAO_REST_API_KEY')
    if not key or not address:
        return None
    own = client is None
    client = client or httpx.Client(timeout=15, headers={'User-Agent': AGENT})
    try:
        response = client.get(KAKAO_ADDRESS, params={'query': address, 'size': 1},
                              headers={'Authorization': 'KakaoAK ' + key})
        response.raise_for_status()
        for doc in response.json().get('documents') or []:
            point = _point(doc)
            if point:
                return point
        return None
    except httpx.HTTPError:
        return None
    finally:
        if own:
            client.close()


def point_of_place(name, client=None):
    """(lat, lng, what was found) for a station, neighbourhood or landmark in Seoul, or None.
    For measuring distances from, not for placing a venue: the first Seoul result is taken."""
    key = secret('KAKAO_REST_API_KEY')
    if not key or not (name or '').strip():
        return None
    own = client is None
    client = client or httpx.Client(timeout=15, headers={'User-Agent': AGENT})
    try:
        for url in (KAKAO_PLACES, KAKAO_ADDRESS):   # a place first; '성수동' alone is an address
            response = client.get(url, params={'query': name.strip(), 'size': 5}, headers={'Authorization': 'KakaoAK ' + key})
            response.raise_for_status()
            for doc in response.json().get('documents') or []:
                point = _point(doc)
                if point and (doc.get('address_name') or '').startswith('서울'):
                    return (*point, doc.get('place_name') or doc.get('address_name'))
        return None
    except httpx.HTTPError:
        return None
    finally:
        if own:
            client.close()


def _point(doc):
    """Kakao gives x (lng) and y (lat) as strings."""
    try:
        return float(doc['y']), float(doc['x'])
    except (KeyError, TypeError, ValueError):
        return None


def _lookup(client, name):
    key = secret('KAKAO_REST_API_KEY')
    if key:
        # A short name is in too many pages to read an address from (2026-11-01: '합' gave 김천).
        return _kakao_place(client, name, key) or (None if _short(name) else _web_search(client, name, key))
    return _osm(client, name)


def _short(name):
    return len(domain.venue_identity(name)) < SHORT


def _kakao_place(client, name, key):
    response = client.get(KAKAO_PLACES, params={'query': name, 'size': 5}, headers={'Authorization': 'KakaoAK ' + key})
    response.raise_for_status()
    for place in response.json().get('documents') or []:
        art = place.get('category_group_code') == 'CT1' or any(w in place.get('category_name', '') for w in ART_WORDS)
        if same_place_name(name, place.get('place_name')) and (art or not _short(name)):
            address = place.get('road_address_name') or place.get('address_name') or ''
            lat, lng = _point(place) or (None, None)
            return {'region': region_of_address(address), 'address': address, 'by': 'kakao',
                    'url': place.get('place_url'), 'lat': lat, 'lng': lng}
    return None


def _web_search(client, name, key):
    """Search the venue's address on the web and read it from the results that name the venue.

    Believed when at least two such results print an address and two thirds of them agree on
    the region; the address kept is the first one in the agreeing region.
    """
    response = client.get(KAKAO_WEB, params={'query': '%s 주소' % name, 'size': 10},
                          headers={'Authorization': 'KakaoAK ' + key})
    response.raise_for_status()
    key_name = domain.venue_identity(name)
    votes, first = Counter(), {}
    for doc in response.json().get('documents') or []:
        text = html.unescape(re.sub(r'<[^>]+>', '', '%s %s' % (doc.get('title', ''), doc.get('contents', ''))))
        if key_name not in domain.venue_identity(text):
            continue
        found = addresses(text)
        if not found:
            continue
        region = Counter(r for r, _ in found).most_common(1)[0][0]
        votes[region] += 1
        first.setdefault(region, (next(a for r, a in found if r == region), doc.get('url')))
    if not votes:
        return None
    region, count = votes.most_common(1)[0]
    if count < 2 or count * 3 < sum(votes.values()) * 2:
        return None
    address, url = first[region]
    return {'region': region, 'address': address, 'by': 'search', 'url': url}


def _osm(client, name):
    with _osm_lock:   # the public server allows one request a second
        wait = 1.1 - (time.monotonic() - _osm_last[0])
        if wait > 0:
            time.sleep(wait)
        _osm_last[0] = time.monotonic()
        response = client.get(OSM, params={'q': name, 'format': 'jsonv2', 'countrycodes': 'kr', 'limit': 3,
                                           'accept-language': 'ko'})
    response.raise_for_status()
    for place in response.json():
        display = place.get('display_name') or ''
        art = (place.get('category'), place.get('type')) in OSM_ART
        if same_place_name(name, place.get('name') or display.split(',')[0]) and (art or not _short(name)):
            parts = [p.strip() for p in display.split(',')]
            address = ' '.join(reversed([p for p in parts[1:] if p != '대한민국' and not p.isdigit()]))
            return {'region': 'seoul' if '서울특별시' in parts else 'outside', 'address': address, 'by': 'osm',
                    'url': 'https://www.openstreetmap.org/%s/%s' % (place.get('osm_type'), place.get('osm_id'))}
    return None
