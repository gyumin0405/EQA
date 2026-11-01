"""Runs a venue's harvest script — code the agent wrote — inside fixed limits (D1).

Contract (skills/venue-<slug>/scripts/extract.py, see skills/venue-skill-author):
    python extract.py list            -> JSON list, every current and upcoming exhibition
    python extract.py detail <url>    -> JSON object, one exhibition's full fields
A script without the `list`/`detail` modes prints the full list when run with no arguments.

Limits: imports from a fixed list only, no file/process/eval builtins, separate process with
no secrets in its environment, UTF-8 forced, time limit. Network destinations are not yet
restricted (a known gap on Windows).
"""
import ast
import json
import os
import re
import subprocess
import sys
import time

from .config import SKILLS

ALLOWED_MODULES = {
    'argparse', 'base64', 'collections', 'concurrent', 'copy', 'dataclasses', 'datetime', 'enum', 'functools',
    'hashlib', 'html', 'itertools', 'json', 'logging', 'math', 'random', 're', 'string', 'sys', 'textwrap',
    'threading', 'time', 'typing', 'unicodedata', 'urllib', 'zoneinfo', '__future__',
    'httpx', 'bs4', 'lxml',
}
FORBIDDEN_CALLS = {'open', 'exec', 'eval', 'compile', '__import__', 'input', 'breakpoint', 'globals', 'setattr', 'delattr'}
SKILL_NAME = re.compile(r'venue-[a-z0-9-]{1,60}')
SECONDS = 150
KEEP_ENV = ('SYSTEMROOT', 'WINDIR', 'TEMP', 'TMP', 'PATH', 'HTTP_PROXY', 'HTTPS_PROXY', 'SSL_CERT_FILE')


class ScriptError(Exception):
    pass


def script_path(skill_name):
    if not SKILL_NAME.fullmatch(skill_name or ''):
        raise ScriptError('skill_name must look like venue-<slug>')
    path = SKILLS / skill_name / 'scripts' / 'extract.py'
    if not path.exists():
        raise ScriptError('missing skills/%s/scripts/extract.py' % skill_name)
    return path


def check_source(code):
    """Problems that keep a script from running; empty when it may run."""
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return ['syntax error line %s: %s' % (exc.lineno, exc.msg)]
    problems = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or '']
        else:
            names = []
        for name in names:
            if name.split('.')[0] not in ALLOWED_MODULES:
                problems.append('import %s is not allowed (line %d)' % (name, node.lineno))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in FORBIDDEN_CALLS:
            problems.append('%s() is not allowed (line %d)' % (node.func.id, node.lineno))
        if isinstance(node, ast.Attribute) and node.attr.startswith('__') and node.attr not in ('__name__', '__main__'):
            problems.append('dunder attribute %s is not allowed (line %d)' % (node.attr, node.lineno))
    return problems


def supports_modes(code):
    return bool(re.search(r"""['"]list['"]""", code)) and bool(re.search(r"""['"]detail['"]""", code))


def run(skill_name, *args, seconds=SECONDS):
    """Parsed JSON output and timing. Raises ScriptError with a reason the agent can act on."""
    path = script_path(skill_name)
    code = path.read_text(encoding='utf-8')
    problems = check_source(code)
    if problems:
        raise ScriptError('; '.join(problems[:10]))
    env = {k: os.environ[k] for k in KEEP_ENV if k in os.environ}
    env.update(PYTHONUTF8='1', PYTHONIOENCODING='utf-8', PYTHONDONTWRITEBYTECODE='1')
    started = time.monotonic()
    try:
        done = subprocess.run([sys.executable, '-I', '-X', 'utf8', str(path), *args], capture_output=True, timeout=seconds,
                              cwd=path.parent, env=env, encoding='utf-8', errors='replace')
    except subprocess.TimeoutExpired:
        raise ScriptError('timeout after %ds' % seconds)
    elapsed = round(time.monotonic() - started, 2)
    if done.returncode != 0:
        raise ScriptError('exit %d: %s' % (done.returncode, done.stderr[-1500:]))
    try:
        output = json.loads(done.stdout)
    except ValueError:
        raise ScriptError('stdout is not JSON: %r' % done.stdout[:300])
    return output, elapsed, done.stderr[-500:]


def listing(skill_name):
    """(items, seconds, mode). Uses `list` when the script has modes, else the full run."""
    code = script_path(skill_name).read_text(encoding='utf-8')
    mode = 'list' if supports_modes(code) else 'full'
    output, elapsed, _ = run(skill_name, *(['list'] if mode == 'list' else []))
    if not isinstance(output, list):
        raise ScriptError('list output must be a JSON list')
    problems = shape_problems(output)
    if problems:
        raise ScriptError('; '.join(problems[:10]))
    return output, elapsed, mode


def detail(skill_name, page_url):
    output, elapsed, _ = run(skill_name, 'detail', page_url, seconds=60)
    if not isinstance(output, dict):
        raise ScriptError('detail output must be a JSON object')
    return output


def shape_problems(items):
    problems = []
    for i, item in enumerate(items):
        if not isinstance(item, dict) or not item.get('title') or not item.get('page_url'):
            problems.append('item %d lacks title/page_url' % i)
            continue
        for key in ('start_date', 'end_date'):
            if item.get(key) and not re.fullmatch(r'\d{4}-\d{2}-\d{2}', str(item[key])):
                problems.append('item %d %s is not YYYY-MM-DD' % (i, key))
    return problems
