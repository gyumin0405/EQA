"""The fast path: re-check a learned source with its script. No agent, no chat model."""
import threading
import time

from . import domain, places, runner
from .ingest import attach_poster, canonical, ingest
from .store import now

NEEDS_DETAIL = ('start_date', 'end_date', 'description')
_checking = set()
_guard = threading.Lock()


def check(store, source_id, *, judge=None, today=None):
    """Run the source's script and save what is new. One check per source at a time."""
    with _guard:
        if source_id in _checking:
            return {'ok': False, 'busy': True, 'error': 'this source is already being checked'}
        _checking.add(source_id)
    try:
        return _check(store, source_id, judge=judge, today=today)
    finally:
        with _guard:
            _checking.discard(source_id)


def _check(store, source_id, *, judge=None, today=None):
    """Never concludes 'nothing new' on a failure."""
    source = store.source(source_id)
    if not source or not source['skill_name']:
        raise ValueError('source_not_learned')
    started = time.monotonic()
    try:
        items, list_seconds, mode = runner.listing(source['skill_name'])
        if not items:
            raise runner.ScriptError('script returned no exhibitions')
    except runner.ScriptError as exc:
        # The attempt counts as this period's check; the repair run takes it from here.
        store.update_source(source_id, status='broken', last_error=str(exc)[:500], last_fast_at=now())
        return {'ok': False, 'needs_repair': True, 'error': str(exc)[:500]}
    known = store.known_pages(source_id) | store.skipped_pages(source_id)
    new = [i for i in items if canonical(i['page_url']) not in known]
    results, failures = [], []
    for item in new:
        try:
            if mode == 'list' and not all(item.get(k) for k in NEEDS_DETAIL):
                item = {**item, **runner.detail(source['skill_name'], item['page_url'])}
            result = ingest(store, source, item, judge=judge, check_kind=judge is not None, today=today,
                            locate=places.locate if judge is not None else None,
                            point=places.point_of_address if judge is not None else None)
            if result['status'] == 'skipped' and result['reason'] in ('not_an_exhibition', 'outside_seoul'):
                store.skip_page(source_id, canonical(item['page_url']), result['reason'])
            if result['status'] == 'new' and item.get('poster_url'):
                try:
                    attach_poster(store, result['id'], item['poster_url'], page_url=item['page_url'])
                    result['poster'] = True
                except Exception as exc:
                    result['poster_error'] = type(exc).__name__
            results.append({'title': item.get('title'), **result})
        except Exception as exc:
            failures.append({'title': item.get('title'), 'error': '%s: %s' % (type(exc).__name__, str(exc)[:200])})
    until = ((today or domain.seoul_today()) + domain.timedelta(days=domain.PERMANENT_DAYS)).isoformat()
    with store.write():
        for item in items:
            page = canonical(item['page_url'])
            exhibition_id = store.linked(source_id, page)
            if exhibition_id:
                store.link(source_id, page, exhibition_id)
                store.extend_permanent(exhibition_id, until)   # still listed: another month
    store.update_source(source_id, status='active', last_fast_at=now(), last_error=None)
    return {'ok': True, 'mode': mode, 'listed': len(items), 'new': len(new), 'list_seconds': list_seconds,
            'seconds': round(time.monotonic() - started, 2), 'results': results, 'failures': failures,
            'today': (today or domain.seoul_today()).isoformat()}
