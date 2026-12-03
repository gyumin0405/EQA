"""RunManager: one Hermes agent run = one worker subprocess; its events go to the run log."""
import json
import os
import re
import signal
import subprocess
import threading
from functools import lru_cache
from pathlib import Path

from .. import config, curator, domain, guard, taste
from ..store import Store
from . import prompts

WORKER = Path(__file__).with_name('worker.py')
TASTE_TIMEOUT = 600   # seconds; a summary run normally takes one to two minutes


def hermes_python():
    """Hermes's own interpreter in its managed tool store: python.exe on Windows, bin/python3 on Linux."""
    tools = config.HERMES_INSTALL / 'tools'
    return next(tools.glob('python-*/python.exe'), None) or next(tools.glob('python-*/bin/python3'), None)


def hermes_missing():
    """Why no agent can start (Hermes is not where config says), or None when it can."""
    if hermes_python() is None:
        return 'Hermes를 찾지 못했습니다 (%s). Hermes가 설치되어 있어야 큐레이터와 에이전트가 동작합니다.' % config.HERMES_INSTALL
    return None


@lru_cache(maxsize=1)
def hermes_runtime():
    """Hermes's interpreter and composed environment (what activate.ps1 / activate set up)."""
    python = hermes_python()
    composed = subprocess.run([str(python), '-m', 'pm.environments'], capture_output=True, check=True,
                              env={**os.environ, 'PYTHONPATH': str(config.HERMES_INSTALL / 'hermes-agent')},
                              encoding='utf-8')
    env = json.loads(composed.stdout)
    env.update(HERMES_HOME=str(config.HERMES_HOME), PYTHONUTF8='1', PYTHONIOENCODING='utf-8',
               EQA_DATA=str(config.DATA), EQA_SKILLS=str(config.SKILLS),
               DEPLOY_API_KEY=config.secret('DEPLOY_API_KEY') or '')
    return str(python), env


LANGUAGE_HOSTS = {'www', 'korean', 'kr', 'ko', 'en', 'eng', 'm'}
PUBLIC_SUFFIXES = {'com', 'net', 'org', 'kr', 'co', 'go', 'or', 'ac', 're', 'ne'}


def skill_name_for(source):
    """venue-<site>: korean.visitseoul.net -> visitseoul, culture.seoul.go.kr -> culture-seoul."""
    host = re.sub(r'^https?://', '', source['url']).split('/')[0].split(':')[0].lower()
    labels = [x for x in host.split('.') if x not in LANGUAGE_HOSTS]
    while len(labels) > 1 and labels[-1] in PUBLIC_SUFFIXES:
        labels.pop()
    slug = re.sub(r'[^a-z0-9]+', '-', '-'.join(labels)).strip('-')[:40] or 'source'
    return 'venue-' + slug


class RunManager:
    """Scout runs one at a time (they write skills and drive a browser); the rest wait in a queue.

    Curator answers run beside them in the same Hermes home. Hermes advises against two agent
    processes on one profile; a curator run only reads through MCP, so the exposure is Hermes's
    own session records (not seen to fail so far).
    """

    def __init__(self):
        self.lock = threading.Lock()
        self.active = {}     # run_id -> Popen, the one scout run
        self.queue = []      # scout run_ids waiting, oldest first
        # (database, run_id) -> Popen, curator and taste answers. In the public demo every visitor has
        # a database of their own, so run ids repeat across visitors.
        self.curating = {}
        self.on_learned = None   # called with a store after each scout run (e.g. refresh the index)

    def learn(self, source_id, *, limit=8):
        return self._enqueue('learn', source_id, lambda source: prompts.learn(source, skill_name_for(source), limit))

    def repair(self, source_id):
        return self._enqueue('repair', source_id, lambda source: prompts.repair(source, source['last_error']))

    def _enqueue(self, kind, source_id, prompt_for):
        """The run id; an existing waiting or running run of this source is returned instead of a second one."""
        store = Store(config.db_path())
        try:
            source = store.source(source_id)
            if source is None:
                raise ValueError('no_source')
            pending = store.pending_run(source_id)
            if pending:
                return pending
            run_id = store.start_run(kind, source_id, status='queued')
            job = {'role': 'scout', 'prompt': prompt_for(source), 'task_id': 'eqa-run-%d' % run_id}
        finally:
            store.close()
        self._write_job(run_id, job)
        with self.lock:
            self.queue.append(run_id)
        self._launch_next()
        return run_id

    def curating_count(self):
        with self.lock:
            return len(self.curating)

    def curate(self, thread_id, question):
        """One curator answer in a thread. Not queued: it is short and touches no skills or browser."""
        db, folder = config.db_path(), config.runs_dir()
        store = Store(db)
        try:
            history = curator.history(store, thread_id)
            # The taste the answer is given under; its [p]/[t] citations are checked against this.
            taste_now = curator.taste_snapshot(store)
            run_id = store.start_run('curate')
            # The question carries its run, so a reloaded page can still stop it.
            curator.add_message(store, thread_id, 'user', question, run_id=run_id)
        finally:
            store.close()
        self._write_job(run_id, {'role': 'curator', 'prompt': question, 'history': history,
                                 'system': curator.system_text(taste=taste_now, taste_note=not config.PUBLIC),
                                 'task_id': 'eqa-curate-%d' % run_id},
                        folder)

        def done(store, status, final):
            if status == 'stopped':
                curator.add_message(store, thread_id, 'assistant', '질문을 멈췄습니다.', run_id=run_id)
                return
            if status != 'completed':
                curator.add_message(store, thread_id, 'assistant',
                                    '답변을 만들지 못했습니다 (%s). 다시 물어봐 주세요.' % status, run_id=run_id)
                return
            text, suggestion = curator.taste_suggestion((final or {}).get('final_response') or '')
            if config.PUBLIC:   # no taste page to keep it on
                suggestion = None
            verdict, text = guard.check_answer(text)   # output rail
            if verdict == 'block':
                suggestion = None
                store.add_event(run_id, 10 ** 6, 0, 'guard.output_blocked', None, 'answer replaced')
            text, citations = curator.check_citations(store, text, taste_now)
            curator.add_message(store, thread_id, 'assistant', text, citations=citations, run_id=run_id,
                                taste_suggestion=suggestion)
        process, stderr = self._spawn(run_id, folder)
        with self.lock:
            self.curating[(str(db), run_id)] = process
        threading.Thread(target=self._follow, args=(run_id, process, stderr, done, db), daemon=True).start()
        return run_id

    def taste(self):
        """Write the taste summary again (docs/taste-design.md). Not queued behind scout runs: it is
        short and only reads; one at a time. Returns the run id (an active one if there is)."""
        store = Store(config.db_path())
        try:
            active = taste.active_run(store)
            if active:
                return active
            run_id = store.start_run('taste')
            started_at = store.run(run_id)['started_at']
        finally:
            store.close()
        self._write_job(run_id, {'role': 'taste', 'prompt': 'Update the taste summary.',
                                 'system': prompts.TASTE.format(today=domain.seoul_today().isoformat()),
                                 'task_id': 'eqa-taste-%d' % run_id})

        def done(store, status, final):
            taste.link_run(store, run_id, started_at)
        db = config.db_path()
        process, stderr = self._spawn(run_id)
        with self.lock:
            self.curating[(str(db), run_id)] = process
        threading.Thread(target=self._follow, args=(run_id, process, stderr, done, db), daemon=True).start()
        # 2026-11-16: a run hung for hours retrying an unreachable model provider, and while it
        # "ran" no new summary could start. Past the limit it is stopped (a no-op if already done).
        timer = threading.Timer(TASTE_TIMEOUT, lambda: self.stop(run_id))
        timer.daemon = True
        timer.start()
        return run_id

    @staticmethod
    def _write_job(run_id, job, folder=None):
        folder = folder or config.runs_dir()
        folder.mkdir(parents=True, exist_ok=True)
        (folder / ('%d.job.json' % run_id)).write_text(json.dumps(job, ensure_ascii=False), encoding='utf-8')

    @staticmethod
    def _spawn(run_id, folder=None):
        folder = folder or config.runs_dir()
        python, env = hermes_runtime()
        work = config.DATA / 'work'
        work.mkdir(parents=True, exist_ok=True)
        stderr = open(folder / ('%d.stderr.log' % run_id), 'w', encoding='utf-8')
        # Its own process group on Linux, so stopping a run can end everything it started.
        extra = {} if os.name == 'nt' else {'start_new_session': True}
        process = subprocess.Popen([python, str(WORKER), str(folder / ('%d.job.json' % run_id))],
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=stderr, env=env,
                                   cwd=work, encoding='utf-8', errors='replace', **extra)
        return process, stderr

    def _launch_next(self):
        with self.lock:
            if self.active or not self.queue:
                return
            run_id = self.queue.pop(0)
            store = Store(config.db_path())
            run = store.run(run_id)
            store.set_run_status(run_id, 'running')
            store.update_source(run['source_id'], status='learning')
            store.close()
            process, stderr = self._spawn(run_id)
            self.active[run_id] = process
        source_id = run['source_id']

        def done(store, status, final):
            source = store.source(source_id)
            if source and source['status'] == 'learning':   # register_skill did not happen
                store.update_source(source_id, status='broken' if source['skill_name'] else 'new',
                                    last_error='agent run %s ended without a registered skill' % status)
            if self.on_learned:
                self.on_learned(store)
        threading.Thread(target=self._follow, args=(run_id, process, stderr, done), daemon=True).start()

    def _follow(self, run_id, process, stderr, done, db=None):
        """db: the database of a curator or taste run; None for a scout run (the shared one)."""
        store = Store(db or config.shared_db_path())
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
                             summary={'final_response': (final or {}).get('final_response'),
                                      'usage': (final or {}).get('usage')},
                             error=None if status == 'completed' else (final or {}).get('detail') or 'exit %s' % process.returncode)
        finally:
            try:
                done(store, status, final)
            finally:
                store.close()
                stderr.close()
                with self.lock:
                    if db is None:
                        self.active.pop(run_id, None)
                    else:
                        self.curating.pop((str(db), run_id), None)
                self._launch_next()

    def stop(self, run_id):
        with self.lock:
            if run_id in self.queue:
                self.queue.remove(run_id)
                store = Store(config.db_path())
                store.finish_run(run_id, 'stopped', error='removed from the queue')
                store.close()
                return True
            process = self.curating.get((str(config.db_path()), run_id))
            if process is None and config.VISITOR_DB.get() is None:
                process = self.active.get(run_id)
        if process is None:
            return False
        process.eqa_stopped = True
        # The agent may have started a browser; end the whole tree.
        if os.name == 'nt':
            subprocess.run(['taskkill', '/T', '/F', '/PID', str(process.pid)], capture_output=True)
        else:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        return True
