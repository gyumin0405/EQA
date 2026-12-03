"""Does the curator find exhibitions that are on the list? Asks through the running app.

    .venv\\Scripts\\python.exe -X utf8 scripts\\recall_eval.py [api] [out.md]

Each question names one exhibition on the list without always using its title (title, artist,
paraphrased theme), or a venue whose current exhibitions are all expected, or something that is
not on the list. For every answer the sheet says whether the expected exhibitions were
- named in the answer (cited, or title in the text),
- returned by a tool but left out by the model, or
- never returned by any tool,
and whether the answer said "없다" — the error being measured: saying an exhibition on the list
is not there.
"""
import json
import re
import sqlite3
import sys
import time
from datetime import date
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
API = sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:8766'
OUT = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / 'docs' / ('recall-eval-%s.md' % date.today().isoformat())

# (category, question, expected): expected is a list of exhibition ids, ('venue', name) for every
# exhibition on view there today, or [] for something that is not on the list.
QUESTIONS = [
    ('제목', '함혜경 개인전 아직 하고 있어?', [570]),
    ('제목', 'day for night 전시 어디서 해?', [495]),
    ('제목', '아라리오에서 병풍 전시 한다던데 언제까지야?', [262]),
    ('제목', '가나아트에서 하는 유실물 전시 정보 알려줘', [50]),
    ('제목', '김윤신 개인전 하는 데 있어?', [559]),
    ('제목', '안창홍 전시 어디서 해?', [568]),
    ('제목', '린 허쉬만 리슨 전시 언제까지야?', [2]),
    ('제목', '최하늘 이갈이 전시 보고 싶은데 정보 줘', [96]),
    ('작가', '박세진 회화를 볼 수 있는 곳 있어?', [495]),
    ('작가', '김희천 작업이 나오는 전시 있어?', [100]),
    ('작가', '엑소네모 작품을 전시하는 데 있어?', [548]),
    ('작가', '한진만 산수화를 볼 수 있는 전시가 있을까?', [517]),
    ('작가', '백재원 작가 작업을 볼 수 있는 곳이 있어?', [485]),
    ('주제', '극장이라는 공간, 영화관에 앉아 있는 경험 자체를 다루는 전시 있어?', [544]),
    ('주제', '화면 없이 소리로만 듣는 영화 같은 작품이 있다던데 어디야?', [100]),
    ('주제', '무지개 색을 주제로 한 회화 전시 있어?', [106]),
    ('주제', '에반게리온 종말 장면에서 영감을 받은 흑백 만화 작업 전시가 있을까?', [538]),
    ('주제', '장애예술인 작품을 볼 수 있는 아트페어가 있어?', [510]),
    ('주제', '밤에 청계천에서 볼 수 있는 미디어아트 있어?', [468]),
    ('주제', '피지컬 AI 시대에 인간과 비인간의 관계를 다루는 전시 있어?', [548]),
    ('주제', '아이랑 같이 그림책 원화를 볼 수 있는 전시 있을까?', [512]),
    ('주제', '기증받은 유물을 소개하는 박물관 전시 있어?', [397]),
    ('주제', '몽유병이나 잠들기 직전의 경련처럼 몸을 통제할 수 없는 순간을 다루는 전시?', [96]),
    ('장소', '아트선재센터에서 지금 하는 전시 전부 알려줘', ('venue', '아트선재센터')),
    ('장소', '서울시립 북서울미술관에서 지금 볼 수 있는 전시는?', ('venue', '북서울미술관')),
    ('장소', '리만머핀 서울에서 하는 전시 있어?', ('venue', '리만머핀')),
    ('없음', '바스키아 전시 서울에서 해?', []),
    ('없음', '뭉크 작품 볼 수 있는 전시 있어?', []),
    ('없음', '모네 전시 지금 어디서 해?', []),
]
DENIAL = re.compile(r'없습니다|없어요|없네요|없었|찾지 못|찾을 수 없|확인되지 않|보이지 않|나오지 않|목록에 없|없는 것 같')
BRACKETS = re.compile(r'[《》〈〉<>「」『』“”"\'‘’\[\]]')


def norm(text):
    return re.sub(r'\s+', '', BRACKETS.sub('', text or '')).lower()


def title_keys(title):
    """Pieces of a title that would show it was named: the whole and each part over 3 letters."""
    parts = re.split(r'[:：\-–—|]|\s{2,}', BRACKETS.sub(' ', title))
    return {norm(p) for p in [title, *parts] if len(norm(p)) >= 4}


def expected_ids(db, expected):
    if isinstance(expected, tuple):
        today = date.today().isoformat()
        return [r[0] for r in db.execute(
            "SELECT id FROM exhibitions WHERE status='candidate' AND venue_name LIKE ? AND "
            "(end_date IS NULL OR end_date>=?) AND (start_date IS NULL OR start_date<=? OR start_date_assumed=1)",
            ('%' + expected[1] + '%', today, today))]
    return list(expected)


def wait_for_answer(api, thread_id, started, timeout=300):
    while time.monotonic() - started < timeout:
        answers = [m for m in api.get('/api/curator/threads/%d' % thread_id).json()['messages']
                   if m['role'] == 'assistant']
        if answers:
            return answers[-1]
        time.sleep(2)
    return None


def tool_trace(run):
    """([(tool, query)], ids any tool returned)."""
    calls, returned = [], set()
    for e in run.get('events', []):
        tool = (e.get('tool') or '').replace('mcp__curator__', '')
        if e['type'] == 'tool.started' and tool != 'tool_describe':
            calls.append((tool, (e.get('text') or '')[:60]))
        if e['type'] == 'tool.completed':
            returned |= {int(x) for x in re.findall(r'\\"(?:id|exhibition_id)\\":\s*(\d+)', e.get('text') or '')}
            returned |= {int(x) for x in re.findall(r'"(?:id|exhibition_id)":\s*(\d+)', e.get('text') or '')}
    return calls, returned


def main():
    db = sqlite3.connect('file:%s?mode=ro' % (ROOT / 'data' / 'app.db'), uri=True)
    titles = dict(db.execute('SELECT id, title FROM exhibitions'))
    api = httpx.Client(base_url=API, timeout=60)
    rows = []
    for category, question, expected in QUESTIONS:
        want = expected_ids(db, expected)
        started = time.monotonic()
        thread_id = api.post('/api/curator/threads', json={'question': question}).json()['thread_id']
        answer = wait_for_answer(api, thread_id, started)
        seconds = round(time.monotonic() - started, 1)
        text = answer['text'] if answer else ''
        run = api.get('/api/runs/%d' % answer['run_id']).json() if answer and answer.get('run_id') else {}
        calls, returned = tool_trace(run)
        cited = {c['exhibition_id'] for c in (answer or {}).get('citations', [])}
        named = {i for i in want if i in cited or any(k in norm(text) for k in title_keys(titles[i]))}
        row = {'category': category, 'question': question, 'seconds': seconds, 'thread_id': thread_id,
               'want': want, 'named': sorted(named),
               'dropped': sorted(set(want) - named & returned), 'never': sorted(set(want) - named - returned),
               'denial': bool(DENIAL.search(text)), 'calls': calls, 'text': text or '(시간 초과)',
               'cited_titles': sorted({titles[i] for i in cited})}
        rows.append(row)
        print('%-3s %5.1fs want=%d named=%d dropped=%s never=%s denial=%s  %s' % (
            category, seconds, len(want), len(named), row['dropped'], row['never'], row['denial'], question),
            flush=True)
    write(rows, titles)


def write(rows, titles):
    hit = [r for r in rows if r['want']]
    missed = [r for r in hit if len(r['named']) < len(r['want'])]
    false_none = [r for r in hit if not r['named']]
    lines = ['# 큐레이터 재현율 평가 %s' % date.today().isoformat(), '',
             '목록에 있는 전시를 묻는 질문 %d개(제목·작가·주제 바꿔 말하기·장소)와 목록에 없는 것 %d개. '
             '앱 API 경유, 일정 실행기는 끈 상태.' % (len(hit), len(rows) - len(hit)), '',
             '- 하나도 못 찾은 질문(있는데 없다고 할 위험): **%d / %d**' % (len(false_none), len(hit)),
             '- 일부만 찾은 질문: %d' % (len(missed) - len(false_none)),
             '- 기대 전시 합계 %d건 중 답에 나온 것 %d건' % (sum(len(r['want']) for r in hit),
                                                   sum(len(r['named']) for r in hit)), '',
             '| 분류 | 질문 | 시간 | 기대 | 답에 나옴 | 도구가 줬는데 뺌 | 도구가 못 찾음 | "없다" 표현 |',
             '|---|---|---|---|---|---|---|---|']
    for r in rows:
        lines.append('| %s | %s | %.0fs | %d | %d | %s | %s | %s |' % (
            r['category'], r['question'], r['seconds'], len(r['want']), len(r['named']),
            ', '.join(str(i) for i in r['dropped']) or '', ', '.join(str(i) for i in r['never']) or '',
            '예' if r['denial'] else ''))
    for r in rows:
        lines += ['', '## [%s] %s' % (r['category'], r['question']), '',
                  '- 기대: %s' % ('; '.join('%d %s' % (i, titles[i]) for i in r['want']) or '(목록에 없음)'),
                  '- 도구 호출: %s' % ' → '.join('%s(%s)' % c for c in r['calls']), '', r['text']]
    OUT.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    (OUT.with_suffix('.json')).write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding='utf-8')
    print('wrote', OUT)


if __name__ == '__main__':
    main()
