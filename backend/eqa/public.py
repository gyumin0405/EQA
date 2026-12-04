"""The public demo (docs/deploy.md): many visitors, no accounts, one fixed list.

What a visitor can do: look through the collected exhibitions, see them on the map, and ask the
curator. Collecting (sources, learning, repair, checks) and the personal features (stars,
reactions, notes, principles, the taste summary) are off.

- Every visitor reads the same snapshot (data/app.db). The first question from a browser gives it
  a copy of its own under data/visitors/<id>/, named by a random id, so its question threads are
  its own; from then on its requests use that copy. Nobody sees another's questions.
  The id travels in the X-EQA-Visitor header (the browser keeps it in localStorage), not a cookie:
  the Codespaces port relay keeps backend cookies itself and was seen sending one visitor's
  cookie with another visitor's requests (2026-12-04).
- Curator questions are limited per browser per day, per day in total (the cost cap), and in how
  many run at once (each answer is about 26k tokens and 60-90 s). An audience on one wifi shares
  one address, so the per-address limit is only a loose guard against one machine clearing its
  id over and over. EQA_CURATOR_OFF=1 stops new questions.

The curator's own boundaries do not change: it still reads through the read-only `curator` MCP
server (on the shared snapshot, which visitors cannot change) and the guardrails in guard.py.
"""
import os
import re
import secrets
import shutil
import sqlite3
import threading

from fastapi import HTTPException
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from . import config, domain

HEADER = 'X-EQA-Visitor'
VISITOR_ID = re.compile(r'[A-Za-z0-9_-]{24}')


def _int(name, default):
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


PER_VISITOR = _int('EQA_QUESTIONS_PER_VISITOR', 10)  # questions per browser per Seoul day
PER_ADDRESS = _int('EQA_QUESTIONS_PER_ADDRESS', 200)  # loose: a whole room may share one address
PER_DAY = _int('EQA_QUESTIONS_PER_DAY', 1000)         # all visitors together: the cost cap
AT_ONCE = _int('EQA_QUESTIONS_AT_ONCE', 20)           # curator runs at the same time (an audience of about 20)
MAX_VISITORS = _int('EQA_MAX_VISITORS', 400)          # visitor copies kept; the oldest go first
MAX_QUESTION = 500                                    # characters

# Writes a visitor may make, to their own copy. Everything else that is not a GET is refused.
ALLOWED = [re.compile(p) for p in (
    r'/api/exhibitions/\d+/opened',
    r'/api/curator/threads(/\d+(/restore)?)?',
    r'/api/runs/\d+/stop',
)]
# Reads of personal pages: empty in the demo, refused so nothing hints they exist.
PERSONAL = re.compile(r'/api/(bookmarks|taste)(/.*)?')
REFUSED = '공개 데모에서는 쓸 수 없는 기능입니다. 전시를 보고, 지도를 보고, 큐레이터에게 물어볼 수 있어요.'

_lock = threading.Lock()


def visitors_dir():
    return config.DATA / 'visitors'


def visitor_db(visitor_id):
    return visitors_dir() / visitor_id / 'app.db'


def new_visitor():
    """A fresh visitor id and its own copy of the snapshot (sqlite backup: a consistent copy)."""
    visitor_id = secrets.token_urlsafe(18)
    path = visitor_db(visitor_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    source = sqlite3.connect('file:%s?mode=ro' % config.shared_db_path().as_posix(), uri=True)
    target = sqlite3.connect(path)
    try:
        source.backup(target)
    finally:
        source.close()
        target.close()
    _trim()
    return visitor_id


def _trim():
    """Keep at most MAX_VISITORS copies (about 17 MB each); the least recently used go first."""
    with _lock:
        folders = [f for f in visitors_dir().iterdir() if f.is_dir()]
        if len(folders) <= MAX_VISITORS:
            return
        folders.sort(key=lambda f: (f / 'app.db').stat().st_mtime if (f / 'app.db').exists() else 0)
        for folder in folders[:len(folders) - MAX_VISITORS]:
            shutil.rmtree(folder, ignore_errors=True)


def allowed_write(path):
    return any(p.fullmatch(path) for p in ALLOWED)


class VisitorMiddleware(BaseHTTPMiddleware):
    """Picks the database for each request and refuses writes to the shared list."""

    async def dispatch(self, request, call_next):
        path, method = request.url.path, request.method
        visitor_id = request.headers.get(HEADER, '')
        known = bool(VISITOR_ID.fullmatch(visitor_id)) and visitor_db(visitor_id).exists()
        created = False
        if PERSONAL.fullmatch(path):
            return JSONResponse({'detail': REFUSED}, status_code=403)
        if method not in ('GET', 'HEAD', 'OPTIONS') and path.startswith('/api/'):
            if not allowed_write(path):
                return JSONResponse({'detail': REFUSED}, status_code=403)
            if not known and not path.endswith('/opened'):   # opening a sheet saves nothing worth a copy
                visitor_id, known, created = new_visitor(), True, True
        token = config.VISITOR_DB.set(visitor_db(visitor_id) if known else None)
        try:
            if known and not created:
                os.utime(visitor_db(visitor_id))   # recently used: kept longest
            if path.endswith('/opened') and not known:
                return JSONResponse({'opened': None})
            response = await call_next(request)
        finally:
            config.VISITOR_DB.reset(token)
        if created:
            response.headers[HEADER] = visitor_id
        return response


def client_address(request):
    """The visitor's address. Behind a proxy (EQA_TRUST_PROXY=1) the last X-Forwarded-For entry is
    the one our own proxy added; earlier entries can be written by anyone."""
    if os.environ.get('EQA_TRUST_PROXY') == '1':
        forwarded = request.headers.get('x-forwarded-for', '')
        if forwarded.strip():
            return forwarded.split(',')[-1].strip()
    return request.client.host if request.client else 'unknown'


def _usage():
    db = sqlite3.connect(config.DATA / 'public.db', timeout=10)
    db.execute('CREATE TABLE IF NOT EXISTS questions (day TEXT, address TEXT, n INTEGER, '
               'PRIMARY KEY (day, address))')
    db.execute('CREATE TABLE IF NOT EXISTS visitor_questions (day TEXT, visitor TEXT, n INTEGER, '
               'PRIMARY KEY (day, visitor))')
    return db


def take_question(request, question, running):
    """Count one curator question, or raise 429/503/422 with a reason the screen can show.
    `running` is how many curator answers are being written now."""
    if os.environ.get('EQA_CURATOR_OFF') == '1':
        raise HTTPException(503, '큐레이터를 잠시 멈췄습니다. 전시 목록과 지도는 그대로 볼 수 있어요.')
    if len(question) > MAX_QUESTION:
        raise HTTPException(422, '질문은 %d자 안으로 써 주세요.' % MAX_QUESTION)
    if running >= AT_ONCE:
        raise HTTPException(429, '지금 다른 분들의 질문에 답하는 중이에요 (동시 %d개). 1~2분 뒤에 다시 물어봐 주세요.' % AT_ONCE)
    day, address = domain.seoul_today().isoformat(), client_address(request)
    own = config.VISITOR_DB.get()
    visitor = own.parent.name if own else 'none'
    with _lock:
        db = _usage()
        try:
            total = db.execute('SELECT COALESCE(SUM(n), 0) FROM questions WHERE day=?', (day,)).fetchone()[0]
            here = db.execute('SELECT n FROM questions WHERE day=? AND address=?', (day, address)).fetchone()
            mine = db.execute('SELECT n FROM visitor_questions WHERE day=? AND visitor=?', (day, visitor)).fetchone()
            if total >= PER_DAY:
                raise HTTPException(429, '오늘 준비한 질문 수(%d개)를 다 썼어요. 내일 다시 와 주세요.' % PER_DAY)
            if mine and mine[0] >= PER_VISITOR:
                raise HTTPException(429, '한 사람이 하루에 %d개까지 물어볼 수 있어요. 내일 다시 와 주세요.' % PER_VISITOR)
            if here and here[0] >= PER_ADDRESS:
                raise HTTPException(429, '이 네트워크에서 오늘 물어볼 수 있는 질문을 다 썼어요. 내일 다시 와 주세요.')
            db.execute('INSERT INTO questions VALUES (?,?,1) ON CONFLICT(day, address) DO UPDATE SET n=n+1',
                       (day, address))
            db.execute('INSERT INTO visitor_questions VALUES (?,?,1) ON CONFLICT(day, visitor) DO UPDATE SET n=n+1',
                       (day, visitor))
            db.commit()
        finally:
            db.close()


def settings():
    """What the screen needs to know about this deployment."""
    if not config.PUBLIC:
        return {'public': False}
    return {'public': True, 'questions_per_visitor': PER_VISITOR, 'curator_off': os.environ.get('EQA_CURATOR_OFF') == '1'}

