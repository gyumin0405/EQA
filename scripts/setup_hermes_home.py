"""Create or refresh .hermes-home, EQA's own Hermes home, from hermes-home.template.

    .venv\\Scripts\\python.exe scripts\\setup_hermes_home.py

The model key comes from the project .env (DEPLOY_API_KEY) and is written only to
.hermes-home/.env, which git ignores. Jev's OpenRouter key never enters Hermes: the app's MCP
process reads it from the project .env. Nothing is printed about their values.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOME = ROOT / '.hermes-home'
KEYS = {'DEPLOY_API_KEY': 'DEPLOY_API_KEY'}


def project_env():
    values = {}
    for line in (ROOT / '.env').read_text(encoding='utf-8').splitlines():
        name, sep, value = line.partition('=')
        if sep:
            values[name.strip()] = value.strip()
    return values


def main():
    HOME.mkdir(exist_ok=True)
    (ROOT / 'data' / 'work').mkdir(parents=True, exist_ok=True)
    template = (ROOT / 'hermes-home.template' / 'config.yaml').read_text(encoding='utf-8')
    config = template.replace('{ROOT}', ROOT.as_posix()).replace('{PYTHON}', Path(sys.executable).as_posix())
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
