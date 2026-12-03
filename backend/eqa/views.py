"""Read models for the screens: what each list shows, already filtered and ordered."""
from . import domain, taste as taste_summary

VIEWS = ('now', 'upcoming', 'permanent', 'review')


def card(item, today, now=None):
    """One exhibition as the poster grid shows it. `closed_today`: its last day is today and it
    is past closing time."""
    end = item['end_date']
    days_left = (domain.date.fromisoformat(end) - today).days if end else None
    return {'id': item['id'], 'title': item['title'], 'venue': item['venue'],
            'start_date': None if item['start_date_assumed'] else item['start_date'], 'end_date': end,
            'days_left': days_left, 'poster': '/posters/%s.webp' % item['poster_id'] if item['poster_id'] else None,
            'auto_registered': bool(item['auto_registered_at']) and not item['reviewed_at'],
            'review_reasons': item['review_reasons'], 'permanent': item['permanent'],
            'bookmarked': bool(item['bookmarked_at']), 'new': not item['opened_at'],
            'closed_today': domain.closed_for_today(end, today, now)}


def exhibitions(store, view, today=None, now=None):
    """now: on view, ending soonest first, those already closed for good tonight last.
    upcoming: not started, opening soonest first.
    permanent: standing displays, by title (2026-11-01: kept apart from the dated ones).
    review: proposed ones waiting for the user, newest first."""
    today = today or domain.seoul_today()
    outside = store.outside_venue_ids()
    if view == 'review':
        items = [x for x in store.exhibitions(status='proposed') if x['venue_id'] not in outside]
        items.sort(key=lambda x: x['created_at'], reverse=True)
        return [card(x, today, now) for x in items]
    items = [x for x in store.exhibitions(status='candidate')
             if not domain.has_ended(x, today) and x['venue_id'] not in outside]
    if view == 'permanent':
        return [card(x, today, now) for x in sorted((x for x in items if x['permanent']), key=lambda x: x['title'])]
    items = [x for x in items if not x['permanent']]
    started = lambda x: x['start_date_assumed'] or not x['start_date'] or x['start_date'] <= today.isoformat()
    if view == 'now':
        items = sorted((x for x in items if started(x)),
                       key=lambda x: (domain.closed_for_today(x['end_date'], today, now), x['end_date'] or '9999', x['title']))
    else:
        items = sorted((x for x in items if not started(x)), key=lambda x: (x['start_date'], x['title']))
    return [card(x, today, now) for x in items]


def bookmarks(store, today=None):
    """Starred exhibitions, ended ones too (the user chose them; the card says they ended)."""
    today = today or domain.seoul_today()
    return [card(x, today) for x in store.bookmarked()]


def map_places(store, view, today=None):
    """One view's exhibitions gathered by venue for the map: venues that have a point, the ones
    with most exhibitions first, and how many exhibitions have no point to be drawn at."""
    today = today or domain.seoul_today()
    venue_of = {x['id']: x['venue_id'] for x in store.exhibitions()}
    venues, places, unplaced = {}, {}, 0
    for item in exhibitions(store, view, today):
        venue_id = venue_of.get(item['id'])
        if venue_id not in venues:
            venues[venue_id] = store.venue(venue_id) if venue_id else None
        venue = venues[venue_id]
        if not venue or venue['lat'] is None:
            unplaced += 1
            continue
        places.setdefault(venue_id, {'venue_id': venue_id, 'name': venue['name'], 'address': venue['address'],
                                     'lat': venue['lat'], 'lng': venue['lng'], 'exhibitions': []})['exhibitions'].append(item)
    ordered = sorted(places.values(), key=lambda p: (-len(p['exhibitions']), p['name']))
    return {'view': view, 'places': ordered, 'unplaced': unplaced}


def counts(store, today=None):
    today = today or domain.seoul_today()
    return {view: len(exhibitions(store, view, today)) for view in VIEWS}


def detail(store, exhibition_id, today=None):
    item = store.exhibition(exhibition_id)
    if item is None:
        return None
    today = today or domain.seoul_today()
    pages = [{'url': r['page_url'], 'source': r['name'], 'last_seen_at': r['last_seen_at']} for r in store.db.execute(
        'SELECT l.page_url, l.last_seen_at, s.name FROM exhibition_links l JOIN sources s ON s.id=l.source_id '
        'WHERE l.exhibition_id=? ORDER BY l.first_seen_at', (exhibition_id,))]
    return {**card(item, today), 'status': item['status'], 'artists': item['artists'],
            'title_aliases': item['title_aliases'], 'description': item['description'],
            'start_date_assumed': item['start_date_assumed'], 'period_from_image': item['period_from_image'],
            'reviewed_at': item['reviewed_at'], 'pages': pages, 'place': place(store, item['venue_id']),
            'reaction': reaction(store, exhibition_id)}


TASTE_KIND = {'interest': '관심(★)', 'liked': '좋았음', 'disliked': '별로', 'want': '가고 싶음', 'note': '메모'}


def taste(store):
    """The taste page: the user's principles in their order, then the live records, newest first."""
    return {'principles': store.principles(), 'summary': taste_summary.view(store),
            'signals': [{k: s[k] for k in ('id', 'exhibition_id', 'title', 'venue', 'kind', 'note', 'origin', 'created_at')}
                        for s in store.taste_signals()]}


def taste_markdown(store, today=None):
    """One page to keep or carry elsewhere: principles, then records."""
    today = today or domain.seoul_today()
    page = taste(store)
    lines = ['# 내 전시 취향', '', '내보낸 날: %s' % today.isoformat(), '', '## 원칙 (직접 쓴 것)', '']
    lines += ['%d. %s' % (n, p['text']) for n, p in enumerate(page['principles'], start=1)] or ['(아직 없음)']
    lines += ['', '## 기록', '']
    for s in page['signals']:
        what = s['title'] + (' — %s' % s['venue'] if s['venue'] else '') if s['title'] else ''
        why = s['note'] if s['kind'] != 'note' else ''
        body = s['note'] if s['kind'] == 'note' else what
        lines.append('- %s · **%s** %s%s' % (s['created_at'][:10], TASTE_KIND[s['kind']], body,
                                             ': %s' % why if why else ''))
    if not page['signals']:
        lines.append('(아직 없음)')
    return '\n'.join(lines) + '\n'


def reaction(store, exhibition_id):
    """The user's 좋았음 | 별로 | 가고 싶음 and its line, or None."""
    live = store.reaction(exhibition_id)
    return {'kind': live['kind'], 'note': live['note'], 'at': live['created_at']} if live else None


def place(store, venue_id):
    """Where the venue is, and how that was decided (address | kakao | osm | user | judge | None)."""
    venue = store.venue(venue_id) if venue_id else None
    if venue is None:
        return None
    return {'venue_id': venue['id'], 'region': venue['region'], 'region_by': venue['region_by'],
            'address': venue['address'], 'address_url': venue['address_url'],
            'lat': venue['lat'], 'lng': venue['lng']}


def sources(store):
    rows = store.db.execute(
        "SELECT s.*, (SELECT count(DISTINCT l.exhibition_id) FROM exhibition_links l JOIN exhibitions e "
        "ON e.id=l.exhibition_id WHERE l.source_id=s.id AND e.status<>'deleted') AS exhibitions, "
        "(SELECT r.id FROM runs r WHERE r.source_id=s.id AND r.status IN ('queued','running') "
        "ORDER BY r.id DESC LIMIT 1) AS active_run FROM sources s ORDER BY s.id")
    return [dict(r) for r in rows]


def exhibition_count(store, source_id):
    """What the sources table's 전시 column shows for one source."""
    return store.db.execute(
        "SELECT count(DISTINCT l.exhibition_id) FROM exhibition_links l JOIN exhibitions e ON e.id=l.exhibition_id "
        "WHERE l.source_id=? AND e.status<>'deleted'", (source_id,)).fetchone()[0]


def active_runs(store):
    rows = store.db.execute(
        "SELECT r.*, s.name AS source_name FROM runs r LEFT JOIN sources s ON s.id=r.source_id "
        "WHERE r.status IN ('queued','running') AND r.kind IN ('learn','repair') ORDER BY r.id")
    return [dict(r) for r in rows]
