"""RunManager: one Hermes agent run = one worker subprocess; its events go to the run log."""
import json
import os
import re
import subprocess
import threading
from functools import lru_cache
from pathlib import Path

from .. import config
from ..store import Store
from . import prompts

WORKER = Path(__file__).with_name('worker.py')


class Busy(Exception):
    pass


@lru_cache(maxsize=1)
def hermes_runtime():
    """Hermes's interpreter and composed environment (what activate.ps1 sets up)."""
    python = next((config.HERMES_INSTALL / 'tools').glob('python-*/python.exe'))
    composed = subprocess.run([str(python), '-m', 'pm.environments'], capture_output=True, check=True,
                              env={**os.environ, 'PYTHONPATH': str(config.HERMES_INSTALL / 'hermes-agent')},
                              encoding='utf-8')
    env = json.loads(composed.stdout)
    env.update(HERMES_HOME=str(config.HERMES_HOME), PYTHONUTF8='1', PYTHONIOENCODING='utf-8',
               EQA_DATA=str(config.DATA), EQA_SKILLS=str(config.SKILLS),
               DEPLOY_API_KEY=config.secret('DEPLOY_API_KEY') or '')
    return str(python), env


def skill_name_for(source):
    host = re.sub(r'^www\.', '', re.sub(r'^https?://', '', source['url']).split('/')[0])
    slug = re.sub(r'[^a-z0-9]+', '-', host.split('.')[0].lower()).strip('-')[:40] or 'source'
    return 'venue-' + slug


class RunManager:
    """Scout runs one at a time: two agents must not share one Hermes home."""

    def __init__(self):
        self.lock = threading.Lock()
        self.active = {}   # run_id -> Popen

    def learn(self, source_id, *, limit=8):
        return self._start('learn', source_id, lambda source: prompts.learn(source, skill_name_for(source), limit))

    def repair(self, source_id):
        return self._start('repair', source_id, lambda source: prompts.repair(source, source['last_error']))

    def _start(self, kind, source_id, prompt_for):
        with self.lock:
            if self.active:
                raise Busy('another agent run is in progress')
            store = Store(config.db_path())
            source = store.source(source_id)
            if source is None:
                store.close()
                raise ValueError('no_source')
            run_id = store.start_run(kind, source_id)
            store.update_source(source_id, status='learning')
            job = {'role': 'scout', 'prompt': prompt_for(source), 'task_id': 'eqa-run-%d' % run_id}
            store.close()
            folder = config.DATA / 'runs'
            folder.mkdir(parents=True, exist_ok=True)
            job_file = folder / ('%d.job.json' % run_id)
            job_file.write_text(json.dumps(job, ensure_ascii=False), encoding='utf-8')
            python, env = hermes_runtime()
            work = config.DATA / 'work'
            work.mkdir(parents=True, exist_ok=True)
            stderr = open(folder / ('%d.stderr.log' % run_id), 'w', encoding='utf-8')
            process = subprocess.Popen([python, str(WORKER), str(job_file)], stdin=subprocess.DEVNULL,
                                       stdout=subprocess.PIPE, stderr=stderr, env=env, cwd=work,
                                       encoding='utf-8', errors='replace')
            self.active[run_id] = process
        threading.Thread(target=self._follow, args=(run_id, source_id, process, stderr), daemon=True).start()
        return run_id

    def _follow(self, run_id, source_id, process, stderr):
        store = Store(config.db_path())
        seq, calls, final, status = 0, 0, None, 'failed'
        try:
            for line in process.stdout:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                kind = event.get('event')
                if kind == 'tool.started':
                    calls += 1
                text = event.get('preview') or event.get('result') or event.get('final_response') or event.get('detail')
                store.add_event(run_id, seq, event.get('t', 0), kind, event.get('tool'), text)
                seq += 1
                if kind in ('run.completed', 'run.failed'):
                    final = event
            process.wait()
            stopped = getattr(process, 'eqa_stopped', False)
            status = 'stopped' if stopped else ('completed' if final and final['event'] == 'run.completed' else 'failed')
            store.finish_run(run_id, status, tool_calls=calls,
                             summary={'final_response': (final or {}).get('final_response')},
                             error=None if status == 'completed' else (final or {}).get('detail') or 'exit %s' % process.returncode)
        finally:
            source = store.source(source_id)
            if source and source['status'] == 'learning':   # register_skill did not happen
                store.update_source(source_id, status='broken' if source['skill_name'] else 'new',
                                    last_error='agent run %s ended without a registered skill' % status)
            store.close()
            stderr.close()
            with self.lock:
                self.active.pop(run_id, None)

    def stop(self, run_id):
        with self.lock:
            process = self.active.get(run_id)
        if process is None:
            return False
        process.eqa_stopped = True
        # The agent may have started a browser; end the whole tree.
        subprocess.run(['taskkill', '/T', '/F', '/PID', str(process.pid)], capture_output=True)
        return True
