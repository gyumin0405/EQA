"""Week 14: ask the evaluation questions through the running app and keep what RAGAS needs.

    .venv\\Scripts\\python.exe -X utf8 scripts\\ragas_collect.py <label> [api]

For each question in docs/week14/evalset.json: the answer (as the app shows it, after the
citation check), the passages the curator's tools actually returned (data/runs/<run>.tools.jsonl,
in the order it read them), time and tool calls. Writes docs/week14/<label>.answers.json.
"""
import json
import re
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
LABEL = sys.argv[1] if len(sys.argv) > 1 else 'baseline'
API = sys.argv[2] if len(sys.argv) > 2 else 'http://127.0.0.1:8766'
SET = ROOT / 'docs' / 'week14' / 'evalset.json'
MAX_CONTEXTS = 20


def head(ex):
    dates = '%s ~ %s' % (ex.get('start_date') or '', ex.get('end_date') or '')
    return '《%s》 | %s | %s | %s' % (ex.get('title'), ex.get('venue') or '', ex.get('address') or ex.get('district') or '',
                                     dates)


def contexts_of(run_id):
    """[(exhibition id, text)] in reading order, one per search hit, one per exhibition read in full."""
    path = ROOT / 'data' / 'runs' / ('%d.tools.jsonl' % run_id)
    out = []
    if not path.exists():
        return out
    for line in path.read_text(encoding='utf-8').splitlines():
        row = json.loads(line)
        tool = (row['tool'] or '').replace('mcp__curator__', '')
        try:
            outer = json.loads(row['result'])
            data = json.loads(outer['result']) if isinstance(outer.get('result'), str) else outer
        except (ValueError, TypeError, KeyError):
            continue
        if tool == 'search_exhibitions':
            for r in data.get('results', []):
                out.append((r['exhibition']['id'], '%s\n[%s] %s' % (head(r['exhibition']), r['cite_as'], r['passage'])))
        elif tool == 'get_exhibition' and 'passages' in data:
            body = '\n'.join('[%s] %s' % (p['cite_as'], p['text']) for p in data['passages'])
            out.append((data['id'], '%s\n%s' % (head(data), body[:3000])))
        elif tool == 'list_exhibitions':
            for ex in data.get('exhibitions', []):
                out.append((ex['id'], head(ex)))
    seen, unique = set(), []
    for key in out:
        if key not in seen:
            seen.add(key)
            unique.append(key)
    unique = unique[:MAX_CONTEXTS]
    # What the system text gave the curator besides the tools: today's date and the user's taste
    # ([p..]/[t..] lines it may cite). Last, so they do not move the retrieved passages' ranks.
    job = ROOT / 'data' / 'runs' / ('%d.job.json' % run_id)
    if job.exists():
        system = json.loads(job.read_text(encoding='utf-8')).get('system') or ''
        today = re.search(r'Today is (\S+) \(Seoul\)', system)
        if today:
            unique.append((None, '오늘(서울) 날짜: %s' % today.group(1).rstrip('.')))
        taste = [l for l in system.splitlines() if re.match(r'\[[pt]\d+\] ', l)]
        if taste:
            unique.append((None, '사용자 취향 (앱의 취향 페이지):\n' + '\n'.join(taste)))
    return unique


class Api:
    """The app's API, retrying a request that fails for a moment (SQLite busy, 500)."""

    def __init__(self, base):
        self.client = httpx.Client(base_url=base, timeout=60)

    def get(self, path):
        for attempt in range(6):
            reply = self.client.get(path)
            if reply.status_code == 200:
                return reply
            time.sleep(2 + attempt * 2)
        reply.raise_for_status()

    def post(self, path, json):
        return self.client.post(path, json=json)


def rebuild():
    """Recompute contexts for answers already collected (same answers, same runs)."""
    path = ROOT / 'docs' / 'week14' / ('%s.answers.json' % LABEL)
    rows = json.loads(path.read_text(encoding='utf-8'))
    for r in rows:
        ctx = contexts_of(r['run_id']) if r['run_id'] else []
        r['context_ids'], r['contexts'] = [i for i, _ in ctx], [t for _, t in ctx]
    path.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding='utf-8')
    print('rebuilt', path)


def main():
    if len(sys.argv) > 2 and sys.argv[2] == '--rebuild':
        return rebuild()
    only = set(sys.argv[3].split(',')) if len(sys.argv) > 3 else None
    items = [i for i in json.loads(SET.read_text(encoding='utf-8')) if not only or i['id'] in only]
    api = Api(API)
    rows = []
    for item in items:
        started = time.monotonic()
        reply = api.post('/api/curator/threads', json={'question': item['question']})
        if reply.status_code != 202:
            print(item['id'], 'refused', reply.status_code, reply.text[:200], flush=True)
            continue
        thread_id = reply.json()['thread_id']
        answer = None
        while time.monotonic() - started < 300:
            messages = api.get('/api/curator/threads/%d' % thread_id).json()['messages']
            answer = next((m for m in messages if m['role'] == 'assistant'), None)
            if answer:
                break
            time.sleep(2)
        seconds = round(time.monotonic() - started, 1)
        run_id = (answer or {}).get('run_id')
        run = api.get('/api/runs/%d' % run_id).json() if run_id else {}
        calls = [(e.get('tool') or '').replace('mcp__curator__', '') for e in run.get('events', [])
                 if e['type'] == 'tool.started' and e.get('tool') != 'tool_describe']
        ctx = contexts_of(run_id) if run_id else []
        text = (answer or {}).get('text') or ''
        rows.append({**item, 'label': LABEL, 'thread_id': thread_id, 'run_id': run_id, 'seconds': seconds,
                     'tool_calls': calls, 'response': text,
                     'cited': sorted({c['exhibition_id'] for c in (answer or {}).get('citations', [])
                                      if c.get('exhibition_id')}),
                     'context_ids': [i for i, _ in ctx], 'contexts': [t for _, t in ctx]})
        print('%s %5.1fs tools=%d ctx=%d cites=%d  %s' % (
            item['id'], seconds, len(calls), len(ctx), len(re.findall(r'\[c\d+', text)), item['question']), flush=True)
    out = ROOT / 'docs' / 'week14' / ('%s.answers.json' % LABEL)
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding='utf-8')
    print('wrote', out)


if __name__ == '__main__':
    main()
