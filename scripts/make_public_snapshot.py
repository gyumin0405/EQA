"""Make the public demo's data from the local app data (docs/deploy.md).

    .venv\\Scripts\\python.exe -X utf8 scripts\\make_public_snapshot.py [out-dir]   (default deploy/data)

What leaves the copy:
- Exhibitions linked to art-map.co.kr, even when another source also found them: art-map's terms
  forbid copying and redistributing its content, and the app cannot tell which part of a merged
  exhibition's text or poster came from art-map. The art-map source and its links go too.
- Exhibitions already deleted, and their passages.
- Everything personal: stars, opened marks, reactions and notes, principles, taste summaries,
  curator questions, agent runs and their logs.
The local data is only read. Posters the remaining exhibitions use are copied beside the database.
"""
import shutil
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))

from eqa import config, index  # noqa: E402
from eqa.store import Store  # noqa: E402

BANNED_HOSTS = ('art-map.co.kr',)
PERSONAL = ['run_events', 'curator_messages', 'curator_threads', 'taste_rejections', 'taste_profiles',
            'taste_principles', 'taste_signals', 'runs', 'skipped_pages']   # referring tables first


def main():
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / 'deploy' / 'data'
    out.mkdir(parents=True, exist_ok=True)
    target = out / 'app.db'
    if target.exists():
        target.unlink()
    source = sqlite3.connect('file:%s?mode=ro' % config.shared_db_path().as_posix(), uri=True)
    copy = sqlite3.connect(target)
    source.backup(copy)
    source.close()
    copy.close()

    store = Store(target)
    db = store.db
    banned = [r['id'] for r in db.execute('SELECT id, url FROM sources')
              if any(h in r['url'] for h in BANNED_HOSTS)]
    marks = ','.join('?' * len(banned)) or 'NULL'
    drop = [r['id'] for r in db.execute(
        "SELECT id FROM exhibitions WHERE status<>'candidate' OR id IN "
        "(SELECT exhibition_id FROM exhibition_links WHERE source_id IN (%s))" % marks, banned)]
    with store.write():   # personal records first: runs and records point at sources and exhibitions
        for table in PERSONAL:
            db.execute('DELETE FROM %s' % table)
    for exhibition_id in drop:
        index._drop(store, exhibition_id)
    with store.write():
        for exhibition_id in drop:
            db.execute('DELETE FROM exhibition_links WHERE exhibition_id=?', (exhibition_id,))
            db.execute('DELETE FROM exhibitions WHERE id=?', (exhibition_id,))
        db.execute('DELETE FROM exhibition_links WHERE source_id IN (%s)' % marks, banned)
        db.execute('DELETE FROM sources WHERE id IN (%s)' % marks, banned)
        db.execute('UPDATE exhibitions SET bookmarked_at=NULL, opened_at=CURRENT_TIMESTAMP')
        db.execute('DELETE FROM posters WHERE id NOT IN (SELECT poster_id FROM exhibitions WHERE poster_id IS NOT NULL)')
    left = db.execute("SELECT COUNT(*) FROM exhibitions WHERE status='candidate'").fetchone()[0]
    posters = [r[0] for r in db.execute('SELECT id FROM posters')]
    store.close()
    clean = sqlite3.connect(target)
    clean.execute('VACUUM')
    clean.close()

    folder = out / 'posters'
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir()
    kept = 0
    for name in posters:
        found = config.posters_dir() / ('%s.webp' % name)
        if found.exists():
            shutil.copy2(found, folder / found.name)
            kept += 1
    print('removed %d exhibitions (art-map or deleted), %d listed, %d posters -> %s'
          % (len(drop), left, kept, out))


if __name__ == '__main__':
    main()
