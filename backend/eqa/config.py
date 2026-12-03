"""Paths and secrets. Secrets come only from the project .env and are never logged."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = Path(os.environ.get('EQA_DATA') or ROOT / 'data')
SKILLS = Path(os.environ.get('EQA_SKILLS') or ROOT / 'skills')
HERMES_HOME = Path(os.environ.get('EQA_HERMES_HOME') or ROOT / '.hermes-home')
SCHEDULE = os.environ.get('EQA_SCHEDULE', '1') != '0'
# The taste summary is written again on its own as records change (docs/taste-design.md); tests turn it off.
TASTE_AUTO = os.environ.get('EQA_TASTE_AUTO', '1') != '0'
HERMES_INSTALL = Path(os.environ.get('EQA_HERMES_INSTALL') or Path(os.environ.get('LOCALAPPDATA', '')) / 'hermes')


def db_path():
    return DATA / 'app.db'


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
