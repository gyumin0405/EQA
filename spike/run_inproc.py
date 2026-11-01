"""Phase 0 spike: start worker.py (Hermes in-process) as a subprocess and follow its events.

    python run_inproc.py learn <slug> <url> [--limit N]
    python run_inproc.py prompt "<free text>" [--role curator]
"""
import json
import os
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

from run import LEARN, PYTHON

ROOT = Path(__file__).resolve().parent
LOGS = ROOT / 'data' / 'runs'
WORK = ROOT / 'data' / 'work'
HERMES = Path(os.environ['LOCALAPPDATA']) / 'hermes'
HERMES_HOME = ROOT.parent / '.hermes-home'


def hermes_env():
    """Hermes's own composed environment (what activate.ps1 sets up), plus our HERMES_HOME."""
    python = next((HERMES / 'tools').glob('python-*/python.exe'))
    composed = subprocess.run([str(python), '-m', 'pm.environments'], capture_output=True, check=True,
                              env={**os.environ, 'PYTHONPATH': str(HERMES / 'hermes-agent')},
                              encoding='utf-8')
    env = json.loads(composed.stdout)
    env['HERMES_HOME'] = str(HERMES_HOME)
    env['PYTHONIOENCODING'] = 'utf-8'
    return str(python), env


def main():
    if sys.argv[1] == 'learn':
        slug, url = sys.argv[2], sys.argv[3]
        limit = int(sys.argv[sys.argv.index('--limit') + 1]) if '--limit' in sys.argv else 10
        job, name = {'role': 'scout', 'prompt': LEARN.format(url=url, slug=slug, limit=limit, python=PYTHON)}, 'inproc-learn-' + slug
    else:
        role = sys.argv[sys.argv.index('--role') + 1] if '--role' in sys.argv else 'scout'
        job, name = {'role': role, 'prompt': sys.argv[2]}, 'inproc-prompt'
        if '--toolsets' in sys.argv:
            job['toolsets'] = sys.argv[sys.argv.index('--toolsets') + 1].split(',')
    python, env = hermes_env()
    LOGS.mkdir(parents=True, exist_ok=True)
    WORK.mkdir(parents=True, exist_ok=True)
    path = LOGS / ('%s-%s.jsonl' % (datetime.now().strftime('%m%d-%H%M%S'), name))
    started, counts, final = time.monotonic(), Counter(), {}
    with path.open('w', encoding='utf-8') as log, open(path.with_suffix('.stderr.log'), 'w', encoding='utf-8') as err:
        job_file = path.with_suffix('.job.json')
        job_file.write_text(json.dumps(job, ensure_ascii=False), encoding='utf-8')
        worker = subprocess.Popen([python, str(ROOT / 'worker.py'), str(job_file)], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  stderr=err, env=env, cwd=WORK, encoding='utf-8', errors='replace')
        for line in worker.stdout:
            log.write(line)
            log.flush()
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if event['event'] == 'tool.started':
                counts[event['tool']] += 1
                print('%7.1fs  %s' % (event['t'], event['tool']), flush=True)
            elif event['event'] in ('run.started', 'run.completed', 'run.failed'):
                final = event
                print(json.dumps(event, ensure_ascii=False)[:600], flush=True)
        worker.wait()
    summary = {'seconds': round(time.monotonic() - started, 1), 'exit_code': worker.returncode,
               'tool_calls': dict(counts), 'final': final}
    path.with_suffix('.summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=1)[:3000])


if __name__ == '__main__':
    main()
