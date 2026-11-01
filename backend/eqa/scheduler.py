"""Re-checks learned sources on their schedule while the app runs; a broken script gets a repair run.

The computer or app being off means no checks (as before); on start every overdue source is
checked once, not once per missed day.
"""
import asyncio
import logging
from datetime import datetime, timedelta, timezone

from . import config, fast, index
from .judge import Judge
from .store import Store

TICK_SECONDS = 60
log = logging.getLogger('eqa.scheduler')


def due(source, at):
    if source['status'] not in ('active', 'broken') or not source['skill_name']:
        return False
    if not source['last_fast_at']:
        return True
    last = datetime.fromisoformat(source['last_fast_at'])
    return at - last >= timedelta(days=source['schedule_days'])


def check_due(runs, *, at=None, judge=None):
    """One pass: every due source once. Returns {source_id: summary} for logging and tests."""
    at = at or datetime.now(timezone.utc)
    store = Store(config.db_path())
    done = {}
    try:
        for source in store.sources():
            if not due(source, at) or store.pending_run(source['id']):
                continue
            result = fast.check(store, source['id'], judge=judge or Judge())
            if result.get('needs_repair'):
                result['repair_run'] = runs.repair(source['id'])
            done[source['id']] = {k: result.get(k) for k in ('ok', 'new', 'seconds', 'error', 'repair_run')}
        if any(d.get('new') for d in done.values()):
            index.refresh(store)
    finally:
        store.close()
    return done


async def loop(runs):
    while True:
        try:
            done = await asyncio.to_thread(check_due, runs)
            if done:
                log.info('scheduled checks: %s', done)
        except Exception:
            log.exception('scheduled check failed')
        await asyncio.sleep(TICK_SECONDS)
