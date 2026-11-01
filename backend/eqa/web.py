"""HTTP API for the frontend. Loopback only; single user."""
import asyncio
import json
import re
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, HttpUrl

from . import config, curator, fast, index, scheduler
from .hermes.runs import RunManager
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
    task = asyncio.create_task(scheduler.loop(runs)) if config.SCHEDULE else None
    yield
    if task:
        task.cancel()


app = FastAPI(title='EQA', lifespan=lifespan)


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


@app.get('/api/sources')
def list_sources(s: Store = Depends(store)):
    return s.sources()


@app.post('/api/sources', status_code=201)
def add_source(body: NewSource, s: Store = Depends(store)):
    if body.kind not in ('portal', 'venue_site') or not 1 <= body.schedule_days <= 30:
        raise HTTPException(422, 'kind must be portal|venue_site, schedule_days 1-30')
    venue_id = None
    if body.kind == 'venue_site':
        with s.write():
            venue_id = s.venue_for(body.name, website=str(body.url))['id']
    return s.source(s.add_source(str(body.url), body.name.strip(), body.kind, venue_id=venue_id,
                                 schedule_days=body.schedule_days))


@app.post('/api/sources/{source_id}/learn', status_code=202)
def learn(source_id: int, limit: int = 8):
    return _start(lambda: runs.learn(source_id, limit=limit))


@app.post('/api/sources/{source_id}/repair', status_code=202)
def repair(source_id: int):
    return _start(lambda: runs.repair(source_id))


def _start(begin):
    try:
        return {'run_id': begin()}
    except ValueError as exc:
        raise HTTPException(404, str(exc))


@app.post('/api/sources/{source_id}/check')
def check(source_id: int, s: Store = Depends(store)):
    """The fast path: the source's script, no agent. Runs in FastAPI's thread pool."""
    try:
        result = fast.check(s, source_id, judge=Judge())
    except ValueError as exc:
        raise HTTPException(409, str(exc))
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
def exhibitions(status: str | None = 'candidate', s: Store = Depends(store)):
    return s.exhibitions(status=status)


@app.post('/api/exhibitions/{exhibition_id}/reviewed')
def reviewed(exhibition_id: int, s: Store = Depends(store)):
    s.mark_reviewed(exhibition_id)
    return s.exhibition(exhibition_id)


@app.delete('/api/exhibitions/{exhibition_id}')
def delete(exhibition_id: int, s: Store = Depends(store)):
    try:
        s.delete_exhibition(exhibition_id)
    except ValueError:
        raise HTTPException(404, 'no_exhibition')
    return {'deleted': exhibition_id}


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
def new_thread(body: Question, s: Store = Depends(store)):
    if not body.question.strip():
        raise HTTPException(422, 'empty question')
    thread_id = curator.new_thread(s, body.question)
    return {'thread_id': thread_id, 'run_id': runs.curate(thread_id, body.question.strip())}


@app.post('/api/curator/threads/{thread_id}', status_code=202)
def follow_up(thread_id: int, body: Question, s: Store = Depends(store)):
    if curator.thread(s, thread_id) is None:
        raise HTTPException(404, 'no_thread')
    if not body.question.strip():
        raise HTTPException(422, 'empty question')
    return {'thread_id': thread_id, 'run_id': runs.curate(thread_id, body.question.strip())}


@app.get('/api/curator/threads/{thread_id}')
def get_thread(thread_id: int, s: Store = Depends(store)):
    found = curator.thread(s, thread_id)
    if found is None:
        raise HTTPException(404, 'no_thread')
    return found


@app.get('/posters/{name}.webp')
def poster(name: str):
    if not re.fullmatch(r'[0-9a-f]{32}', name):
        raise HTTPException(404)
    path = config.posters_dir() / (name + '.webp')
    if not path.exists():
        raise HTTPException(404)
    return FileResponse(path, media_type='image/webp')


def main():
    import uvicorn
    uvicorn.run(app, host='127.0.0.1', port=8765)


if __name__ == '__main__':
    main()
