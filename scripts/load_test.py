"""Ask the public demo N curator questions at once, each from its own browser, and time the answers.

    python scripts/load_test.py http://127.0.0.1:8790 20

Each question is a separate visitor, as in the room: it keeps the X-EQA-Visitor id the demo hands
out, and cookies like a browser (the Codespaces relay sets its own). Prints per-question time and
whether an answer with citations came back, and flags a visitor that reads a thread it did not ask.
Uses real model calls: N questions cost N answers.
"""
import json
import sys
import threading
import time
import urllib.request
from http.cookiejar import CookieJar

QUESTIONS = [
    '이번 주말 성수 근처에서 볼 만한 사진전 있어?', '종로구에서 이번 달 끝나는 전시 알려줘',
    '조각 작품 위주의 전시 추천해줘', '아이와 함께 가기 좋은 전시 있을까?', '국립현대미술관에서 지금 하는 전시는?',
    '서촌 근처 작은 갤러리 전시 추천', '미디어아트 전시 어디서 해?', '다음 달에 새로 열리는 전시 알려줘',
    '한국 근현대 회화 전시 찾아줘', '을지로 근처에서 퇴근 후 볼 만한 전시', '도자기나 공예 전시 있어?',
    '서울시립미술관 전시 중에 추천할 만한 것', '추상화 전시 보고 싶어', '이번 주에 끝나는 전시 뭐 있어?',
    '사진 작가 개인전 추천해줘', '강남 쪽에 볼 만한 전시 있어?', '설치 미술 전시 추천', '무료로 볼 수 있는 전시 있을까?',
    '여성 작가 전시 찾아줘', '안국역 근처 전시 알려줘',
]


def ask(base, question, results, index):
    jar = CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    started = time.monotonic()
    try:
        body = json.dumps({'question': question}).encode()
        request = urllib.request.Request(base + '/api/curator/threads', data=body,
                                         headers={'Content-Type': 'application/json'}, method='POST')
        response = opener.open(request, timeout=30)
        thread_id = json.load(response)['thread_id']
        visitor = {'X-EQA-Visitor': response.headers.get('X-EQA-Visitor', '')}
        while time.monotonic() - started < 600:
            time.sleep(3)
            poll = urllib.request.Request(base + '/api/curator/threads/%d' % thread_id, headers=visitor)
            thread = json.load(opener.open(poll, timeout=30))
            asked = thread['messages'][0]['text'] if thread['messages'] else ''
            if asked != question:   # this browser is reading someone else's thread
                results[index] = (None, 0, 'MISMATCH: reads %r' % asked[:30])
                return
            answers = [m for m in thread['messages'] if m['role'] == 'assistant']
            if answers:
                text = answers[-1]['text']
                results[index] = (time.monotonic() - started, len(answers[-1]['citations']), text[:60].replace('\n', ' '))
                return
        results[index] = (None, 0, 'timed out')
    except Exception as exc:   # report and keep the others going
        results[index] = (time.monotonic() - started, 0, 'error: %s' % exc)


def main():
    base, n = sys.argv[1].rstrip('/'), int(sys.argv[2]) if len(sys.argv) > 2 else 20
    results = [None] * n
    threads = [threading.Thread(target=ask, args=(base, QUESTIONS[i % len(QUESTIONS)], results, i)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    times = []
    for i, (seconds, citations, text) in enumerate(results):
        print('%2d %6s s  cites=%d  %s' % (i, '%.0f' % seconds if seconds else '-', citations, text))
        if seconds and citations and not text.startswith('답변을 만들지'):
            times.append(seconds)
    if times:
        times.sort()
        print('answered with citations: %d/%d, median %.0f s, slowest %.0f s'
              % (len(times), n, times[len(times) // 2], times[-1]))


if __name__ == '__main__':
    main()
