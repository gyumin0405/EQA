"""Create or refresh .hermes-home, EQA's own Hermes home, from hermes-home.template.

    .venv\\Scripts\\python.exe scripts\\setup_hermes_home.py

The model key comes from the project .env (DEPLOY_API_KEY) and is written only to
.hermes-home/.env, which git ignores. Jev's OpenRouter key never enters Hermes: the app's MCP
process reads it from the project .env. Nothing is printed about their values.
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOME = Path(os.environ.get('EQA_HERMES_HOME') or ROOT / '.hermes-home')
DATA = Path(os.environ.get('EQA_DATA') or ROOT / 'data')
KEYS = {'DEPLOY_API_KEY': 'DEPLOY_API_KEY'}


def project_env():
    """The project .env, then the environment (the container passes keys that way)."""
    values = {}
    if (ROOT / '.env').exists():
        for line in (ROOT / '.env').read_text(encoding='utf-8').splitlines():
            name, sep, value = line.partition('=')
            if sep:
                values[name.strip()] = value.strip()
    for name in KEYS.values():
        if os.environ.get(name):
            values[name] = os.environ[name]
    return values


def main():
    HOME.mkdir(parents=True, exist_ok=True)
    (DATA / 'work').mkdir(parents=True, exist_ok=True)
    template = (ROOT / 'hermes-home.template' / 'config.yaml').read_text(encoding='utf-8')
    cache = Path(os.environ.get('EQA_EMBEDDING_CACHE') or DATA / 'embedding-cache')
    config = (template.replace('{DATA}', DATA.as_posix()).replace('{EMBEDDING_CACHE}', cache.as_posix()).replace('{ROOT}', ROOT.as_posix())
              .replace('{PYTHON}', Path(sys.executable).as_posix()))
    url = os.environ.get('EQA_CURATOR_MCP_URL')
    if url:   # the public demo: one shared curator server over HTTP instead of one per run
        lines = config.splitlines(keepends=True)
        start = next(i for i, x in enumerate(lines) if x.rstrip() == '  curator:')
        end = next(i for i, x in enumerate(lines) if x.rstrip() == '  taste:')
        config = ''.join(lines[:start] + ['  curator:\n', '    url: "%s"\n' % url] + lines[end:])
    (HOME / 'config.yaml').write_text(config, encoding='utf-8')
    env = project_env()
    missing = [source for source in KEYS.values() if not env.get(source)]
    if missing:
        sys.exit('missing in .env: ' + ', '.join(missing))
    (HOME / '.env').write_text(''.join('%s=%s\n' % (name, env[source]) for name, source in KEYS.items()),
                               encoding='utf-8')
    print('wrote', HOME / 'config.yaml', 'and .env (%d keys)' % len(KEYS))


if __name__ == '__main__':
    main()
