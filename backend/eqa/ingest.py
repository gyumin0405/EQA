"""One way in for an exhibition reading, whether the agent read it or a venue script did."""
from urllib.parse import unquote, urlparse

from . import domain, places, posters
from .judge import MERGE_SAME, SKIP_OTHER


def public_url(value):
    parsed = urlparse(value or '')
    if parsed.scheme not in ('http', 'https') or not parsed.hostname:
        raise ValueError('url_must_be_public_http')
    host = parsed.hostname.lower()
    if host in ('localhost',) or host.startswith(('127.', '10.', '192.168.')) or host.endswith('.local'):
        raise ValueError('url_must_be_public_http')
    return value


def canonical(page_url):
    """One spelling per page: sites and scripts mix percent-encoded and plain Korean paths."""
    return unquote(page_url)


def ingest(store, source, raw, *, judge=None, check_kind=False, today=None, locate=None, point=None):
    """Save one reading. {'status': new|known|merged|skipped, 'id'?, 'reason'?, ...}.

    `check_kind` asks the judge whether the page is an exhibition at all; the agent path skips
    those itself, the script path relies on this. Where a venue is gets decided once and kept on
    the venue, for venue sites too (2026-11-01: 국립현대미술관 과천·청주 came in through the MMCA
    site): from an address in the reading, else `locate` (places.locate, a map search). Jev is
    not asked; a venue still unknown stays on the list for the user to place. An address the
    source gives for the venue itself ('address') is kept, and `point` (places.point_of_address)
    turns it into the venue's place on the map.
    """
    today = today or domain.seoul_today()
    item = domain.clean_item(raw)
    page_url = canonical(public_url(item.pop('page_url')))
    if domain.is_permanent(item):
        domain.keep_permanent_for_a_month(item, today)
    if domain.has_ended(item, today) or not domain.assume_start(item, today):
        return {'status': 'skipped', 'reason': 'already_ended'}
    name = item['venue'] or (source['name'] if source['kind'] == 'venue_site' else '')
    if not name and store.find_venue(domain.venue_from_title(item['title'])):   # '[서울공예박물관] ...'
        name = domain.venue_from_title(item['title'])
    with store.write():
        venue = store.venue_for(name) if name else None
        item['venue_id'] = venue['id'] if venue else None
        item['venue'] = venue['name'] if venue else None
        if venue and venue['region'] == 'outside':
            return {'status': 'skipped', 'reason': 'outside_seoul'}
        existing = store.linked(source['id'], page_url)
        if existing:
            store.merge_into(existing, item)
            store.link(source['id'], page_url, existing)
            return {'status': 'known', 'id': existing}
        if store.is_suppressed(item):
            return {'status': 'skipped', 'reason': 'dismissed_before'}
        # Exhibitions at this venue and at its branches or wings, seen as if they were here.
        neighbours = [{**x, 'venue_id': venue['id']} for v in store.related_venue_ids(venue['id'])
                      for x in store.exhibitions(venue_id=v) if x['status'] != 'deleted'] if venue else []
        for other in neighbours:
            if domain.same_exhibition(item, other):
                store.merge_into(other['id'], item)
                store.link(source['id'], page_url, other['id'])
                return {'status': 'merged', 'id': other['id'], 'reason': 'same_metadata'}
    # Network calls stay outside the write transaction.
    # The venue's own address as the source prints it (not one that merely appears in the intro).
    printed = next((a for _, a in places.addresses(' '.join(str(raw.get(k) or '') for k in ('address', 'venue_address')))), None)
    if venue and venue['region_by'] in (None, 'judge'):
        text = ' '.join(str(raw.get(k) or '') for k in ('address', 'venue_address', 'description'))
        region = places.region_of_text(text)
        found = {'region': region, 'address': printed, 'by': 'address'} if region else (
            locate(venue['name']) if locate else None)
        if found and found.get('lat') is None and printed and point:
            at = point(printed)
            if at:
                found = {**found, 'lat': at[0], 'lng': at[1]}
        if found:
            with store.write():
                store.set_venue_region(venue['id'], found['region'], found['by'], found['address'], found.get('url'))
                if found.get('lat') is not None:
                    store.set_venue_point(venue['id'], found['lat'], found['lng'])
            if found['region'] == 'outside':
                return {'status': 'skipped', 'reason': 'outside_seoul'}
    elif venue and venue.get('lat') is None and printed and point:
        at = point(printed)   # placed before, but never given a point
        if at:
            with store.write():
                store.set_venue_point(venue['id'], *at)
                store.db.execute('UPDATE venues SET address=coalesce(address, ?) WHERE id=?', (printed, venue['id']))
    elif not venue and places.region_of_text(item.get('description')) == 'outside':
        return {'status': 'skipped', 'reason': 'outside_seoul'}
    if judge is not None:
        if check_kind and judge.is_other_than_exhibition(item) >= SKIP_OTHER:
            return {'status': 'skipped', 'reason': 'not_an_exhibition'}
        for other in neighbours:
            if domain.worth_asking_same(item, other) and judge.same_exhibition(item, other) >= MERGE_SAME:
                with store.write():
                    store.merge_into(other['id'], item)
                    store.link(source['id'], page_url, other['id'])
                return {'status': 'merged', 'id': other['id'], 'reason': 'judged_same'}
        # The same printed period elsewhere: places are written too many ways to trust apart.
        near = {other['id'] for other in neighbours}
        for other in store.same_period(item.get('start_date'), item.get('end_date')):
            if (other['id'] not in near and domain.worth_asking_anywhere(item, other)
                    and judge.same_exhibition(item, other) >= MERGE_SAME):
                with store.write():
                    store.merge_into(other['id'], item)
                    store.link(source['id'], page_url, other['id'])
                return {'status': 'merged', 'id': other['id'], 'reason': 'judged_same'}
    blockers = domain.auto_register_blockers(item, venue_known=bool(venue), dismissed_before=False, today=today)
    with store.write():
        # The judge calls above happen outside any transaction; another reader of this source
        # may have saved the page meanwhile (2026-11-01: a scheduled and a manual check raced).
        existing = store.linked(source['id'], page_url)
        if existing:
            store.merge_into(existing, item)
            return {'status': 'known', 'id': existing}
        exhibition_id = store.insert_exhibition(item, status='proposed' if blockers else 'candidate',
                                                review_reasons=blockers, auto_registered=not blockers)
        store.link(source['id'], page_url, exhibition_id)
    return {'status': 'new', 'id': exhibition_id, 'auto_registered': not blockers, 'review_reasons': blockers,
            'start_date_assumed': bool(item.get('start_date_assumed'))}


def attach_poster(store, exhibition_id, url, *, page_url=None, confidence=None, client=None):
    """Download a poster whose location is already trusted and attach it. Returns the record."""
    own = client is None
    client = client or posters.client()
    try:
        data = posters.fetch(client, public_url(url), page_url)
    finally:
        if own:
            client.close()
    record = posters.save(data, url, confidence)
    store.set_poster(exhibition_id, record)
    return record


def judge_and_attach(store, judge, exhibition_id, image_urls, *, page_url=None):
    """Ask the judge which page image is the poster, then attach it. Learn-path helper."""
    item = store.exhibition(exhibition_id)
    if item is None:
        raise ValueError('no_exhibition')
    with posters.client() as client:
        pictures = []
        for url in image_urls[:8]:
            try:
                pictures.append((url, posters.fetch(client, public_url(url), page_url)))
            except Exception:
                continue
        candidates = posters.judgeable(posters.distinct(pictures))[:4]
        judged, adopted = judge.posters(item['title'], candidates)
        if adopted:
            raw = dict(pictures)[adopted]
            confidence = next(j['p_this'] for j in judged if j['url'] == adopted)
            store.set_poster(exhibition_id, posters.save(raw, adopted, confidence))
    return {'judged': judged, 'adopted': adopted,
            'skipped_images': len(image_urls[:8]) - len(candidates)}
