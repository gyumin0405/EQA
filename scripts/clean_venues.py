"""Bring stored venues and exhibitions in line with the venue rules of 2026-11-01.

    .venv\\Scripts\\python.exe -X utf8 scripts\\clean_venues.py <app.db> <regions.json>

1. Venues that are rooms or floors of one building become one (domain.venue_identity).
2. One exhibition stored twice under a house and its branch ('신한갤러리' / '신한갤러리_역삼')
   becomes one, by the rules ingest uses (same period and title, or the judge on a likely pair).
3. Every venue with exhibitions gets a region from the judge, asked once with one of its
   exhibitions; answers are kept in regions.json so a second run (on the real file after a
   trial on a copy) asks nothing again.
4. Exhibitions at venues outside Seoul are removed as if they had been skipped when collected.

Run it on a copy first and read the report; the app should be stopped while it runs on the real file.
"""
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))

from eqa import domain, index  # noqa: E402
from eqa.judge import KNOWN_SEOUL, MERGE_SAME, SKIP_OUTSIDE, Judge  # noqa: E402
from eqa.store import Store  # noqa: E402


def main(db_file, regions_file):
    store = Store(db_file)
    regions_path = Path(regions_file)
    regions = json.loads(regions_path.read_text(encoding='utf-8')) if regions_path.exists() else {}

    print('## 1. 같은 건물의 방·층을 한 장소로')
    for kept, names in store.rekey_venues():
        print('-', kept, '<=', ', '.join(names))

    print('\n## 2. 본관·분관 이름으로 두 번 저장된 같은 전시')
    live = [e for e in store.exhibitions() if e['status'] != 'deleted' and e['venue_id']]
    gone = set()
    for e in live:
        if e['id'] in gone:
            continue
        for v in store.related_venue_ids(e['venue_id']) - {e['venue_id']}:
            for other in store.exhibitions(venue_id=v):
                if other['status'] == 'deleted' or other['id'] in gone or other['id'] == e['id']:
                    continue
                here = {**other, 'venue_id': e['venue_id']}
                same = domain.same_exhibition(e, here)
                if not same and domain.worth_asking_same(e, here):   # as ingest does: the judge decides
                    same = Judge().same_exhibition(e, other) >= MERGE_SAME
                if same:
                    keep, drop = sorted((e['id'], other['id']))
                    print('- #%d %s (%s) <= #%d (%s)' % (keep, store.exhibition(keep)['title'],
                                                         store.exhibition(keep)['venue'], drop,
                                                         store.exhibition(drop)['venue']))
                    store.absorb_exhibition(keep, drop)
                    gone.add(drop)
                    break

    print('\n## 3. 장소마다 서울 안인지')
    venues = store.db.execute(
        "SELECT v.id, v.name, v.region FROM venues v WHERE EXISTS (SELECT 1 FROM exhibitions e "
        "WHERE e.venue_id=v.id AND e.status<>'deleted')").fetchall()
    # One exhibition per venue, read here: the judge threads do not share the database connection.
    to_ask = [(v['name'], store.exhibitions(venue_id=v['id'])[0]) for v in venues
              if not v['region'] and v['name'] not in regions]

    def ask(job):
        name, sample = job
        judge = Judge()
        p = judge.outside_seoul({'title': sample['title'], 'venue': name, 'description': sample['description']})
        return name, p, judge.spent_usd

    spent = 0.0
    with ThreadPoolExecutor(8) as pool:
        for name, p, usd in pool.map(ask, to_ask):
            regions[name] = p
            spent += usd
    regions_path.write_text(json.dumps(regions, ensure_ascii=False, indent=1), encoding='utf-8')
    print('물어본 장소 %d곳, 비용 $%.4f' % (len(to_ask), spent))

    outside, unsure = [], []
    with store.write():
        for v in venues:
            p = regions.get(v['name'])
            if v['region'] or p is None:
                continue
            if p >= SKIP_OUTSIDE:
                store.set_venue_region(v['id'], 'outside')
            elif p <= KNOWN_SEOUL:
                store.set_venue_region(v['id'], 'seoul')
            else:
                unsure.append((v['name'], p))
    for v in store.db.execute("SELECT id, name FROM venues WHERE region='outside'").fetchall():
        outside.append(v)
        print('- 서울 밖: %s (%.2f)' % (v['name'], regions.get(v['name'], 1.0)))
    for name, p in unsure:
        print('- 판단 보류(남겨 둠): %s (%.2f)' % (name, p))

    print('\n## 4. 서울 밖 장소의 전시를 꺼냄')
    for v in outside:
        for e in store.exhibitions(venue_id=v['id']):
            if e['status'] != 'deleted':
                print('- #%d %s (%s)' % (e['id'], e['title'], v['name']))
                store.remove_exhibition(e['id'], 'outside_seoul')

    print('\n색인:', index.refresh(store))
    counts = dict(store.db.execute('SELECT status, count(*) FROM exhibitions GROUP BY status').fetchall())
    print('전시:', counts, '/ 장소:', store.db.execute('SELECT count(*) FROM venues').fetchone()[0])
    store.close()


if __name__ == '__main__':
    main(*sys.argv[1:3])
