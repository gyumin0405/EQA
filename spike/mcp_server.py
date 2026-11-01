"""Phase 0 spike: the smallest `eqa` MCP server Hermes can call.

Stores to JSONL under spike/data. Not the real app: no rules beyond basic validation.
"""
import json
import os
import re
import subprocess
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlparse

from mcp.server.mcpserver import MCPServer

import jev

# On Korean Windows the stdio pipes default to cp949; MCP frames are UTF-8 JSON.
sys.stdin.reconfigure(encoding='utf-8')
sys.stdout.reconfigure(encoding='utf-8')

ROOT = Path(__file__).resolve().parent
DATA = ROOT / 'data'
SKILLS = ROOT.parent / 'skills'
SAVED = DATA / 'saved.jsonl'
LOG = DATA / 'calls.jsonl'
DATE = re.compile(r'\d{4}-\d{2}-\d{2}')

server = MCPServer('eqa', instructions=(
    'Exhibition store for the EQA app. Save every current or upcoming exhibition you read with '
    'save_exhibition, judge poster candidates with judge_posters (never decide posters yourself), '
    'and test a venue harvest script with test_site_script before you finish.'))


def log(tool, **fields):
    DATA.mkdir(exist_ok=True)
    with LOG.open('a', encoding='utf-8') as f:
        f.write(json.dumps({'ts': datetime.now(timezone.utc).isoformat(), 'tool': tool, **fields},
                           ensure_ascii=False) + '\n')


def public_url(value):
    parsed = urlparse(value or '')
    if parsed.scheme not in ('http', 'https') or not parsed.hostname:
        raise ValueError('url must be public http(s): %r' % value)
    return value


def saved(source_url=None):
    if not SAVED.exists():
        return []
    rows = [json.loads(line) for line in SAVED.read_text(encoding='utf-8').splitlines() if line.strip()]
    return [r for r in rows if source_url is None or r['source_url'] == source_url]


@server.tool()
def save_exhibition(source_url: str, page_url: str, title: str, venue: str,
                    start_date: str = '', end_date: str = '', artists: list[str] | None = None,
                    description: str = '', poster_url: str = '') -> dict:
    """Save one exhibition you actually read. source_url is the tracked listing/venue page the run
    started from; page_url is the exhibition's own detail page. Dates are YYYY-MM-DD; leave a date
    empty when the page does not print it. description is the exhibition's own intro text, copied."""
    public_url(source_url)
    public_url(page_url)
    for d in (start_date, end_date):
        if d and not DATE.fullmatch(d):
            return {'ok': False, 'error': 'dates must be YYYY-MM-DD'}
    if start_date and end_date and start_date > end_date:
        return {'ok': False, 'error': 'start_date after end_date'}
    if end_date and end_date < date.today().isoformat():
        return {'ok': False, 'error': 'already_ended: not saved'}
    if not title.strip() or not venue.strip():
        return {'ok': False, 'error': 'title and venue are required'}
    duplicate = any(r['page_url'] == page_url and r['title'] == title for r in saved(source_url))
    if not duplicate:
        DATA.mkdir(exist_ok=True)
        with SAVED.open('a', encoding='utf-8') as f:
            f.write(json.dumps({'source_url': source_url, 'page_url': page_url, 'title': title.strip(),
                                'venue': venue.strip(), 'start_date': start_date, 'end_date': end_date,
                                'artists': artists or [], 'description': description[:6000],
                                'poster_url': poster_url}, ensure_ascii=False) + '\n')
    log('save_exhibition', title=title, duplicate=duplicate)
    return {'ok': True, 'duplicate': duplicate, 'saved_for_source': len(saved(source_url))}


@server.tool()
def judge_posters(title: str, page_url: str, image_urls: list[str]) -> dict:
    """Ask the Jev judge which of up to 4 large images on an exhibition's own detail page is its
    poster. Pass them in page order, og:image first, after dropping obvious icons. Returns each
    image's choice and probability and the adopted poster url (or null)."""
    public_url(page_url)
    started = time.monotonic()
    try:
        result = jev.judge_posters(title, [public_url(u) for u in image_urls], page_url)
    except Exception as exc:
        log('judge_posters', title=title, error=type(exc).__name__)
        return {'ok': False, 'error': '%s: %s' % (type(exc).__name__, str(exc)[:300])}
    log('judge_posters', title=title, adopted=result['adopted'], cost_usd=result['cost_usd'],
        seconds=round(time.monotonic() - started, 2))
    return {'ok': True, **result}


@server.tool()
def list_saved(source_url: str) -> dict:
    """Exhibitions saved so far for this source (title, page_url, dates, poster_url)."""
    rows = saved(source_url)
    return {'count': len(rows), 'items': [{k: r[k] for k in ('title', 'page_url', 'start_date', 'end_date', 'poster_url')}
                                          for r in rows]}


@server.tool()
def test_site_script(skill_name: str, source_url: str) -> dict:
    """Run skills/<skill_name>/scripts/extract.py the way the app will on later visits (no agent,
    no browser): `python extract.py` must print a JSON list of exhibitions with the same fields as
    save_exhibition. Compares the output with what you saved for source_url."""
    if not re.fullmatch(r'venue-[a-z0-9-]{1,60}', skill_name):
        return {'ok': False, 'error': 'skill_name must look like venue-<slug>'}
    script = SKILLS / skill_name / 'scripts' / 'extract.py'
    if not script.exists():
        return {'ok': False, 'error': 'missing %s' % script}
    started = time.monotonic()
    try:
        run = subprocess.run([sys.executable, str(script)], capture_output=True, timeout=180,
                             cwd=script.parent, encoding='utf-8', errors='replace',
                             env={**os.environ, 'PYTHONUTF8': '1', 'PYTHONIOENCODING': 'utf-8'})
    except subprocess.TimeoutExpired:
        return {'ok': False, 'error': 'timeout after 180s'}
    seconds = round(time.monotonic() - started, 2)
    if run.returncode != 0:
        log('test_site_script', skill=skill_name, ok=False, seconds=seconds)
        return {'ok': False, 'exit_code': run.returncode, 'stderr': run.stderr[-2000:]}
    try:
        items = json.loads(run.stdout)
        assert isinstance(items, list)
    except Exception:
        return {'ok': False, 'error': 'stdout is not a JSON list', 'stdout_head': run.stdout[:800]}
    problems = []
    for i, item in enumerate(items):
        if not isinstance(item, dict) or not item.get('title') or not item.get('page_url'):
            problems.append('item %d lacks title/page_url' % i)
        for field in ('start_date', 'end_date'):
            if item.get(field) and not DATE.fullmatch(str(item[field])):
                problems.append('item %d %s not YYYY-MM-DD' % (i, field))
    expected = {(unquote(r['page_url']), r['title']) for r in saved(source_url)}
    got = {(unquote(i.get('page_url') or ''), i.get('title')) for i in items if isinstance(i, dict)}
    expected_pages, got_pages = {p for p, _ in expected}, {p for p, _ in got}
    report = {'ok': not problems and expected_pages <= got_pages, 'seconds': seconds,
              'script_items': len(items), 'saved_items': len(expected),
              'missing_from_script': sorted(expected_pages - got_pages)[:20],
              'extra_in_script': sorted(got_pages - expected_pages)[:20],
              'title_mismatches': sorted(t for p, t in expected if p in got_pages and (p, t) not in got)[:20],
              'with_poster_url': sum(1 for i in items if isinstance(i, dict) and i.get('poster_url')),
              'problems': problems[:20], 'stderr_tail': run.stderr[-500:]}
    log('test_site_script', skill=skill_name, ok=report['ok'], seconds=seconds, items=len(items))
    return report


if __name__ == '__main__':
    server.run('stdio')
