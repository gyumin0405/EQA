"""One-off venue cleanup (2026-11-11): points for venues the map could not place, and odd names.

    .venv/Scripts/python.exe -X utf8 scripts/fix_venues_20261111.py

1. Venues that came from artbava get the gallery address artbava itself prints (the harvest
   script used to drop it), and a point from that address.
2. A reviewed table: names that were a room, a floor, an address or opening hours are renamed or
   merged into the venue they belong to, and given the point a Kakao search showed for them.
Every row was checked by eye against the exhibition's page or Kakao's result. Safe to run twice.
"""
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from eqa import config, domain, index, places, runner   # noqa: E402
from eqa.store import Store                              # noqa: E402

# old name -> (new name or None, address, (lat, lng) or None to look the address up)
PLACE = {
    '공평도시유적전시관 기획전시실': ('공평도시유적전시관', '서울 종로구 우정국로 26', (37.5719012, 126.9833870)),
    '서울생활사박물관 기획전시실': ('서울생활사박물관', '서울 노원구 동일로174길 27', (37.6197018, 127.0770150)),
    '서울우리소리박물관 기획전시실(별채)': ('서울우리소리박물관', '서울 종로구 율곡로 96', (37.5771421, 126.9896190)),
    '운현궁 기획전시실': ('운현궁', '서울 종로구 삼일대로 464', (37.5762264, 126.9870856)),
    '은평문화예술회관 전시실(지하1층)': ('은평문화예술회관', '서울 은평구 녹번로 16', (37.6036619, 126.9278088)),
    '인사도시유적전시관 기획전시실': ('인사도시유적전시관', '서울 종로구 종로11길 18', (37.5707807, 126.9861900)),
    '노원아트뮤지엄 노원 문화예술회관 노원아트 갤러리': ('노원아트뮤지엄', '서울 노원구 중계로 181', (37.6502368, 127.0802670)),
    '여의도 63빌딩 1F 동편': ('63빌딩', '서울 영등포구 63로 50', (37.5198149, 126.9402616)),
    '오!재미동 갤러리': (None, '서울 중구 퇴계로 지하 214', (37.5612849, 126.9942051)),
    '공간 이스트×이스트': (None, '서울 용산구 두텁바위로1길 68-1', (37.5469638, 126.9756116)),
    '국립현대미술관 레지던시': ('국립현대미술관 창동레지던시', '서울 도봉구 덕릉로 257', (37.6406917, 127.0394293)),
    '나무화랑': (None, '서울 종로구 인사동길 54-1', (37.5748754, 126.9839931)),
    'InORBIT gallery 인오빛 한남': (None, '서울 용산구 한남대로20길 47-9', (37.5353160, 127.0098072)),
    '노들섬 노들서가 내 아트스페이스 엣지': (None, '서울 용산구 양녕로 445', None),
    '레이어11 (서울 마포구 광성로 41-11)': ('레이어11', '서울 마포구 광성로 41-11', None),
    '서울 중구 을지로 281, DDP 마켓 지하 2층 B the B UPTOWN': ('B the B UPTOWN', '서울 중구 을지로 281', None),
    '국립중앙박물관 상설전시관 고대 그리스·로마실': ('국립중앙박물관', None, None),
    # 규민님이 확인해 주심(2026-11-11). 로프트 그라운드(중구 퇴계로)는 다른 공간이다.
    '로프트 갤러리': (None, '서울 영등포구 도림로 418', (37.5137389, 126.8965312)),
    '스페이스세컨뷰': (None, '서울 서초구 사임당로18길 52-2', None),   # 정효문화재단 2층
}
# old name -> the venue it is a part of
MERGE = {
    'DDP 전면': '동대문디자인플라자',
    '교육동': '서울공예박물관',                     # 서울공예박물관 어린이박물관의 교육동; 국립현대미술관 주소로 잘못 잡혀 있었음
    '10:00~18:00 (평일': '서울공예박물관',          # 공예동행@쇼윈도: 관람 시간이 장소 칸에 들어감
    '2층 서울형 키즈카페 시립 서울상상나라점': '서울상상나라',
    '레이어11': 'LAYER 11',                          # 같은 곳이 한글·영문 이름으로 둘
}


def by_name(store, name):
    row = store.db.execute('SELECT * FROM venues WHERE name=?', (name,)).fetchone()
    return dict(row) if row else None


def merge(store, old, keep):
    """Exhibitions, sources and name keys of `old` move to `keep`; `old` is removed."""
    store.db.execute('UPDATE exhibitions SET venue_id=?, venue_name=? WHERE venue_id=?', (keep['id'], keep['name'], old['id']))
    store.db.execute('UPDATE sources SET venue_id=? WHERE venue_id=?', (keep['id'], old['id']))
    store.db.execute('UPDATE venue_keys SET venue_id=? WHERE venue_id=?', (keep['id'], old['id']))
    # What was known about the place stays with the venue that is kept.
    store.db.execute('UPDATE venues SET address=coalesce(address, ?), lat=coalesce(lat, ?), lng=coalesce(lng, ?), '
                     'region=coalesce(region, ?), region_by=coalesce(region_by, ?) WHERE id=?',
                     (old['address'], old['lat'], old['lng'], old['region'], old['region_by'], keep['id']))
    store.db.execute('DELETE FROM venues WHERE id=?', (old['id'],))


def rename(store, venue, new):
    """The old name still finds the venue; a venue already called `new` takes this one in."""
    other = store.find_venue(new)
    if other and other['id'] != venue['id']:
        merge(store, store.venue(venue['id']), other)
        return other
    store.db.execute('UPDATE venues SET name=? WHERE id=?', (new, venue['id']))
    store.db.execute('UPDATE exhibitions SET venue_name=? WHERE venue_id=?', (new, venue['id']))
    store.db.execute('INSERT OR REPLACE INTO venue_keys (key, venue_id) VALUES (?,?)', (domain.venue_identity(new), venue['id']))
    return store.venue(venue['id'])


def place(store, venue, address, at):
    if venue['region'] is None:
        store.set_venue_region(venue['id'], 'seoul', 'address', address)
    store.db.execute('UPDATE venues SET address=? WHERE id=?', (address, venue['id']))
    if at:
        store.set_venue_point(venue['id'], *at)


def main():
    store = Store(config.db_path())
    with httpx.Client(timeout=15, headers={'User-Agent': places.AGENT}) as client:
        items, _, _ = runner.listing('venue-artbava')
        printed = {}
        for item in items:
            found = places.addresses(item.get('address') or '')
            if item.get('venue') and found and found[0][0] == 'seoul':
                printed.setdefault(item['venue'], found[0][1])
        count = 0
        for name, address in printed.items():
            venue = store.find_venue(name)
            if venue and venue['lat'] is None:
                at = places.point_of_address(address, client)
                if at:
                    with store.write():
                        place(store, venue, address, at)
                    count += 1
                    print('아트바바 주소: %s -> %s' % (venue['name'], address))
        print('아트바바 주소로 %d곳에 좌표를 넣었습니다.' % count)

        for old, (new, address, at) in PLACE.items():
            venue = by_name(store, old)
            if not venue:
                continue
            if address and not at:
                at = places.point_of_address(address, client)
            with store.write():
                if address:
                    place(store, venue, address, at)
                if new:
                    venue = rename(store, venue, new)
            print('%s -> %s | %s | %s' % (old, venue['name'], address or '(주소 그대로)', '좌표 있음' if at or venue['lat'] is not None else '좌표 없음'))
        for old, target in MERGE.items():
            venue, keep = by_name(store, old), by_name(store, target)
            if venue and keep:
                with store.write():
                    merge(store, venue, keep)
                print('%s => %s 에 합침' % (old, target))
    print('색인:', index.refresh(store))
    store.close()


if __name__ == '__main__':
    main()
