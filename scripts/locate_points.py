"""Give every venue that has an address a point on the map (Kakao address search), once.

    .venv/Scripts/python.exe -X utf8 scripts/locate_points.py

Venues that already have a point are left alone. Needs KAKAO_REST_API_KEY in .env.
"""
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from eqa import config, places          # noqa: E402
from eqa.store import Store             # noqa: E402


def main():
    store = Store(config.db_path())
    rows = store.db.execute('SELECT id, name, address FROM venues WHERE address IS NOT NULL AND lat IS NULL').fetchall()
    found, missed = 0, []
    with httpx.Client(timeout=15, headers={'User-Agent': places.AGENT}) as client:
        for row in rows:
            point = places.point_of_address(row['address'], client)
            if point:
                with store.write():
                    store.set_venue_point(row['id'], *point)
                found += 1
            else:
                missed.append('%s (%s)' % (row['name'], row['address']))
        print('주소 있는 장소 %d곳 중 %d곳에 좌표를 넣었습니다.' % (len(rows), found))
        for line in missed:
            print('  못 찾음:', line)
        # Known to be in Seoul (from an exhibition's text or the user) but never looked up by name.
        rows = store.db.execute("SELECT id, name FROM venues WHERE region='seoul' AND address IS NULL AND lat IS NULL").fetchall()
        named = 0
        for row in rows:
            place = places.locate(row['name'], client)
            if place and place['region'] == 'seoul' and place.get('lat') is not None:
                with store.write():
                    store.set_venue_point(row['id'], place['lat'], place['lng'])
                    store.db.execute('UPDATE venues SET address=?, address_url=coalesce(address_url, ?) WHERE id=?',
                                     (place['address'], place.get('url'), row['id']))
                named += 1
                print('  이름으로 찾음: %s -> %s' % (row['name'], place['address']))
        print('주소 없이 서울로만 알던 장소 %d곳 중 %d곳을 이름으로 찾았습니다.' % (len(rows), named))
    store.close()


if __name__ == '__main__':
    main()
