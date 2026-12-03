"""HTTP API for the frontend. Loopback and single user, or the public demo (EQA_PUBLIC=1, public.py)."""
import asyncio
import json
import os
import re
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, HttpUrl

from . import config, curator, fast, guard, index, public, scheduler, taste, views
from .hermes.runs import RunManager, hermes_missing
from .judge import Judge
from .store import Store

runs = RunManager()
runs.on_learned = lambda store: index.refresh(store)


@asynccontextmanager
async def lifespan(app):
    config.DATA.mkdir(parents=True, exist_ok=True)
    s = Store(config.db_path())   # migrate once at start
    s.interrupt_unfinished_runs()
    s.close()
    if config.PUBLIC and public.visitors_dir().exists():   # answers cut off by a restart
        for path in public.visitors_dir().glob('*/app.db'):
            v = Store(path)
            v.interrupt_unfinished_runs()
            v.close()
    task = asyncio.create_task(scheduler.loop(runs)) if config.SCHEDULE else None
    yield
    if task:
        task.cancel()


app = FastAPI(title='EQA', lifespan=lifespan)
if config.PUBLIC:
    app.add_middleware(public.VisitorMiddleware)


def store():
    s = Store(config.db_path())
    try:
        yield s
    finally:
        s.close()


class NewSource(BaseModel):
    url: HttpUrl
    name: str
    kind: str = 'venue_site'
    schedule_days: int = 7


@app.get('/api/health')
def health():
    return {'ok': True}


@app.get('/api/settings')
def settings():
    """Whether this is the public demo, and its limits, for the screen."""
    return public.settings()


@app.get('/api/sources')
def list_sources(s: Store = Depends(store)):
    return views.sources(s)


@app.get('/api/runs')
def list_active_runs(s: Store = Depends(store)):
    """Agent runs waiting or running, oldest first."""
    return views.active_runs(s)


@app.post('/api/sources', status_code=201)
def add_source(body: NewSource, s: Store = Depends(store)):
    if body.kind not in ('portal', 'venue_site') or not 1 <= body.schedule_days <= 30:
        raise HTTPException(422, 'kind must be portal|venue_site, schedule_days 1-30')
    venue_id = None
    if body.kind == 'venue_site':
        with s.write():
            venue_id = s.venue_for(body.name, website=str(body.url))['id']
    source_id = s.add_source(str(body.url), body.name.strip(), body.kind, venue_id=venue_id,
                             schedule_days=body.schedule_days)
    if not s.source(source_id)['skill_name']:   # a new source starts learning at once
        runs.learn(source_id)
    return s.source(source_id)


class SourceChange(BaseModel):
    schedule_days: int


@app.patch('/api/sources/{source_id}')
def change_source(source_id: int, body: SourceChange, s: Store = Depends(store)):
    """How often the scheduler looks at a source again (2026-11-01: the user picks it per source)."""
    if s.source(source_id) is None:
        raise HTTPException(404, 'no_source')
    if not 1 <= body.schedule_days <= 30:
        raise HTTPException(422, 'schedule_days 1-30')
    s.update_source(source_id, schedule_days=body.schedule_days)
    return s.source(source_id)


@app.post('/api/sources/{source_id}/learn', status_code=202)
def learn(source_id: int, limit: int = 8):
    return _start(lambda: runs.learn(source_id, limit=limit))


@app.post('/api/sources/{source_id}/repair', status_code=202)
def repair(source_id: int):
    return _start(lambda: runs.repair(source_id))


@app.post('/api/sources/{source_id}/retry', status_code=202)
def retry(source_id: int, s: Store = Depends(store)):
    """The one button the user sees when automatic work failed: learn again if never learned, else repair."""
    source = s.source(source_id)
    if source is None:
        raise HTTPException(404, 'no_source')
    return _start(lambda: runs.learn(source_id) if not source['skill_name'] else runs.repair(source_id))


def _start(begin):
    try:
        return {'run_id': begin()}
    except ValueError as exc:
        raise HTTPException(404, str(exc))


@app.post('/api/sources/{source_id}/check')
def check(source_id: int, s: Store = Depends(store)):
    """The fast path: the source's script, no agent. Runs in FastAPI's thread pool.
    `added` is how much the source's exhibition count changed, for the table's "22 (+2)"."""
    before = views.exhibition_count(s, source_id)
    try:
        result = fast.check(s, source_id, judge=Judge())
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    result['added'] = views.exhibition_count(s, source_id) - before
    if result.get('needs_repair'):   # a failed check is repaired without being asked, as on schedule
        result['repair_run'] = runs.repair(source_id)
    result['index'] = index.refresh(s)
    return result


@app.get('/api/runs/{run_id}')
def get_run(run_id: int, s: Store = Depends(store)):
    run = s.run(run_id)
    if not run:
        raise HTTPException(404, 'no_run')
    return {**run, 'events': s.events(run_id)}


@app.post('/api/runs/{run_id}/stop')
def stop_run(run_id: int):
    if not runs.stop(run_id):
        raise HTTPException(409, 'run is not active')
    return {'stopping': True}


@app.get('/api/runs/{run_id}/events')
async def run_events(run_id: int):
    """Server-sent events: every stored event, then new ones until the run ends."""
    async def stream():
        s = Store(config.db_path())
        last = -1
        try:
            while True:
                for event in s.events(run_id, last):
                    last = event['seq']
                    yield 'data: %s\n\n' % json.dumps(event, ensure_ascii=False)
                run = s.run(run_id)
                if run is None or run['status'] not in ('queued', 'running'):
                    yield 'event: end\ndata: %s\n\n' % json.dumps({'status': run and run['status']})
                    return
                await asyncio.sleep(0.5)
        finally:
            s.close()
    return StreamingResponse(stream(), media_type='text/event-stream')


@app.get('/api/exhibitions')
def exhibitions(view: str = 'now', s: Store = Depends(store)):
    if view not in views.VIEWS:
        raise HTTPException(422, 'view must be now, upcoming, permanent or review')
    return {'view': view, 'counts': views.counts(s), 'items': views.exhibitions(s, view)}


@app.get('/api/map')
def exhibition_map(view: str = 'now', s: Store = Depends(store)):
    """The same lists as /api/exhibitions, gathered by venue with each venue's point."""
    if view not in views.VIEWS:
        raise HTTPException(422, 'view must be now, upcoming, permanent or review')
    return {**views.map_places(s, view), 'counts': views.counts(s)}


@app.get('/api/bookmarks')
def bookmarks(s: Store = Depends(store)):
    return views.bookmarks(s)


@app.put('/api/exhibitions/{exhibition_id}/bookmark')
def bookmark(exhibition_id: int, s: Store = Depends(store)):
    return _set_bookmark(s, exhibition_id, True)


@app.delete('/api/exhibitions/{exhibition_id}/bookmark')
def unbookmark(exhibition_id: int, s: Store = Depends(store)):
    return _set_bookmark(s, exhibition_id, False)


def _set_bookmark(s, exhibition_id, on):
    if s.exhibition(exhibition_id) is None:
        raise HTTPException(404, 'no_exhibition')
    s.set_bookmark(exhibition_id, on)
    _taste_maybe(s)
    return views.detail(s, exhibition_id)


def _taste_maybe(s):
    """After a taste record changes: write the summary again if enough has changed (taste.due).
    Never fails the user's action."""
    try:
        if config.TASTE_AUTO and taste.due(s) and not hermes_missing():
            runs.taste()
    except Exception:   # the record is saved; the summary waits for the next change or the button
        pass


class Reaction(BaseModel):
    kind: str
    note: str = ''


@app.put('/api/exhibitions/{exhibition_id}/reaction')
def react(exhibition_id: int, body: Reaction, s: Store = Depends(store)):
    """좋았음 | 별로 | 가고 싶음 with a line of why: a taste record (docs/taste-design.md)."""
    if body.kind not in ('liked', 'disliked', 'want'):
        raise HTTPException(422, 'kind must be liked|disliked|want')
    if s.exhibition(exhibition_id) is None:
        raise HTTPException(404, 'no_exhibition')
    s.set_reaction(exhibition_id, body.kind, body.note)
    _taste_maybe(s)
    return views.detail(s, exhibition_id)


@app.delete('/api/exhibitions/{exhibition_id}/reaction')
def unreact(exhibition_id: int, s: Store = Depends(store)):
    if s.exhibition(exhibition_id) is None:
        raise HTTPException(404, 'no_exhibition')
    s.set_reaction(exhibition_id, None)
    _taste_maybe(s)
    return views.detail(s, exhibition_id)


@app.get('/api/taste/signals')
def taste_signals(s: Store = Depends(store)):
    """Live taste records, newest first (stars as interest, reactions with their notes)."""
    return s.taste_signals()


class TasteText(BaseModel):
    text: str


class Order(BaseModel):
    ids: list[int]


@app.get('/api/taste')
def taste_page(s: Store = Depends(store)):
    return views.taste(s)


@app.get('/api/taste/export.md')
def taste_export(s: Store = Depends(store)):
    return Response(views.taste_markdown(s), media_type='text/markdown; charset=utf-8',
                    headers={'Content-Disposition': "attachment; filename*=UTF-8''eqa-taste.md"})


def _text_or_422(call):
    try:
        return call()
    except ValueError:
        raise HTTPException(422, 'text must not be empty')


@app.post('/api/taste/notes', status_code=201)
def add_note(body: TasteText, s: Store = Depends(store)):
    """"이런 전시가 좋다" without a particular exhibition."""
    _text_or_422(lambda: s.add_note(body.text))
    _taste_maybe(s)
    return views.taste(s)


@app.delete('/api/taste/notes/{signal_id}')
def delete_note(signal_id: int, s: Store = Depends(store)):
    if not s.set_note_deleted(signal_id, True):
        raise HTTPException(404, 'no_note')
    _taste_maybe(s)
    return views.taste(s)


@app.post('/api/taste/notes/{signal_id}/restore')
def restore_note(signal_id: int, s: Store = Depends(store)):
    if not s.set_note_deleted(signal_id, False):
        raise HTTPException(404, 'no_note')
    _taste_maybe(s)
    return views.taste(s)


@app.post('/api/taste/principles', status_code=201)
def add_principle(body: TasteText, s: Store = Depends(store)):
    _text_or_422(lambda: s.add_principle(body.text))
    return views.taste(s)


@app.put('/api/taste/principles/order')
def order_principles(body: Order, s: Store = Depends(store)):
    try:
        s.order_principles(body.ids)
    except ValueError:
        raise HTTPException(409, 'the list changed; reload')
    return views.taste(s)


@app.put('/api/taste/principles/{principle_id}')
def update_principle(principle_id: int, body: TasteText, s: Store = Depends(store)):
    if not _text_or_422(lambda: s.update_principle(principle_id, body.text)):
        raise HTTPException(404, 'no_principle')
    return views.taste(s)


@app.delete('/api/taste/principles/{principle_id}')
def delete_principle(principle_id: int, s: Store = Depends(store)):
    if not s.set_principle_deleted(principle_id, True):
        raise HTTPException(404, 'no_principle')
    return views.taste(s)


@app.post('/api/taste/principles/{principle_id}/restore')
def restore_principle(principle_id: int, s: Store = Depends(store)):
    if not s.set_principle_deleted(principle_id, False):
        raise HTTPException(404, 'no_principle')
    return views.taste(s)


@app.post('/api/taste/summary/refresh', status_code=202)
def refresh_summary(s: Store = Depends(store)):
    """다시 정리: write the summary now, without waiting for enough new records."""
    if not s.taste_signals():
        raise HTTPException(409, 'no records yet')
    missing = hermes_missing()
    if missing:
        raise HTTPException(503, missing)
    return {'run_id': runs.taste()}


@app.post('/api/taste/summary/revert')
def revert_summary(s: Store = Depends(store)):
    """Back to the summary before the current one."""
    if not taste.revert(s):
        raise HTTPException(409, 'no earlier summary')
    return views.taste(s)


@app.post('/api/taste/claims/{claim_id}/reject')
def reject_claim(claim_id: str, s: Store = Depends(store)):
    """The claim leaves the summary and is never proposed again. Returns the page and the
    rejection id (for undo)."""
    rejection = taste.reject(s, claim_id)
    if rejection is None:
        raise HTTPException(404, 'no_claim')
    return {**views.taste(s), 'rejection_id': rejection}


@app.delete('/api/taste/rejections/{rejection_id}')
def unreject_claim(rejection_id: int, s: Store = Depends(store)):
    if not taste.unreject(s, rejection_id):
        raise HTTPException(404, 'no_rejection')
    return views.taste(s)


@app.post('/api/taste/claims/{claim_id}/principle')
def claim_to_principle(claim_id: str, s: Store = Depends(store)):
    """The user takes a claim as their own principle."""
    if taste.to_principle(s, claim_id) is None:
        raise HTTPException(404, 'no_claim')
    return views.taste(s)


@app.post('/api/exhibitions/{exhibition_id}/opened')
def opened(exhibition_id: int, s: Store = Depends(store)):
    """The sheet was opened: no longer marked as newly found."""
    if s.exhibition(exhibition_id) is None:
        raise HTTPException(404, 'no_exhibition')
    s.mark_opened(exhibition_id)
    return {'opened': exhibition_id}


@app.get('/api/exhibitions/{exhibition_id}')
def exhibition(exhibition_id: int, s: Store = Depends(store)):
    found = views.detail(s, exhibition_id)
    if found is None:
        raise HTTPException(404, 'no_exhibition')
    return found


@app.post('/api/exhibitions/{exhibition_id}/reviewed')
def reviewed(exhibition_id: int, s: Store = Depends(store)):
    """Returns the same detail as GET: the sheet replaces its data with this (2026-11-01: the raw
    row had no pages, and the sheet went blank)."""
    if s.exhibition(exhibition_id) is None:
        raise HTTPException(404, 'no_exhibition')
    s.mark_reviewed(exhibition_id)
    return views.detail(s, exhibition_id)


@app.delete('/api/exhibitions/{exhibition_id}')
def delete(exhibition_id: int, s: Store = Depends(store)):
    try:
        s.delete_exhibition(exhibition_id)
        index.refresh(s)
    except ValueError:
        raise HTTPException(404, 'no_exhibition')
    return {'deleted': exhibition_id}


@app.post('/api/exhibitions/{exhibition_id}/restore')
def restore(exhibition_id: int, s: Store = Depends(store)):
    """Undo a delete from the last few seconds."""
    try:
        s.restore_exhibition(exhibition_id)
    except ValueError:
        raise HTTPException(409, 'not_deleted')
    index.refresh(s)
    return views.detail(s, exhibition_id)


class Region(BaseModel):
    region: str | None


@app.post('/api/venues/{venue_id}/region')
def set_region(venue_id: int, body: Region, s: Store = Depends(store)):
    """The user places a venue in or outside Seoul; this outranks any lookup. Outside hides its
    exhibitions; null (undo) makes it unknown again."""
    if body.region not in ('seoul', 'outside', None):
        raise HTTPException(422, 'region must be seoul|outside|null')
    if s.venue(venue_id) is None:
        raise HTTPException(404, 'no_venue')
    with s.write():
        if body.region is None:
            s.db.execute('UPDATE venues SET region=NULL, region_by=NULL WHERE id=?', (venue_id,))
        else:
            s.set_venue_region(venue_id, body.region, 'user')
    index.refresh(s)
    return views.place(s, venue_id)


class Question(BaseModel):
    question: str


@app.post('/api/index')
def refresh_index(s: Store = Depends(store)):
    return index.refresh(s)


@app.get('/api/search')
def search(q: str, when: str = 'any', within_days: int | None = None, venue: str | None = None,
           s: Store = Depends(store)):
    """The same search the curator uses, for the frontend and for checking it directly."""
    return index.search(s, q, when=when, within_days=within_days, venue=venue)


@app.get('/api/curator/threads')
def list_threads(s: Store = Depends(store)):
    return curator.threads(s)


@app.post('/api/curator/threads', status_code=202)
def new_thread(body: Question, request: Request, s: Store = Depends(store)):
    if not body.question.strip():
        raise HTTPException(422, 'empty question')
    verdict, question = guard.check_question(body.question.strip())   # input rail
    if verdict == 'block':
        thread_id = curator.new_thread(s, guard.mask(body.question))
        return {'thread_id': thread_id, 'run_id': _refuse(s, thread_id, body.question.strip(), question)}
    _need_hermes()
    _limit(request, question)
    thread_id = curator.new_thread(s, question)
    return {'thread_id': thread_id, 'run_id': runs.curate(thread_id, question)}


@app.post('/api/curator/threads/{thread_id}', status_code=202)
def follow_up(thread_id: int, body: Question, request: Request, s: Store = Depends(store)):
    if curator.thread(s, thread_id) is None:
        raise HTTPException(404, 'no_thread')
    if not body.question.strip():
        raise HTTPException(422, 'empty question')
    verdict, question = guard.check_question(body.question.strip())
    if verdict == 'block':
        return {'thread_id': thread_id, 'run_id': _refuse(s, thread_id, body.question.strip(), question)}
    _need_hermes()
    _limit(request, question)
    return {'thread_id': thread_id, 'run_id': runs.curate(thread_id, question)}


def _limit(request, question):
    """Public demo: questions per address and per day, and how many answers run at once. A question
    the input rail stopped never gets here, so it costs nothing and counts for nothing."""
    if config.PUBLIC:
        public.take_question(request, question, runs.curating_count())


def _refuse(s, thread_id, question, reply):
    """The input rail stopped a question: no agent runs; the thread gets the fixed reply at once."""
    curator.add_message(s, thread_id, 'user', guard.mask(question))
    curator.add_message(s, thread_id, 'assistant', reply)
    return None


def _need_hermes():
    """Refuse before anything is saved, so a question never sits unanswered (2026-11-11: with
    Hermes gone the server answered 500 and left the question waiting forever)."""
    missing = hermes_missing()
    if missing:
        raise HTTPException(503, missing)


@app.delete('/api/curator/threads/{thread_id}')
def delete_thread(thread_id: int, s: Store = Depends(store)):
    """Out of the list at once; restorable for the undo window (and kept, not purged)."""
    if not curator.set_deleted(s, thread_id, True):
        raise HTTPException(404, 'no_thread')
    return {'deleted': thread_id}


@app.post('/api/curator/threads/{thread_id}/restore')
def restore_thread(thread_id: int, s: Store = Depends(store)):
    if not curator.set_deleted(s, thread_id, False):
        raise HTTPException(404, 'no_thread')
    return {'restored': thread_id}


@app.get('/api/curator/threads/{thread_id}')
def get_thread(thread_id: int, s: Store = Depends(store)):
    found = curator.thread(s, thread_id)
    if found is None:
        raise HTTPException(404, 'no_thread')
    return found


@app.put('/api/curator/messages/{message_id}/taste')
def keep_taste(message_id: int, s: Store = Depends(store)):
    """취향으로 남기기: the taste an answer offered becomes a note record (origin chat)."""
    thread_id = curator.keep_taste(s, message_id)
    if thread_id is None:
        raise HTTPException(404, 'no_suggestion')
    _taste_maybe(s)
    return curator.thread(s, thread_id)


@app.delete('/api/curator/messages/{message_id}/taste')
def unkeep_taste(message_id: int, s: Store = Depends(store)):
    thread_id = curator.unkeep_taste(s, message_id)
    if thread_id is None:
        raise HTTPException(404, 'not_kept')
    _taste_maybe(s)
    return curator.thread(s, thread_id)


@app.get('/posters/{name}.webp')
def poster(name: str):
    if not re.fullmatch(r'[0-9a-f]{32}', name):
        raise HTTPException(404)
    path = config.posters_dir() / (name + '.webp')
    if not path.exists():
        raise HTTPException(404)
    return FileResponse(path, media_type='image/webp')


FRONTEND = config.ROOT / 'frontend' / 'dist'
if FRONTEND.exists():
    app.mount('/assets', StaticFiles(directory=FRONTEND / 'assets'), name='assets')

    @app.get('/{path:path}', include_in_schema=False)
    def spa(path: str):
        """The built frontend; every screen route returns index.html.

        Never served from the browser's cache (2026-11-11: without this header the browser kept the
        old page for hours by its own guess, so a new build stayed invisible after the shortcut
        restarted the app). The bundles it names carry a hash in their names and change with it."""
        if path.startswith('api/'):
            raise HTTPException(404)
        return FileResponse(FRONTEND / 'index.html', headers={'Cache-Control': 'no-cache'})


def main():
    import uvicorn
    # The public demo listens on all interfaces inside its container (EQA_HOST=0.0.0.0) behind a proxy.
    uvicorn.run(app, host=os.environ.get('EQA_HOST', '127.0.0.1'), port=int(os.environ.get('EQA_PORT', '8765')),
                proxy_headers=os.environ.get('EQA_TRUST_PROXY') == '1')


if __name__ == '__main__':
    main()
