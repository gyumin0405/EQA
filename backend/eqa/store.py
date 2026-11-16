"""SQLite store. One file shared by the web app and the MCP server process (WAL mode)."""
import json
import sqlite3

import sqlite_vec
from datetime import datetime, timezone

from . import domain

SCHEMA = [
    # version 1
    """
    CREATE TABLE venues (
        id INTEGER PRIMARY KEY, name TEXT NOT NULL, website TEXT, address TEXT, district TEXT,
        created_at TEXT NOT NULL, dismissed_at TEXT);
    CREATE TABLE venue_keys (key TEXT PRIMARY KEY, venue_id INTEGER NOT NULL REFERENCES venues(id));
    CREATE TABLE sources (
        id INTEGER PRIMARY KEY, kind TEXT NOT NULL CHECK (kind IN ('portal','venue_site')),
        url TEXT NOT NULL UNIQUE, name TEXT NOT NULL, venue_id INTEGER REFERENCES venues(id),
        schedule_days INTEGER NOT NULL DEFAULT 7,
        status TEXT NOT NULL DEFAULT 'new' CHECK (status IN ('new','learning','active','broken','paused')),
        skill_name TEXT, last_fast_at TEXT, last_learn_at TEXT, last_error TEXT, created_at TEXT NOT NULL);
    CREATE TABLE posters (
        id TEXT PRIMARY KEY, width INTEGER, height INTEGER, origin_url TEXT, phash TEXT,
        confidence REAL, created_at TEXT NOT NULL);
    CREATE TABLE exhibitions (
        id INTEGER PRIMARY KEY, venue_id INTEGER REFERENCES venues(id), venue_name TEXT,
        title TEXT NOT NULL, title_aliases TEXT NOT NULL DEFAULT '[]', artists TEXT NOT NULL DEFAULT '[]',
        start_date TEXT, end_date TEXT, start_date_assumed INTEGER NOT NULL DEFAULT 0,
        period_from_image INTEGER NOT NULL DEFAULT 0, description TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL CHECK (status IN ('proposed','candidate','deleted')),
        review_reasons TEXT NOT NULL DEFAULT '[]', auto_registered_at TEXT, reviewed_at TEXT,
        poster_id TEXT REFERENCES posters(id), created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
    CREATE TABLE exhibition_links (
        source_id INTEGER NOT NULL REFERENCES sources(id), page_url TEXT NOT NULL,
        exhibition_id INTEGER NOT NULL REFERENCES exhibitions(id),
        first_seen_at TEXT NOT NULL, last_seen_at TEXT NOT NULL, PRIMARY KEY (source_id, page_url));
    CREATE TABLE suppressions (identity TEXT PRIMARY KEY, title TEXT, created_at TEXT NOT NULL);
    CREATE TABLE runs (
        id INTEGER PRIMARY KEY, kind TEXT NOT NULL CHECK (kind IN ('learn','repair','fast','curate')),
        source_id INTEGER REFERENCES sources(id),
        status TEXT NOT NULL CHECK (status IN ('queued','running','completed','failed','stopped')),
        started_at TEXT NOT NULL, ended_at TEXT, tool_calls INTEGER NOT NULL DEFAULT 0,
        summary TEXT, error TEXT);
    CREATE TABLE run_events (
        run_id INTEGER NOT NULL REFERENCES runs(id), seq INTEGER NOT NULL, t REAL NOT NULL,
        type TEXT NOT NULL, tool TEXT, text TEXT, PRIMARY KEY (run_id, seq));
    CREATE INDEX exhibitions_venue ON exhibitions(venue_id, end_date);
    """,
    # version 2: pages judged not worth saving are not asked about again on every check
    """
    CREATE TABLE skipped_pages (
        source_id INTEGER NOT NULL REFERENCES sources(id), page_url TEXT NOT NULL, reason TEXT NOT NULL,
        skipped_at TEXT NOT NULL, PRIMARY KEY (source_id, page_url));
    """,
    # version 3: the curator's index and conversations
    """
    ALTER TABLE exhibitions ADD COLUMN indexed_digest TEXT;
    CREATE TABLE chunks (
        id INTEGER PRIMARY KEY, exhibition_id INTEGER NOT NULL REFERENCES exhibitions(id),
        ord INTEGER NOT NULL, kind TEXT NOT NULL CHECK (kind IN ('text','meta')), text TEXT NOT NULL);
    CREATE INDEX chunks_exhibition ON chunks(exhibition_id);
    CREATE VIRTUAL TABLE chunks_vec USING vec0(embedding float[384] distance_metric=cosine);
    CREATE VIRTUAL TABLE chunks_fts USING fts5(text, tokenize='trigram');
    CREATE TABLE curator_threads (
        id INTEGER PRIMARY KEY, title TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
    CREATE TABLE curator_messages (
        id INTEGER PRIMARY KEY, thread_id INTEGER NOT NULL REFERENCES curator_threads(id),
        role TEXT NOT NULL CHECK (role IN ('user','assistant')), text TEXT NOT NULL,
        citations TEXT NOT NULL DEFAULT '[]', run_id INTEGER REFERENCES runs(id), created_at TEXT NOT NULL);
    """,
    # version 4: where a venue is, decided once (a venue site can list branches outside Seoul)
    """
    ALTER TABLE venues ADD COLUMN region TEXT CHECK (region IN ('seoul','outside'));
    """,
    # version 5: how the region was decided, and the page the address was read from; a map, a
    # search or the user replaces Jev's guess (2026-11-01)
    """
    ALTER TABLE venues ADD COLUMN region_by TEXT
        CHECK (region_by IN ('address','kakao','search','osm','user','judge'));
    ALTER TABLE venues ADD COLUMN address_url TEXT;
    UPDATE venues SET region_by='judge' WHERE region IS NOT NULL;
    """,
    # version 6: permanent displays roll a month at a time; questions can be deleted (2026-11-01)
    """
    ALTER TABLE exhibitions ADD COLUMN permanent INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE curator_threads ADD COLUMN deleted_at TEXT;
    """,
    # version 7: the user stars exhibitions to keep; one not opened yet is marked new on the grid
    # (2026-11-03). Everything found before this counts as already seen.
    """
    ALTER TABLE exhibitions ADD COLUMN bookmarked_at TEXT;
    ALTER TABLE exhibitions ADD COLUMN opened_at TEXT;
    UPDATE exhibitions SET opened_at=created_at;
    """,
    # version 8: where a venue is on the map (2026-11-10), read from the same lookup as its address
    """
    ALTER TABLE venues ADD COLUMN lat REAL;
    ALTER TABLE venues ADD COLUMN lng REAL;
    """,
    # version 9: taste records (docs/taste-design.md, 2026-11-16). A star is an `interest`; liked,
    # disliked and want are the user's reaction, one at a time per exhibition, with a line of why.
    # Records outlive the exhibition (title and venue are kept), and a replaced or withdrawn one is
    # kept with deleted_at, not removed. Stars given before this become interest records.
    """
    CREATE TABLE taste_signals (
        id INTEGER PRIMARY KEY, exhibition_id INTEGER, title TEXT, venue TEXT,
        kind TEXT NOT NULL CHECK (kind IN ('interest','liked','disliked','want','note')),
        note TEXT NOT NULL DEFAULT '', origin TEXT NOT NULL CHECK (origin IN ('star','sheet','chat','page')),
        created_at TEXT NOT NULL, deleted_at TEXT);
    CREATE INDEX taste_signals_exhibition ON taste_signals(exhibition_id, kind);
    INSERT INTO taste_signals (exhibition_id, title, venue, kind, origin, created_at)
        SELECT id, title, venue_name, 'interest', 'star', bookmarked_at FROM exhibitions
        WHERE bookmarked_at IS NOT NULL AND status<>'deleted';
    """,
    # version 10: principles the user writes on the taste page; they outrank the agent's summary
    # (docs/taste-design.md, 2026-11-16). Deleting keeps the row for undo.
    """
    CREATE TABLE taste_principles (
        id INTEGER PRIMARY KEY, text TEXT NOT NULL, ord INTEGER NOT NULL,
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT);
    """,
]


def _v11_taste_profiles(db, number):
    """version 11: the taste summary the `taste` agent writes, claims the user rejected, and `taste`
    as a run kind (2026-11-16). SQLite cannot alter a CHECK in place; widening the runs.kind list
    is the documented writable_schema edit (the rows already satisfy the wider list)."""
    db.executescript("""BEGIN IMMEDIATE;
    CREATE TABLE taste_profiles (
        id INTEGER PRIMARY KEY, claims TEXT NOT NULL, run_id INTEGER REFERENCES runs(id),
        status TEXT NOT NULL CHECK (status IN ('current','superseded','reverted')),
        created_at TEXT NOT NULL, adopted_at TEXT NOT NULL);
    CREATE TABLE taste_rejections (
        id INTEGER PRIMARY KEY, text TEXT NOT NULL, claim TEXT NOT NULL, created_at TEXT NOT NULL, deleted_at TEXT);
    """)
    old = db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='runs'").fetchone()[0]
    new = old.replace("'fast','curate')", "'fast','curate','taste')")
    if "'taste'" in old:   # already widened
        db.execute('PRAGMA user_version=%d' % number)
        db.execute('COMMIT')
        return
    if new == old:
        db.execute('ROLLBACK')
        raise RuntimeError('runs.kind check not as expected')
    version = db.execute('PRAGMA schema_version').fetchone()[0]
    db.execute('PRAGMA writable_schema=ON')
    db.execute("UPDATE sqlite_master SET sql=? WHERE type='table' AND name='runs'", (new,))
    db.execute('PRAGMA schema_version=%d' % (version + 1))
    db.execute('PRAGMA writable_schema=OFF')
    db.execute('PRAGMA user_version=%d' % number)
    db.execute('COMMIT')


SCHEMA.append(_v11_taste_profiles)
# version 12: an answer may offer to keep what the user said about their taste; the record made
# when they accept (docs/taste-design.md, step 4, 2026-11-16)
SCHEMA.append("""
    ALTER TABLE curator_messages ADD COLUMN taste_suggestion TEXT;
    ALTER TABLE curator_messages ADD COLUMN taste_signal_id INTEGER;
    """)

TASTE_TEXT_MAX = 300

REACTIONS = ('liked', 'disliked', 'want')


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def now_precise():
    """For taste records and summaries: "changed since the summary" must tell apart two moments in
    the same second. Sorts after a seconds-only stamp of that second."""
    return datetime.now(timezone.utc).isoformat(timespec='microseconds')


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(str(path), timeout=30, isolation_level=None, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.enable_load_extension(True)
        sqlite_vec.load(self.db)
        self.db.enable_load_extension(False)
        # WAL is a property of the file; switching it needs an exclusive lock, which another
        # process may hold (Windows then reports "disk I/O error"), so only switch once.
        if self.db.execute('PRAGMA journal_mode').fetchone()[0].lower() != 'wal':
            self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA foreign_keys=ON')
        self.migrate()

    def migrate(self):
        version = self.db.execute('PRAGMA user_version').fetchone()[0]
        for number, script in enumerate(SCHEMA[version:], start=version + 1):
            if callable(script):   # a step plain SQL cannot say; it commits its own transaction
                script(self.db, number)
                continue
            self.db.executescript('BEGIN IMMEDIATE;' + script + 'PRAGMA user_version=%d; COMMIT;' % number)

    def write(self):
        """`with store.write():` — one immediate transaction, safe across processes."""
        return _Transaction(self.db)

    def close(self):
        self.db.close()

    # venues -------------------------------------------------------------------------------
    def venue_for(self, name, *, website=None):
        """The venue a name finds, creating it on first sight. None for an empty name."""
        key = domain.venue_identity(name)
        if not key:
            return None
        row = self.db.execute('SELECT v.* FROM venue_keys k JOIN venues v ON v.id=k.venue_id WHERE k.key=?',
                              (key,)).fetchone()
        if row:
            if website and not row['website']:
                self.db.execute('UPDATE venues SET website=? WHERE id=?', (website, row['id']))
            return dict(row)
        cur = self.db.execute('INSERT INTO venues (name, website, created_at) VALUES (?,?,?)',
                              (name.strip(), website, now()))
        self.db.execute('INSERT INTO venue_keys (key, venue_id) VALUES (?,?)', (key, cur.lastrowid))
        return dict(self.db.execute('SELECT * FROM venues WHERE id=?', (cur.lastrowid,)).fetchone())

    def find_venue(self, name):
        """The venue a name finds, without creating one."""
        row = self.db.execute('SELECT v.* FROM venue_keys k JOIN venues v ON v.id=k.venue_id WHERE k.key=?',
                              (domain.venue_identity(name),)).fetchone()
        return dict(row) if row else None

    def venue(self, venue_id):
        row = self.db.execute('SELECT * FROM venues WHERE id=?', (venue_id,)).fetchone()
        return dict(row) if row else None

    def set_venue_region(self, venue_id, region, by, address=None, url=None):
        """`by`: address | kakao | search | osm | user; `url` is the page the address was read from.
        The user's choice is never replaced by a lookup."""
        self.db.execute('UPDATE venues SET region=?, region_by=?, address=coalesce(?, address), '
                        'address_url=coalesce(?, address_url) WHERE id=? '
                        "AND (coalesce(region_by, '')<>'user' OR ?='user')", (region, by, address, url, venue_id, by))

    def set_venue_point(self, venue_id, lat, lng):
        """Where the venue is drawn on the map."""
        self.db.execute('UPDATE venues SET lat=?, lng=? WHERE id=?', (lat, lng, venue_id))

    def outside_venue_ids(self):
        """Venues placed outside Seoul: their exhibitions are kept but not listed (reversible)."""
        return {r['id'] for r in self.db.execute("SELECT id FROM venues WHERE region='outside'")}

    def related_venue_ids(self, venue_id):
        """This venue and those whose name extends it or that it extends (domain.related_venues)."""
        keys = self.db.execute('SELECT key, venue_id FROM venue_keys').fetchall()
        own = [r['key'] for r in keys if r['venue_id'] == venue_id]
        return {r['venue_id'] for r in keys if any(domain.related_venues(k, r['key']) for k in own)} | {venue_id}

    def rekey_venues(self):
        """Apply the current venue_identity to stored venues; ones that now share a key become one.

        The oldest keeps its name; exhibitions, sources and old keys move to it. Returns
        [(kept name, [merged names])].
        """
        merged = []
        with self.write():
            groups = {}
            for row in self.db.execute('SELECT * FROM venues ORDER BY id').fetchall():
                groups.setdefault(domain.venue_identity(row['name']), []).append(dict(row))
            for key, venues in groups.items():
                keep, rest = venues[0], venues[1:]
                for other in rest:
                    self.db.execute('UPDATE exhibitions SET venue_id=?, venue_name=? WHERE venue_id=?',
                                    (keep['id'], keep['name'], other['id']))
                    self.db.execute('UPDATE sources SET venue_id=? WHERE venue_id=?', (keep['id'], other['id']))
                    self.db.execute('UPDATE venue_keys SET venue_id=? WHERE venue_id=?', (keep['id'], other['id']))
                    self.db.execute('UPDATE venues SET website=coalesce(website, ?), address=coalesce(address, ?) '
                                    'WHERE id=?', (other['website'], other['address'], keep['id']))
                    if other['region'] and not keep['region']:
                        self.set_venue_region(keep['id'], other['region'], other['region_by'])
                    self.db.execute('DELETE FROM venues WHERE id=?', (other['id'],))
                self.db.execute('INSERT OR REPLACE INTO venue_keys (key, venue_id) VALUES (?,?)', (key, keep['id']))
                if rest:
                    merged.append((keep['name'], [v['name'] for v in rest]))
        return merged

    # sources ------------------------------------------------------------------------------
    def add_source(self, url, name, kind, *, venue_id=None, schedule_days=7):
        with self.write():
            row = self.db.execute('SELECT id FROM sources WHERE url=?', (url,)).fetchone()
            if row:
                return row['id']
            return self.db.execute(
                'INSERT INTO sources (kind,url,name,venue_id,schedule_days,created_at) VALUES (?,?,?,?,?,?)',
                (kind, url, name, venue_id, schedule_days, now())).lastrowid

    def source(self, source_id):
        row = self.db.execute('SELECT * FROM sources WHERE id=?', (source_id,)).fetchone()
        return dict(row) if row else None

    def source_by_url(self, url):
        row = self.db.execute('SELECT * FROM sources WHERE url=?', (url,)).fetchone()
        return dict(row) if row else None

    def sources(self):
        return [dict(r) for r in self.db.execute('SELECT * FROM sources ORDER BY id')]

    def update_source(self, source_id, **fields):
        allowed = {'status', 'skill_name', 'last_fast_at', 'last_learn_at', 'last_error', 'schedule_days', 'name'}
        if not fields or set(fields) - allowed:
            raise ValueError('unknown_source_field')
        with self.write():
            self.db.execute('UPDATE sources SET %s WHERE id=?' % ','.join('%s=?' % k for k in fields),
                            (*fields.values(), source_id))

    # exhibitions --------------------------------------------------------------------------
    def exhibition(self, exhibition_id):
        row = self.db.execute('SELECT * FROM exhibitions WHERE id=?', (exhibition_id,)).fetchone()
        return _exhibition(row) if row else None

    def exhibitions(self, *, status=None, venue_id=None):
        sql, args = 'SELECT * FROM exhibitions WHERE 1=1', []
        if status:
            sql += ' AND status=?'
            args.append(status)
        if venue_id:
            sql += ' AND venue_id=?'
            args.append(venue_id)
        return [_exhibition(r) for r in self.db.execute(sql + ' ORDER BY end_date, id', args)]

    def same_period(self, start_date, end_date):
        """Exhibitions anywhere printed with exactly this period (not deleted)."""
        return [_exhibition(r) for r in self.db.execute(
            "SELECT * FROM exhibitions WHERE start_date=? AND end_date=? AND start_date_assumed=0 "
            "AND status<>'deleted' ORDER BY id", (start_date, end_date))]

    def linked(self, source_id, page_url):
        row = self.db.execute('SELECT exhibition_id FROM exhibition_links WHERE source_id=? AND page_url=?',
                              (source_id, page_url)).fetchone()
        return row['exhibition_id'] if row else None

    def known_pages(self, source_id):
        return {r['page_url'] for r in self.db.execute('SELECT page_url FROM exhibition_links WHERE source_id=?',
                                                       (source_id,))}

    def skip_page(self, source_id, page_url, reason):
        with self.write():
            self.db.execute('INSERT OR REPLACE INTO skipped_pages (source_id, page_url, reason, skipped_at) '
                            'VALUES (?,?,?,?)', (source_id, page_url, reason, now()))

    def skipped_pages(self, source_id):
        return {r['page_url'] for r in self.db.execute('SELECT page_url FROM skipped_pages WHERE source_id=?',
                                                       (source_id,))}

    def is_suppressed(self, item):
        return self.db.execute('SELECT 1 FROM suppressions WHERE identity=?',
                               (domain.identity(item),)).fetchone() is not None

    def insert_exhibition(self, item, *, status, review_reasons, auto_registered):
        stamp = now()
        return self.db.execute(
            'INSERT INTO exhibitions (venue_id, venue_name, title, title_aliases, artists, start_date, end_date, '
            'start_date_assumed, period_from_image, description, status, review_reasons, auto_registered_at, '
            'created_at, updated_at, permanent) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (item.get('venue_id'), item.get('venue'), item['title'], json.dumps(item.get('title_aliases') or [],
             ensure_ascii=False), json.dumps(item.get('artists') or [], ensure_ascii=False),
             item.get('start_date'), item.get('end_date'), int(bool(item.get('start_date_assumed'))),
             int(bool(item.get('period_from_image'))), item.get('description') or '', status,
             json.dumps(review_reasons), stamp if auto_registered else None, stamp, stamp,
             int(bool(item.get('permanent'))))).lastrowid

    def merge_into(self, exhibition_id, item):
        """A new reading of a known exhibition: fill gaps, keep its review state.

        A real start replaces an assumed one (2026-10-17); a reading under another title is kept
        as an alias (2026-09-24).
        """
        old = self.exhibition(exhibition_id)
        aliases = list(dict.fromkeys(old['title_aliases'] + ([item['title']] if item['title'] != old['title'] else [])))
        start, assumed = old['start_date'], old['start_date_assumed']
        if assumed and domain.read_start(item):
            start, assumed = item['start_date'], False
        end = old['end_date'] or item.get('end_date')
        if old['permanent'] and assumed and item.get('end_date'):   # seen again: another month
            end = max(end, item['end_date'])
        self.db.execute(
            'UPDATE exhibitions SET title_aliases=?, artists=?, start_date=?, start_date_assumed=?, end_date=?, '
            'description=?, updated_at=? WHERE id=?',
            (json.dumps(aliases, ensure_ascii=False), json.dumps(old['artists'] or item.get('artists') or [],
             ensure_ascii=False), start, int(assumed), end,
             old['description'] if len(old['description']) >= len(item.get('description') or '') else item['description'],
             now(), exhibition_id))

    def link(self, source_id, page_url, exhibition_id):
        stamp = now()
        self.db.execute(
            'INSERT INTO exhibition_links (source_id, page_url, exhibition_id, first_seen_at, last_seen_at) '
            'VALUES (?,?,?,?,?) ON CONFLICT (source_id, page_url) DO UPDATE SET last_seen_at=excluded.last_seen_at',
            (source_id, page_url, exhibition_id, stamp, stamp))

    def set_poster(self, exhibition_id, poster):
        with self.write():
            self.db.execute('INSERT OR IGNORE INTO posters (id,width,height,origin_url,phash,confidence,created_at) '
                            'VALUES (?,?,?,?,?,?,?)', (poster['id'], poster['width'], poster['height'],
                                                       poster['origin_url'], poster['phash'], poster.get('confidence'), now()))
            self.db.execute('UPDATE exhibitions SET poster_id=? WHERE id=? AND poster_id IS NULL',
                            (poster['id'], exhibition_id))

    def delete_exhibition(self, exhibition_id):
        """Deleting is not a dislike; a minimal identity record stops it coming back."""
        item = self.exhibition(exhibition_id)
        if item is None:
            raise ValueError('no_exhibition')
        with self.write():
            self.db.execute('UPDATE exhibitions SET status=?, updated_at=? WHERE id=?', ('deleted', now(), exhibition_id))
            self.db.execute('INSERT OR IGNORE INTO suppressions (identity, title, created_at) VALUES (?,?,?)',
                            (domain.identity(item), item['title'], now()))

    def remove_exhibition(self, exhibition_id, reason):
        """Take out one that should never have been saved, as if it had been skipped then.

        Unlike delete_exhibition this is not the user's dismissal: no identity record, the row goes,
        and its pages are remembered as skipped so checks do not read them again.
        """
        with self.write():
            for link in self.db.execute('SELECT source_id, page_url FROM exhibition_links WHERE exhibition_id=?',
                                        (exhibition_id,)).fetchall():
                self.db.execute('INSERT OR REPLACE INTO skipped_pages (source_id, page_url, reason, skipped_at) '
                                'VALUES (?,?,?,?)', (link['source_id'], link['page_url'], reason, now()))
            self.db.execute('DELETE FROM exhibition_links WHERE exhibition_id=?', (exhibition_id,))
            self._forget(exhibition_id)

    def absorb_exhibition(self, keep_id, drop_id):
        """Two rows found to be one exhibition: the second's reading, pages and poster join the first."""
        keep, drop = self.exhibition(keep_id), self.exhibition(drop_id)
        with self.write():
            self.merge_into(keep_id, drop)
            title = domain.plain_title(keep['title'], drop['title'])
            if title != keep['title']:   # show the plain one; the tagged one stays an alias
                aliases = [t for t in self.exhibition(keep_id)['title_aliases'] if t != title] + [keep['title']]
                self.db.execute('UPDATE exhibitions SET title=?, title_aliases=? WHERE id=?',
                                (title, json.dumps(aliases, ensure_ascii=False), keep_id))
            if not keep['venue_id'] and drop['venue_id']:
                self.db.execute('UPDATE exhibitions SET venue_id=?, venue_name=? WHERE id=?',
                                (drop['venue_id'], drop['venue_name'], keep_id))
            self.db.execute('UPDATE exhibition_links SET exhibition_id=? WHERE exhibition_id=?', (keep_id, drop_id))
            self.db.execute('UPDATE exhibitions SET poster_id=coalesce(poster_id, ?), '
                            'bookmarked_at=coalesce(bookmarked_at, ?) WHERE id=?',
                            (drop['poster_id'], drop['bookmarked_at'], keep_id))
            self._absorb_signals(keep_id, drop_id)
            self._forget(drop_id)

    def _absorb_signals(self, keep_id, drop_id):
        """The dropped row's taste records join the kept one; if both carry a live reaction (or
        interest), the earlier one is retired so one of each stays live."""
        self.db.execute('UPDATE taste_signals SET exhibition_id=? WHERE exhibition_id=?', (keep_id, drop_id))
        for kinds in (REACTIONS, ('interest',)):
            live = self.db.execute('SELECT id FROM taste_signals WHERE exhibition_id=? AND deleted_at IS NULL AND kind IN (%s) '
                                   'ORDER BY created_at DESC, id DESC' % ','.join('?' * len(kinds)), (keep_id, *kinds)).fetchall()
            for row in live[1:]:
                self.db.execute('UPDATE taste_signals SET deleted_at=? WHERE id=?', (now_precise(), row['id']))

    def _forget(self, exhibition_id):
        # Taste records stay (with the title and venue they were given under), unlinked.
        self.db.execute('UPDATE taste_signals SET exhibition_id=NULL WHERE exhibition_id=?', (exhibition_id,))
        for (chunk_id,) in self.db.execute('SELECT id FROM chunks WHERE exhibition_id=?', (exhibition_id,)).fetchall():
            self.db.execute('DELETE FROM chunks_vec WHERE rowid=?', (chunk_id,))
            self.db.execute('DELETE FROM chunks_fts WHERE rowid=?', (chunk_id,))
        self.db.execute('DELETE FROM chunks WHERE exhibition_id=?', (exhibition_id,))
        self.db.execute('DELETE FROM exhibitions WHERE id=?', (exhibition_id,))

    def restore_exhibition(self, exhibition_id):
        """Undo a delete: back on the list, and the identity record that blocked it is removed."""
        item = self.exhibition(exhibition_id)
        if item is None or item['status'] != 'deleted':
            raise ValueError('not_deleted')
        with self.write():
            self.db.execute("UPDATE exhibitions SET status='candidate', updated_at=? WHERE id=?", (now(), exhibition_id))
            self.db.execute('DELETE FROM suppressions WHERE identity=?', (domain.identity(item),))

    def extend_permanent(self, exhibition_id, until):
        """A permanent display seen again runs to `until` (a month from the sighting)."""
        self.db.execute('UPDATE exhibitions SET end_date=max(coalesce(end_date, ?), ?) '
                        'WHERE id=? AND permanent=1 AND start_date_assumed=1', (until, until, exhibition_id))

    def set_bookmark(self, exhibition_id, on):
        """A star is also an `interest` taste record; taking it off withdraws the record."""
        with self.write():
            stamp = now_precise()
            live = self._live_signal(exhibition_id, ('interest',))
            if on:   # starring twice keeps the first time
                self.db.execute('UPDATE exhibitions SET bookmarked_at=coalesce(bookmarked_at, ?) WHERE id=?',
                                (stamp, exhibition_id))
                if live is None:
                    self._add_signal(exhibition_id, 'interest', '', 'star', stamp)
            else:
                self.db.execute('UPDATE exhibitions SET bookmarked_at=NULL WHERE id=?', (exhibition_id,))
                if live is not None:
                    self.db.execute('UPDATE taste_signals SET deleted_at=? WHERE id=?', (stamp, live['id']))

    # taste --------------------------------------------------------------------------------
    def _live_signal(self, exhibition_id, kinds):
        row = self.db.execute('SELECT * FROM taste_signals WHERE exhibition_id=? AND deleted_at IS NULL AND kind IN (%s) '
                              'ORDER BY created_at DESC, id DESC LIMIT 1' % ','.join('?' * len(kinds)),
                              (exhibition_id, *kinds)).fetchone()
        return dict(row) if row else None

    def _add_signal(self, exhibition_id, kind, note, origin, stamp):
        item = self.exhibition(exhibition_id) if exhibition_id else None
        return self.db.execute(
            'INSERT INTO taste_signals (exhibition_id, title, venue, kind, note, origin, created_at) VALUES (?,?,?,?,?,?,?)',
            (exhibition_id, item and item['title'], item and item['venue'], kind, note, origin, stamp)).lastrowid

    def reaction(self, exhibition_id):
        """The user's live reaction to an exhibition (liked | disliked | want, with a note), or None."""
        return self._live_signal(exhibition_id, REACTIONS)

    def set_reaction(self, exhibition_id, kind, note='', origin='sheet'):
        """Replace the live reaction. The same kind and note again changes nothing; a new one keeps
        the old as history (deleted_at). kind None withdraws it."""
        if kind is not None and kind not in REACTIONS:
            raise ValueError('kind')
        note = (note or '').strip()[:TASTE_TEXT_MAX]
        with self.write():
            live = self.reaction(exhibition_id)
            if live and kind == live['kind'] and note == live['note']:
                return live
            stamp = now_precise()
            if live:
                self.db.execute('UPDATE taste_signals SET deleted_at=? WHERE id=?', (stamp, live['id']))
            if kind is not None:
                self._add_signal(exhibition_id, kind, note, origin, stamp)
        return self.reaction(exhibition_id)

    def taste_signals(self, *, include_deleted=False):
        """Taste records, newest first; the exhibition's current title when it is still there."""
        sql = ('SELECT s.*, coalesce(e.title, s.title) AS title, coalesce(e.venue_name, s.venue) AS venue '
               'FROM taste_signals s LEFT JOIN exhibitions e ON e.id=s.exhibition_id')
        if not include_deleted:
            sql += ' WHERE s.deleted_at IS NULL'
        return [dict(r) for r in self.db.execute(sql + ' ORDER BY s.created_at DESC, s.id DESC')]

    def add_note(self, text, origin='page'):
        """"이런 전시가 좋다" said without a particular exhibition. Returns the record id."""
        text = (text or '').strip()[:TASTE_TEXT_MAX]
        if not text:
            raise ValueError('empty')
        with self.write():
            return self._add_signal(None, 'note', text, origin, now_precise())

    def set_note_deleted(self, signal_id, deleted):
        """Withdraw (or undo withdrawing) a free note. Stars and reactions change on their exhibition.
        False when there is no such note."""
        with self.write():
            return self.db.execute("UPDATE taste_signals SET deleted_at=? WHERE id=? AND kind='note'",
                                   (now_precise() if deleted else None, signal_id)).rowcount == 1

    def principles(self):
        return [dict(r) for r in self.db.execute(
            'SELECT id, text, ord, created_at, updated_at FROM taste_principles WHERE deleted_at IS NULL ORDER BY ord, id')]

    def add_principle(self, text):
        text = (text or '').strip()[:TASTE_TEXT_MAX]
        if not text:
            raise ValueError('empty')
        with self.write():
            stamp = now()
            last = self.db.execute('SELECT coalesce(max(ord), 0) FROM taste_principles').fetchone()[0]
            return self.db.execute('INSERT INTO taste_principles (text, ord, created_at, updated_at) VALUES (?,?,?,?)',
                                   (text, last + 1, stamp, stamp)).lastrowid

    def update_principle(self, principle_id, text):
        text = (text or '').strip()[:TASTE_TEXT_MAX]
        if not text:
            raise ValueError('empty')
        with self.write():
            return self.db.execute('UPDATE taste_principles SET text=?, updated_at=? WHERE id=? AND deleted_at IS NULL',
                                   (text, now(), principle_id)).rowcount == 1

    def set_principle_deleted(self, principle_id, deleted):
        with self.write():
            return self.db.execute('UPDATE taste_principles SET deleted_at=? WHERE id=?',
                                   (now() if deleted else None, principle_id)).rowcount == 1

    def order_principles(self, ids):
        """Put the live principles in this order; ids must be exactly the live ones."""
        live = {p['id'] for p in self.principles()}
        if set(ids) != live or len(ids) != len(live):
            raise ValueError('ids')
        with self.write():
            for position, principle_id in enumerate(ids, start=1):
                self.db.execute('UPDATE taste_principles SET ord=? WHERE id=?', (position, principle_id))

    def bookmarked(self):
        """Starred and not deleted, the latest star first."""
        return [_exhibition(r) for r in self.db.execute(
            "SELECT * FROM exhibitions WHERE bookmarked_at IS NOT NULL AND status<>'deleted' ORDER BY bookmarked_at DESC, id DESC")]

    def mark_opened(self, exhibition_id):
        with self.write():
            self.db.execute('UPDATE exhibitions SET opened_at=? WHERE id=? AND opened_at IS NULL', (now(), exhibition_id))

    def mark_reviewed(self, exhibition_id):
        with self.write():
            self.db.execute('UPDATE exhibitions SET reviewed_at=? WHERE id=?', (now(), exhibition_id))

    # runs ---------------------------------------------------------------------------------
    def start_run(self, kind, source_id=None, *, status='running'):
        with self.write():
            return self.db.execute('INSERT INTO runs (kind, source_id, status, started_at) VALUES (?,?,?,?)',
                                   (kind, source_id, status, now())).lastrowid

    def set_run_status(self, run_id, status):
        with self.write():
            self.db.execute('UPDATE runs SET status=?, started_at=? WHERE id=?', (status, now(), run_id))

    def pending_run(self, source_id):
        row = self.db.execute("SELECT id FROM runs WHERE source_id=? AND status IN ('queued','running') "
                              "AND kind IN ('learn','repair') ORDER BY id DESC LIMIT 1", (source_id,)).fetchone()
        return row['id'] if row else None

    def interrupt_unfinished_runs(self):
        """At start-up nothing is running yet: runs left queued or running belong to a stopped app."""
        with self.write():
            self.db.execute("UPDATE runs SET status='failed', ended_at=?, error='app_restarted' "
                            "WHERE status IN ('queued','running')", (now(),))
            self.db.execute("UPDATE sources SET status=CASE WHEN skill_name IS NULL THEN 'new' ELSE 'broken' END, "
                            "last_error='app restarted during an agent run' WHERE status='learning'")

    def add_event(self, run_id, seq, t, kind, tool=None, text=None):
        with self.write():
            self.db.execute('INSERT INTO run_events (run_id, seq, t, type, tool, text) VALUES (?,?,?,?,?,?)',
                            (run_id, seq, t, kind, tool, (text or '')[:2000]))

    def finish_run(self, run_id, status, *, tool_calls=0, summary=None, error=None):
        with self.write():
            self.db.execute('UPDATE runs SET status=?, ended_at=?, tool_calls=?, summary=?, error=? WHERE id=?',
                            (status, now(), tool_calls, json.dumps(summary, ensure_ascii=False) if summary else None,
                             error, run_id))

    def run(self, run_id):
        row = self.db.execute('SELECT * FROM runs WHERE id=?', (run_id,)).fetchone()
        return dict(row) if row else None

    def events(self, run_id, after=-1):
        return [dict(r) for r in self.db.execute('SELECT * FROM run_events WHERE run_id=? AND seq>? ORDER BY seq',
                                                 (run_id, after))]


class _Transaction:
    def __init__(self, db):
        self.db = db

    def __enter__(self):
        if not self.db.in_transaction:
            self.db.execute('BEGIN IMMEDIATE')
            self.owner = True
        else:
            self.owner = False
        return self.db

    def __exit__(self, kind, value, trace):
        if self.owner:
            self.db.execute('ROLLBACK' if kind else 'COMMIT')


def _exhibition(row):
    item = dict(row)
    for key in ('title_aliases', 'artists', 'review_reasons'):
        item[key] = json.loads(item[key])
    item['start_date_assumed'] = bool(item['start_date_assumed'])
    item['period_from_image'] = bool(item['period_from_image'])
    item['permanent'] = bool(item['permanent'])
    item['venue'] = item['venue_name']
    return item
