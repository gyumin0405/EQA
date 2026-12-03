"""Can the curator's search find every exhibition on the list? Measured without the model.

    .venv\\Scripts\\python.exe -X utf8 scripts\\search_eval.py [db] [out.json]

For each exhibition on view or upcoming, asks index.search with queries a person might type
(full title, the title's main part, the first artist, and the same wrapped in a sentence) and
checks whether that exhibition comes back in the top 8, the number the curator sees. Works on a
copy of the database (the default `data/app.db` is copied to a temp file first).
"""
import json
import re
import shutil
import sqlite3
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))

from eqa import domain, index  # noqa: E402
from eqa.store import Store  # noqa: E402

LIMIT = 8
SPLIT = re.compile(r'\s*[:：\-–—|/]\s*|\s*[\(\[（].*?[\)\]）]\s*')
BRACKETS = re.compile(r'[《》〈〉<>「」『』“”"\'‘’]')


def main_part(title):
    plain = BRACKETS.sub(' ', title)
    parts = [p.strip() for p in SPLIT.split(plain) if p and p.strip()]
    best = max(parts, key=len) if parts else plain.strip()
    return re.sub(r'\s+', ' ', best)


def queries(item):
    out = [('title', item['title'])]
    core = main_part(item['title'])
    if core and core != item['title'].strip():
        out.append(('title_core', core))
    out.append(('title_sentence', '%s 전시는 어디서 언제까지 해?' % core))
    if item['artists']:
        artist = item['artists'][0].strip()
        if artist and artist not in item['title']:
            out.append(('artist', artist))
            out.append(('artist_sentence', '%s 작품을 볼 수 있는 전시가 있어?' % artist))
    return out


def copy_db(src):
    tmp = Path(tempfile.mkdtemp()) / 'app.db'
    with sqlite3.connect('file:%s?mode=ro' % src, uri=True) as a, sqlite3.connect(tmp) as b:
        a.backup(b)
    return tmp


def main():
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / 'data' / 'app.db'
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else None
    store = Store(copy_db(src))
    today = domain.seoul_today()
    ids = index.visible(store, when='any', today=today)
    items = [store.exhibition(i) for i in sorted(ids)]
    same_title = defaultdict(set)
    for it in items:
        same_title[main_part(it['title'])].add(it['id'])
    totals, hits, misses = Counter(), Counter(), []
    for it in items:
        twins = same_title[main_part(it['title'])]
        for kind, q in queries(it):
            found = [r['exhibition']['id'] for r in index.search(store, q, when='any', limit=LIMIT, today=today)]
            totals[kind] += 1
            if twins & set(found):
                hits[kind] += 1
            else:
                misses.append({'kind': kind, 'query': q, 'id': it['id'], 'title': it['title'],
                               'venue': it['venue'], 'artists': it['artists'][:3],
                               'has_text': bool(it['description'].strip()),
                               'got': [store.exhibition(i)['title'] for i in found[:3]]})
    print('exhibitions: %d  (on view or upcoming, %s)' % (len(items), today))
    for kind in totals:
        print('%-16s %3d/%3d  recall@%d %.1f%%' % (kind, hits[kind], totals[kind], LIMIT,
                                                 100 * hits[kind] / totals[kind]))
    print('all              %3d/%3d  %.1f%%' % (sum(hits.values()), sum(totals.values()),
                                               100 * sum(hits.values()) / sum(totals.values())))
    if out:
        out.write_text(json.dumps({'today': str(today), 'totals': totals, 'hits': hits, 'misses': misses},
                                  ensure_ascii=False, indent=1), encoding='utf-8')
    store.db.close()


if __name__ == '__main__':
    main()
