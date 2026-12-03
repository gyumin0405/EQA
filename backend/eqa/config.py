"""Paths and secrets. Secrets come only from the project .env and are never logged."""
import os
from contextvars import ContextVar
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = Path(os.environ.get('EQA_DATA') or ROOT / 'data')
SKILLS = Path(os.environ.get('EQA_SKILLS') or ROOT / 'skills')
HERMES_HOME = Path(os.environ.get('EQA_HERMES_HOME') or ROOT / '.hermes-home')
HERMES_INSTALL = Path(os.environ.get('EQA_HERMES_INSTALL') or Path(os.environ.get('LOCALAPPDATA', '')) / 'hermes')


# Public demo (docs/deploy.md): visitors read a fixed snapshot; each browser keeps its own copy for
# stars, taste and questions. Learning, repair and other writes to the shared list are off.
PUBLIC = os.environ.get('EQA_PUBLIC', '0') == '1'
SCHEDULE = os.environ.get('EQA_SCHEDULE', '1') != '0' and not PUBLIC
# The taste summary is written again on its own as records change (docs/taste-design.md); tests and
# the public demo turn it off.
TASTE_AUTO = os.environ.get('EQA_TASTE_AUTO', '1') != '0' and not PUBLIC
# The visitor's own database for this request, set by eqa.public; None means the shared one.
VISITOR_DB: ContextVar[Path | None] = ContextVar('visitor_db', default=None)


def shared_db_path():
    return DATA / 'app.db'


def db_path():
    return VISITOR_DB.get() or shared_db_path()


def embedding_cache():
    """The local embedding model; the container image carries it outside the data volume."""
    return Path(os.environ.get('EQA_EMBEDDING_CACHE') or DATA / 'embedding-cache')


def runs_dir():
    """Where run job files and logs go: beside the database the run belongs to."""
    visitor = VISITOR_DB.get()
    return visitor.parent / 'runs' if visitor else DATA / 'runs'


def posters_dir():
    return DATA / 'posters'


def secret(name):
    """A value from the environment or the project .env; None when absent."""
    if os.environ.get(name):
        return os.environ[name]
    env = ROOT / '.env'
    if env.exists():
        for line in env.read_text(encoding='utf-8').splitlines():
            key, sep, value = line.partition('=')
            if sep and key.strip() == name:
                return value.strip()
    return None
