"""Bring stored venues and exhibitions in line with the venue rules of 2026-11-01.

    .venv\\Scripts\\python.exe -X utf8 scripts\\clean_venues.py <app.db> <places.json>

1. Venues that are rooms or floors of one building become one (domain.venue_identity).
2. One exhibition stored twice under a house and its branch ('신한갤러리' / '신한갤러리_역삼')
   becomes one, by the rules ingest uses (same period and title, or the judge on a likely pair).
3. Every venue with exhibitions not yet placed by an address, a map or the user is placed: an
   address in its exhibitions' text, else a map search (places.locate). Jev's earlier guesses
   are replaced (2026-11-01: it did not know 호암미술관 is in 용인). Lookups are kept in
   places.json so a second run (on the real file after a trial on a copy) asks nothing again.
   Venues outside Seoul are hidden from the list, not deleted; unknown ones wait for the user.

Run it on a copy first and read the report; the app should be stopped while it runs on the real file.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))

from eqa import domain, index, places  # noqa: E402
from eqa.judge import MERGE_SAME, Judge  # noqa: E402
from eqa.store import Store  # noqa: E402


def main(db_file, places_file):
    store = Store(db_file)
    looked_path = Path(places_file)
    looked = json.loads(looked_path.read_text(encoding='utf-8')) if looked_path.exists() else {}

    print('## 1. 같은 건물의 방·층을 한 장소로')
    for kept, names in store.rekey_venues():
        print('-', kept, '<=', ', '.join(names))

    print('\n## 2. 두 번 저장된 같은 전시')
    # A place named only in a leading title tag ('[서울시립미술관 서소문본관] ...').
    with store.write():
        for e in store.exhibitions():
            tagged = store.find_venue(domain.venue_from_title(e['title'])) if not e['venue_id'] else None
            if tagged:
                store.db.execute('UPDATE exhibitions SET venue_id=?, venue_name=? WHERE id=?',
                                 (tagged['id'], tagged['name'], e['id']))
    # Every pair, the same venue included: rooms that became one venue left twins in it
    # (2026-11-01: 군락, 소장품 시대의 장면들, ...). Same rules as ingest; doubtful pairs go to the judge.
    live = [e for e in store.exhibitions() if e['status'] != 'deleted']
    related = {e['venue_id']: store.related_venue_ids(e['venue_id']) for e in live if e['venue_id']}
    gone, judge = set(), Judge()
    for i, e in enumerate(live):
        for other in live[i + 1:]:
            if e['id'] in gone or other['id'] in gone:
                continue
            near = e['venue_id'] and other['venue_id'] in related[e['venue_id']]
            here = {**other, 'venue_id': e['venue_id']} if near else other
            same = near and domain.same_exhibition(e, here)
            if not same and ((near and domain.worth_asking_same(e, here)) or domain.worth_asking_anywhere(e, other)):
                same = judge.same_exhibition(e, other) >= MERGE_SAME
            if same:
                # The listed one stays (a proposed twin joins it), else the older.
                keep, drop = sorted((e, other), key=lambda x: (x['status'] != 'candidate', x['id']))
                print('- #%d %s (%s) <= #%d %s (%s)' % (keep['id'], keep['title'], keep['venue'], drop['id'],
                                                        drop['title'], drop['venue']))
                store.absorb_exhibition(keep['id'], drop['id'])
                gone.add(drop['id'])
    print('합친 쌍 %d, 판정 비용 $%.4f' % (len(gone), judge.spent_usd))

    print('\n## 3. 장소마다 서울 안인지 (주소, 지도)')
    venues = store.db.execute(
        "SELECT v.* FROM venues v WHERE coalesce(v.region_by, 'judge')='judge' AND EXISTS "
        "(SELECT 1 FROM exhibitions e WHERE e.venue_id=v.id AND e.status<>'deleted')").fetchall()
    texts = {v['id']: ' '.join(e['description'] for e in store.exhibitions(venue_id=v['id'])) for v in venues}
    to_look = [v['name'] for v in venues if not places.region_of_text(texts[v['id']]) and v['name'] not in looked]
    # One at a time: the public map server allows a request a second, and Kakao is quick anyway.
    for name in to_look:
        looked[name] = places.locate(name)
    looked_path.write_text(json.dumps(looked, ensure_ascii=False, indent=1), encoding='utf-8')
    tally = {'address': 0, 'kakao': 0, 'search': 0, 'osm': 0, None: 0}
    with store.write():
        for v in venues:
            region = places.region_of_text(texts[v['id']])
            found = {'region': region, 'address': None, 'by': 'address'} if region else looked.get(v['name'])
            if found:
                store.set_venue_region(v['id'], found['region'], found['by'], found['address'], found.get('url'))
                if found.get('from_name'):
                    print('- 줄인 이름으로 찾음: %s -> %s (%s)' % (v['name'], found['from_name'], found['address']))
                if found['region'] == 'outside':
                    print('- 서울 밖(목록에서 숨김): %s (%s, %s)' % (v['name'], found['address'] or '전시 페이지 주소',
                                                           found['by']))
            else:   # Jev's guess is not kept: the user decides
                store.db.execute('UPDATE venues SET region=NULL, region_by=NULL WHERE id=?', (v['id'],))
            tally[found['by'] if found else None] += 1
    print('전시 페이지 주소 %d곳, 카카오 장소 %d곳, 웹 검색 %d곳, 오픈스트리트맵 %d곳, 못 찾음 %d곳 (새로 찾아본 곳 %d)'
          % (tally['address'], tally['kakao'], tally['search'], tally['osm'], tally[None], len(to_look)))
    for v in store.db.execute("SELECT name FROM venues v WHERE region IS NULL AND EXISTS (SELECT 1 FROM exhibitions e "
                              "WHERE e.venue_id=v.id AND e.status<>'deleted') ORDER BY name"):
        print('- 확인 필요:', v['name'])

    print('\n색인:', index.refresh(store))
    counts = dict(store.db.execute('SELECT status, count(*) FROM exhibitions GROUP BY status').fetchall())
    hidden = store.db.execute("SELECT count(*) FROM exhibitions e JOIN venues v ON v.id=e.venue_id "
                              "WHERE v.region='outside' AND e.status<>'deleted'").fetchone()[0]
    print('전시:', counts, '/ 서울 밖이라 숨긴 전시:', hidden, '/ 장소:', store.db.execute('SELECT count(*) FROM venues').fetchone()[0])
    store.close()


if __name__ == '__main__':
    main(*sys.argv[1:3])
