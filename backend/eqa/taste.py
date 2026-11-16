"""The taste summary (docs/taste-design.md, step 3): what the `taste` agent reads, how its claims are
checked before they count, when it runs again, and the user's undo and rejections.

The agent proposes; this module decides. A claim counts only if it rests on live records, is not
one the user rejected, and does not just repeat a principle. Principles and records are never
written here.
"""
import json
import re
from datetime import datetime, timedelta, timezone

from .store import now, now_precise

MIN_RECORDS = 3        # no summary from fewer live records
REFRESH_AFTER = 3      # records added or withdrawn since the summary was adopted
MAX_CLAIMS = 8
CLAIM_MAX = 160
FAILED_PAUSE = timedelta(minutes=10)   # after a failed run, wait before trying again on its own


def norm(text):
    return re.sub(r'[\W_]+', '', text or '').lower()


def same_meaning(a, b):
    """Rough: equal once spacing and punctuation go, or one holds the other (long enough to mean it)."""
    a, b = norm(a), norm(b)
    return a == b or (min(len(a), len(b)) >= 8 and (a in b or b in a))


def current(store):
    row = store.db.execute("SELECT * FROM taste_profiles WHERE status='current' ORDER BY id DESC LIMIT 1").fetchone()
    return {**dict(row), 'claims': json.loads(row['claims'])} if row else None


def previous(store, before_id):
    row = store.db.execute("SELECT * FROM taste_profiles WHERE status='superseded' AND id<? ORDER BY id DESC LIMIT 1",
                           (before_id,)).fetchone()
    return {**dict(row), 'claims': json.loads(row['claims'])} if row else None


def rejections(store):
    return [dict(r) for r in store.db.execute(
        'SELECT id, text, created_at FROM taste_rejections WHERE deleted_at IS NULL ORDER BY id')]


def for_agent(store):
    """Everything the agent may read: principles, live records, the current claims, rejections."""
    profile = current(store)
    return {
        'principles': [p['text'] for p in store.principles()],
        'records': [{'id': s['id'], 'kind': s['kind'], 'exhibition_id': s['exhibition_id'], 'title': s['title'],
                     'venue': s['venue'], 'note': s['note'], 'date': s['created_at'][:10]}
                    for s in store.taste_signals()],
        'current_claims': [{'text': c['text'], 'basis': c['basis']} for c in (profile or {}).get('claims', [])],
        'rejected_claims': [r['text'] for r in rejections(store)],
        'kinds': {'interest': 'starred: wants to see it, not a judgement', 'liked': 'saw it and liked it',
                  'disliked': 'saw it and did not like it', 'want': 'wants to go',
                  'note': "the user's own words about what they like, no particular exhibition"},
    }


def accept(store, claims, run_id=None):
    """Check proposed claims and, if any survive, make them the current summary.
    Returns {saved, dropped: [{text, reason}], profile_id}."""
    live = {s['id'] for s in store.taste_signals()}
    rejected = [r['text'] for r in rejections(store)]
    principles = [p['text'] for p in store.principles()]
    kept, dropped = [], []
    for claim in claims if isinstance(claims, list) else []:
        text = re.sub(r'\s+', ' ', str((claim or {}).get('text') or '')).strip()
        basis = []
        for ref in (claim or {}).get('basis') or []:
            try:
                ref = int(str(ref).lstrip('s#'))
            except ValueError:
                continue
            if ref in live and ref not in basis:
                basis.append(ref)
        reason = None
        if not text:
            reason = 'empty'
        elif len(text) > CLAIM_MAX:
            reason = 'too_long'
        elif not basis:
            reason = 'no_basis'
        elif any(same_meaning(text, r) for r in rejected):
            reason = 'rejected_by_user'
        elif any(same_meaning(text, p) for p in principles):
            reason = 'repeats_a_principle'
        elif any(same_meaning(text, k['text']) for k in kept):
            reason = 'duplicate'
        elif len(kept) >= MAX_CLAIMS:
            reason = 'too_many'
        if reason:
            dropped.append({'text': text[:80], 'reason': reason})
        else:
            kept.append({'id': 't%d' % (len(kept) + 1), 'text': text, 'basis': basis})
    if not kept:
        return {'saved': 0, 'dropped': dropped, 'profile_id': None}
    with store.write():
        stamp = now_precise()
        store.db.execute("UPDATE taste_profiles SET status='superseded' WHERE status='current'")
        profile_id = store.db.execute(
            "INSERT INTO taste_profiles (claims, run_id, status, created_at, adopted_at) VALUES (?,?,'current',?,?)",
            (json.dumps(kept, ensure_ascii=False), run_id, stamp, stamp)).lastrowid
    return {'saved': len(kept), 'dropped': dropped, 'profile_id': profile_id}


def changes_since(store):
    """Records added or withdrawn since the current summary was adopted (all live ones without one)."""
    profile = current(store)
    if profile is None:
        return len(store.taste_signals())
    return store.db.execute('SELECT count(*) FROM taste_signals WHERE created_at>? OR deleted_at>?',
                            (profile['adopted_at'], profile['adopted_at'])).fetchone()[0]


def active_run(store):
    row = store.db.execute("SELECT id FROM runs WHERE kind='taste' AND status IN ('queued','running') "
                           "ORDER BY id DESC LIMIT 1").fetchone()
    return row['id'] if row else None


def due(store, at=None):
    """Whether the summary should be written again now, on its own."""
    if active_run(store) or len(store.taste_signals()) < MIN_RECORDS or changes_since(store) < REFRESH_AFTER:
        return False
    last = store.db.execute("SELECT status, started_at FROM runs WHERE kind='taste' ORDER BY id DESC LIMIT 1").fetchone()
    if last and last['status'] == 'failed':
        at = at or datetime.now(timezone.utc)
        if at - datetime.fromisoformat(last['started_at']) < FAILED_PAUSE:
            return False
    return True


def link_run(store, run_id, started_at):
    """The summary a run saved (the MCP server does not know the run) gets the run's id."""
    with store.write():
        store.db.execute("UPDATE taste_profiles SET run_id=? WHERE run_id IS NULL AND created_at>=?", (run_id, started_at))


def revert(store):
    """Back to the summary before the current one. The undone one is kept as 'reverted' and never
    comes back as 'previous'; the restored one counts as adopted now, so it is not rewritten at once."""
    profile = current(store)
    before = previous(store, profile['id']) if profile else None
    if before is None:
        return False
    with store.write():
        store.db.execute("UPDATE taste_profiles SET status='reverted' WHERE id=?", (profile['id'],))
        store.db.execute("UPDATE taste_profiles SET status='current', adopted_at=? WHERE id=?", (now_precise(), before['id']))
    return True


def _set_claims(store, profile, claims):
    for n, claim in enumerate(claims, start=1):
        claim['id'] = 't%d' % n
    store.db.execute('UPDATE taste_profiles SET claims=? WHERE id=?', (json.dumps(claims, ensure_ascii=False), profile['id']))


def reject(store, claim_id):
    """The user rejects a claim: it leaves the summary and is never proposed again. Returns the
    rejection id, or None when the current summary has no such claim."""
    profile = current(store)
    claim = next((c for c in (profile or {}).get('claims', []) if c['id'] == claim_id), None)
    if claim is None:
        return None
    with store.write():
        _set_claims(store, profile, [c for c in profile['claims'] if c['id'] != claim_id])
        return store.db.execute('INSERT INTO taste_rejections (text, claim, created_at) VALUES (?,?,?)',
                                (claim['text'], json.dumps(claim, ensure_ascii=False), now())).lastrowid


def unreject(store, rejection_id):
    """Undo a rejection: the claim goes back at the end of the current summary (if there is one)."""
    row = store.db.execute('SELECT * FROM taste_rejections WHERE id=? AND deleted_at IS NULL', (rejection_id,)).fetchone()
    if row is None:
        return False
    with store.write():
        store.db.execute('UPDATE taste_rejections SET deleted_at=? WHERE id=?', (now(), rejection_id))
        profile = current(store)
        if profile:
            _set_claims(store, profile, profile['claims'] + [json.loads(row['claim'])])
    return True


def to_principle(store, claim_id):
    """The user takes a claim as their own: it becomes a principle and leaves the summary."""
    profile = current(store)
    claim = next((c for c in (profile or {}).get('claims', []) if c['id'] == claim_id), None)
    if claim is None:
        return None
    principle_id = store.add_principle(claim['text'])
    with store.write():
        _set_claims(store, profile, [c for c in profile['claims'] if c['id'] != claim_id])
    return principle_id


def view(store):
    """The summary block of the taste page: claims with their records, what changed since the one
    before, and whether a run is writing a new one."""
    profile = current(store)
    signals = {s['id']: s for s in store.taste_signals(include_deleted=True)}
    out = {'claims': [], 'created_at': None, 'run_id': None, 'dropped': [], 'can_revert': False,
           'running': active_run(store) is not None, 'pending_changes': changes_since(store),
           'min_records': MIN_RECORDS, 'refresh_after': REFRESH_AFTER, 'records': len(store.taste_signals()),
           'rejected': rejections(store)}
    if profile is None:
        return out
    before = previous(store, profile['id'])
    old = before['claims'] if before else []
    out.update(created_at=profile['created_at'], run_id=profile['run_id'], can_revert=before is not None)
    for claim in profile['claims']:
        out['claims'].append({**claim, 'new': bool(before) and not any(same_meaning(claim['text'], o['text']) for o in old),
                              'evidence': [{'id': i, 'kind': signals[i]['kind'], 'title': signals[i]['title'],
                                            'note': signals[i]['note'], 'exhibition_id': signals[i]['exhibition_id']}
                                           for i in claim['basis'] if i in signals]})
    out['dropped'] = [o['text'] for o in old if not any(same_meaning(o['text'], c['text']) for c in profile['claims'])]
    return out
