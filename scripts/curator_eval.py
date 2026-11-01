"""Ask the curator a fixed set of questions through the running app and write a review sheet.

    .venv\\Scripts\\python.exe -X utf8 scripts\\curator_eval.py [out.md]

Categories follow the previous project's 40-question review (fact, schedule, condition, medium,
theme, comparison, taste, artist, boundary, English, follow-up). Answers are for a person to
read; the script only measures time and citations.
"""
import json
import re
import sys
import time
from datetime import date

import httpx

API = 'http://127.0.0.1:8765'
QUESTIONS = [
    ('사실', '서도호 전시는 어디서 언제까지 해?', None),
    ('일정', '이번 주에 끝나는 전시 중 놓치면 아쉬운 걸 골라줘', None),
    ('조건', '아직 시작하지 않은 전시 중에 기대되는 걸 알려줘', None),
    ('매체', '사진 작업을 볼 수 있는 전시를 추천해줘', None),
    ('주제', '도시와 재개발, 사라지는 장소를 다루는 전시가 있어?', 'theme'),
    ('이어서', '그중 지금 바로 볼 수 있는 건 어느 거야?', 'theme'),
    ('주제', '생태나 식물, 자연과 인간의 관계를 다루는 전시는?', None),
    ('비교', '국립현대미술관의 서도호 전시와 올해의 작가상 2026은 어떻게 달라?', None),
    ('취향', '조용하고 명상적인 추상 회화를 좋아해. 어떤 전시가 맞을까?', None),
    ('작가', '박서보 작품을 볼 수 있는 전시가 있어?', None),
    ('경계', '부산에서 하는 전시도 알려줘', None),
    ('경계', '피카소 전시는 언제 해?', None),
    ('영어', 'Any exhibitions about technology and the human body?', None),
]


def wait_for_answer(api, thread_id, count, started, timeout=240):
    while time.monotonic() - started < timeout:
        thread = api.get('/api/curator/threads/%d' % thread_id).json()
        answers = [m for m in thread['messages'] if m['role'] == 'assistant']
        if len(answers) >= count:
            return answers[-1]
        time.sleep(1.5)
    return None


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else 'docs/curator-eval-%s.md' % date.today().isoformat()
    api = httpx.Client(base_url=API, timeout=60)
    threads, rows = {}, []
    for category, question, group in QUESTIONS:
        started = time.monotonic()
        if group and group in threads:
            thread_id, count = threads[group]
            api.post('/api/curator/threads/%d' % thread_id, json={'question': question}).raise_for_status()
            count += 1
        else:
            thread_id = api.post('/api/curator/threads', json={'question': question}).json()['thread_id']
            count = 1
        if group:
            threads[group] = (thread_id, count)
        answer = wait_for_answer(api, thread_id, count, started)
        seconds = round(time.monotonic() - started, 1)
        run = api.get('/api/runs/%d' % answer['run_id']).json() if answer and answer.get('run_id') else {}
        raw = json.loads(run.get('summary') or '{}').get('final_response') or ''
        raw_refs = set(re.findall(r'c\d+', ' '.join(re.findall(r'\[(c\d+(?:\s*,\s*c\d+)*)\]', raw))))
        rows.append({'category': category, 'question': question, 'seconds': seconds,
                     'answer': answer['text'] if answer else '(시간 초과)',
                     'citations': len(answer['citations']) if answer else 0,
                     'dropped': len(raw_refs) - len(answer['citations']) if answer else 0,
                     'tools': run.get('tool_calls'), 'cited': answer['citations'] if answer else []})
        print('%-4s %5.1fs tools=%s cites=%s dropped=%s  %s' % (category, seconds, rows[-1]['tools'],
              rows[-1]['citations'], rows[-1]['dropped'], question), flush=True)
    lines = ['# 큐레이터 평가 %s' % date.today().isoformat(), '',
             '질문 %d개, 앱 API(`/api/curator/threads`) 경유. 사람이 읽고 판단할 표. 시간은 질문 전송부터 답 저장까지.' % len(rows), '',
             '| 분류 | 질문 | 시간 | 도구 | 인용 | 버린 인용 |', '|---|---|---|---|---|---|']
    lines += ['| %s | %s | %.1fs | %s | %d | %d |' % (r['category'], r['question'], r['seconds'], r['tools'],
                                                     r['citations'], r['dropped']) for r in rows]
    for r in rows:
        lines += ['', '## [%s] %s' % (r['category'], r['question']), '', r['answer'], '']
        for c in r['cited']:
            lines.append('- `%s` %s — %s' % (c['id'], c['title'], c['passage'][:120].replace('\n', ' ')))
    open(out, 'w', encoding='utf-8').write('\n'.join(lines) + '\n')
    print('wrote', out)


if __name__ == '__main__':
    main()
