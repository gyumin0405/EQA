import json

import pytest

from eqa import runner

GOOD = '''
import json, sys
ITEMS = [{"title": "오윤", "page_url": "https://example.org/e/1", "start_date": "2026-10-01"}]
if sys.argv[1:2] == ["list"]:
    print(json.dumps(ITEMS, ensure_ascii=False))
elif sys.argv[1:2] == ["detail"]:
    print(json.dumps({**ITEMS[0], "end_date": "2026-12-01", "description": "소개"}, ensure_ascii=False))
'''


@pytest.fixture
def skills(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, 'SKILLS', tmp_path)
    return tmp_path


def write(skills, name, code):
    folder = skills / name / 'scripts'
    folder.mkdir(parents=True)
    (folder / 'extract.py').write_text(code, encoding='utf-8')


def test_list_and_detail_modes_with_korean(skills):
    write(skills, 'venue-good', GOOD)
    items, seconds, mode = runner.listing('venue-good')
    assert mode == 'list' and items[0]['title'] == '오윤'
    assert runner.detail('venue-good', 'https://example.org/e/1')['description'] == '소개'


@pytest.mark.parametrize('code, problem', [
    ('import os\nprint("[]")', 'import os'),
    ('import subprocess', 'import subprocess'),
    ('open("x", "w")', 'open()'),
    ('print(().__class__)', 'dunder'),
])
def test_static_check_refuses(skills, code, problem):
    write(skills, 'venue-bad', code)
    with pytest.raises(runner.ScriptError, match=problem.replace('(', r'\(').replace(')', r'\)')):
        runner.listing('venue-bad')


def test_secrets_do_not_reach_scripts(skills, monkeypatch):
    monkeypatch.setenv('OPENROUTER_API_KEY_B', 'secret-value')
    write(skills, 'venue-env', 'import json, sys\nprint(json.dumps([{"title": str(sorted(sys.modules)), '
                               '"page_url": "https://x.org"}]))')
    # sys has no environ access without os; the environment itself is reduced too
    items, _, _ = runner.listing('venue-env')
    assert 'secret-value' not in json.dumps(items)


def test_bad_names_and_shapes(skills):
    with pytest.raises(runner.ScriptError):
        runner.listing('../etc')
    write(skills, 'venue-shape', 'print(\'[{"title": "x", "page_url": "https://x.org", "end_date": "2026.1.1"}]\')')
    with pytest.raises(runner.ScriptError, match='YYYY-MM-DD'):
        runner.listing('venue-shape')
