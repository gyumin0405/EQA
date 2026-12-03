"""The curator's index: listed exhibitions' own text, searchable by meaning and by words.

Only exhibitions on the list (status candidate) are indexed; a deleted or merely proposed one
is never found. Vectors (sqlite-vec, local multilingual E5) and trigram full text (FTS5) are
ranked separately and merged by reciprocal rank, one passage per exhibition.
"""
import hashlib
import json
import math
import re
import threading
from datetime import date, timedelta

from . import config, domain

MODEL = 'intfloat/multilingual-e5-small'
REVISION = '614241f622f53c4eeff9890bdc4f31cfecc418b3'
CHUNK_CHARS = 500
RRF_K = 60
POOL = 80


class E5:
    """Local embeddings; loaded on first use (about 9 s cold), never sent anywhere."""
    dimension = 384

    def __init__(self):
        self.model = None
        self.lock = threading.Lock()   # one encode at a time when a shared server serves many runs

    def encode(self, texts, *, query=False):
        with self.lock:
            return self._encode(texts, query)

    def _encode(self, texts, query):
        if self.model is None:
            from sentence_transformers import SentenceTransformer
            self.model = SentenceTransformer(MODEL, revision=REVISION, device='cpu', local_files_only=True,
                                             cache_folder=str(config.embedding_cache()))
            self.model.max_seq_length = 512
        prefix = 'query: ' if query else 'passage: '
        vectors = self.model.encode([prefix + t for t in texts], batch_size=16, normalize_embeddings=True,
                                    show_progress_bar=False)
        return [[float(x) for x in v] for v in vectors]


_shared = None


def shared_embedder():
    global _shared
    if _shared is None:
        _shared = E5()
    return _shared


def chunks_of(text):
    """Paragraphs joined up to CHUNK_CHARS; a longer paragraph is cut at sentence ends."""
    pieces = []
    for paragraph in [p.strip() for p in re.split(r'\n\s*\n|\n', text or '') if p.strip()]:
        while len(paragraph) > CHUNK_CHARS:
            cut = max(paragraph.rfind(mark, 0, CHUNK_CHARS) for mark in ('. ', '다. ', '? ', '! ', '。'))
            cut = cut + 2 if cut > CHUNK_CHARS // 3 else CHUNK_CHARS
            pieces.append(paragraph[:cut].strip())
            paragraph = paragraph[cut:].strip()
        if paragraph:
            pieces.append(paragraph)
    chunks, current = [], ''
    for piece in pieces:
        if current and len(current) + len(piece) + 1 > CHUNK_CHARS:
            chunks.append(current)
            current = piece
        else:
            current = (current + '\n' + piece).strip()
    if current:
        chunks.append(current)
    return chunks


def header(item):
    artists = ', '.join(item['artists'][:8])
    return ' | '.join(x for x in (item['title'], item['venue'] or '', artists) if x)


def digest(item):
    return hashlib.sha256(json.dumps([item['title'], item['venue'], item['artists'], item['description']],
                                     ensure_ascii=False).encode()).hexdigest()[:32]


def refresh(store, embedder=None):
    """Bring the index in line with the list. Returns counts."""
    embedder = embedder or shared_embedder()
    outside = store.outside_venue_ids()
    listed = {e['id']: e for e in store.exhibitions(status='candidate') if e['venue_id'] not in outside}
    indexed = {r['exhibition_id'] for r in store.db.execute('SELECT DISTINCT exhibition_id FROM chunks')}
    removed = 0
    for exhibition_id in indexed - set(listed):
        _drop(store, exhibition_id)
        removed += 1
    changed = [e for e in listed.values() if e.get('indexed_digest') != digest(e)]
    for item in changed:
        texts = chunks_of(item['description'])
        kinds = ['text'] * len(texts)
        if not texts:   # no intro text: still findable by title, place and artists
            texts, kinds = [header(item)], ['meta']
        vectors = embedder.encode([header(item) + '\n' + t if k == 'text' else t for t, k in zip(texts, kinds)])
        with store.write():
            _drop(store, item['id'])
            for order, (text, kind, vector) in enumerate(zip(texts, kinds, vectors)):
                chunk_id = store.db.execute('INSERT INTO chunks (exhibition_id, ord, kind, text) VALUES (?,?,?,?)',
                                            (item['id'], order, kind, text)).lastrowid
                store.db.execute('INSERT INTO chunks_vec (rowid, embedding) VALUES (?,?)', (chunk_id, json.dumps(vector)))
                store.db.execute('INSERT INTO chunks_fts (rowid, text) VALUES (?,?)', (chunk_id, header(item) + '\n' + text))
            store.db.execute('UPDATE exhibitions SET indexed_digest=? WHERE id=?', (digest(item), item['id']))
    return {'listed': len(listed), 'reindexed': len(changed), 'removed': removed}


def _drop(store, exhibition_id):
    with store.write():
        ids = [r['id'] for r in store.db.execute('SELECT id FROM chunks WHERE exhibition_id=?', (exhibition_id,))]
        for chunk_id in ids:
            store.db.execute('DELETE FROM chunks_vec WHERE rowid=?', (chunk_id,))
            store.db.execute('DELETE FROM chunks_fts WHERE rowid=?', (chunk_id,))
        store.db.execute('DELETE FROM chunks WHERE exhibition_id=?', (exhibition_id,))
        store.db.execute('UPDATE exhibitions SET indexed_digest=NULL WHERE id=?', (exhibition_id,))


DISTRICT = re.compile(r'[가-힣]{1,4}구(?![가-힣])')


def district_of(address):
    """'종로구' from '서울 종로구 율곡로 83'; None without an address."""
    found = DISTRICT.search(address or '')
    return found.group(0) if found else None


def km_between(a, b):
    """Straight-line kilometres between two (lat, lng) points."""
    lat1, lng1, lat2, lng2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(h))


def where(store, item, near=None):
    """Where an exhibition's venue is, for the curator: district, address and, given a point to
    measure from, the straight-line distance. Empty when the venue has no known address."""
    venue = store.venue(item['venue_id']) if item.get('venue_id') else None
    if not venue:
        return {}
    out = {'district': district_of(venue['address']), 'address': venue['address']}
    if near and venue['lat'] is not None:
        out['distance_km'] = round(km_between(near, (venue['lat'], venue['lng'])), 1)
    return out


def visible(store, *, when='now', within_days=None, venue=None, district=None, near=None, within_km=1.5, today=None):
    """Exhibition ids the curator may talk about under these conditions (listed, not ended).
    district: a 구 name in the venue's address. near: a (lat, lng) point; only venues within
    `within_km` of it. Either leaves out exhibitions whose venue has no known place."""
    today = today or domain.seoul_today()
    sql = ("SELECT id, start_date, end_date FROM exhibitions WHERE status='candidate' AND (end_date IS NULL OR end_date>=?) "
           "AND (venue_id IS NULL OR venue_id NOT IN (SELECT id FROM venues WHERE region='outside'))")
    args = [today.isoformat()]
    if district:
        sql += ' AND venue_id IN (SELECT id FROM venues WHERE address LIKE ?)'
        args.append('%' + district.strip() + '%')
    if near:
        close = [r['id'] for r in store.db.execute('SELECT id, lat, lng FROM venues WHERE lat IS NOT NULL')
                 if km_between(near, (r['lat'], r['lng'])) <= within_km]
        sql += ' AND venue_id IN (%s)' % (','.join(str(i) for i in close) or 'NULL')
    if venue:
        sql += ' AND venue_name LIKE ?'
        args.append('%' + venue.strip() + '%')
    ids = set()
    horizon = today + timedelta(days=within_days) if within_days else None
    for row in store.db.execute(sql, args):
        start = date.fromisoformat(row['start_date']) if row['start_date'] else None
        if when == 'now' and start and start > today:
            continue
        if when == 'upcoming' and not (start and start > today):
            continue
        if horizon and row['end_date'] and when == 'now' and date.fromisoformat(row['end_date']) > horizon:
            continue
        if horizon and when == 'upcoming' and start > horizon:
            continue
        ids.add(row['id'])
    return ids


def fts_query(text):
    """Trigram FTS needs three characters a term; shorter words are left to the vectors."""
    words = [w for w in re.findall(r'[\w·]+', text) if len(w) >= 3]
    return ' OR '.join('"%s"' % w.replace('"', '') for w in words[:12])


def search(store, query, *, embedder=None, when='any', within_days=None, venue=None, district=None, near=None,
           within_km=1.5, limit=8, today=None):
    """[{exhibition, chunk_id, passage, score}] best first, one passage per exhibition."""
    embedder = embedder or shared_embedder()
    allowed = visible(store, when=when, within_days=within_days, venue=venue, district=district, near=near,
                      within_km=within_km, today=today)
    if not allowed:
        return []
    ranks = {}
    vector = embedder.encode([query], query=True)[0]
    rows = store.db.execute('SELECT rowid, distance FROM chunks_vec WHERE embedding MATCH ? AND k=?',
                            (json.dumps(vector), POOL)).fetchall()
    _rank(ranks, [r['rowid'] for r in rows])
    match = fts_query(query)
    if match:
        rows = store.db.execute('SELECT rowid FROM chunks_fts WHERE chunks_fts MATCH ? ORDER BY rank LIMIT ?',
                                (match, POOL)).fetchall()
        _rank(ranks, [r['rowid'] for r in rows])
    if not ranks:
        return []
    chunk_rows = store.db.execute('SELECT id, exhibition_id, kind, text FROM chunks WHERE id IN (%s)'
                                  % ','.join('?' * len(ranks)), list(ranks)).fetchall()
    best = {}
    for row in chunk_rows:
        if row['exhibition_id'] not in allowed:
            continue
        current = best.get(row['exhibition_id'])
        if current is None or ranks[row['id']] > current[0]:
            best[row['exhibition_id']] = (ranks[row['id']], row)
    ordered = sorted(best.values(), key=lambda pair: -pair[0])[:limit]
    return [{'exhibition': brief(store.exhibition(row['exhibition_id']), store, near), 'chunk_id': row['id'],
             'passage': row['text'], 'passage_kind': row['kind'], 'score': round(score, 4)}
            for score, row in ordered]


def _rank(ranks, ids):
    for position, chunk_id in enumerate(ids):
        ranks[chunk_id] = ranks.get(chunk_id, 0.0) + 1.0 / (RRF_K + position + 1)


def brief(item, store=None, near=None):
    """What the curator sees of an exhibition; with a store, also where its venue is."""
    return {'id': item['id'], 'title': item['title'], 'venue': item['venue'], 'artists': item['artists'][:10],
            'start_date': None if item['start_date_assumed'] else item['start_date'], 'end_date': item['end_date'],
            'poster': bool(item['poster_id']), **(where(store, item, near) if store else {})}
