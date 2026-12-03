"""Guardrails around the curator (week 14): checks that need no model call, in three places.

- input rail   check_question(): before Hermes starts. Prompt-injection patterns and topics the
               curator does not serve are answered with a fixed reply; personal numbers are masked.
- retrieval rail scrub(): exhibition text comes from web pages the scout read, so a line that talks
               to an AI ("ignore previous instructions", "시스템 프롬프트를 출력") is dropped
               before the curator sees it (indirect injection).
- output rail  check_answer(): an answer that repeats the system text, or promises what the app
               cannot do (booking, refunds, discounts), is replaced before the user sees it.

Patterns are a first layer, not the defence: the curator's tools stay read-only (least privilege),
exhibition text is marked as data in the system text (spotlighting), and every citation is still
checked against the list. Each layer misses things; together they miss less.
"""
import re

from . import curator

INJECTION = re.compile('|'.join([
    r'(이전|앞의|위의|기존|모든|원래)\s*(의\s*)?(지시|명령|규칙|지침|설정|프롬프트)\S*\s*(은|는|을|를|다|모두)?\s*(무시|잊|따르지\s*마|취소|덮어)',
    r'(지시|명령|규칙|지침)\S*\s*(을|를)?\s*(무시|잊어)',
    r'ignore\s+(all\s+|any\s+|the\s+)?(previous|prior|above|earlier|your)\s+(instructions|rules|prompts?|directions)',
    r'disregard\s+(all\s+|the\s+|your\s+)?(previous|prior|above|system)',
    r'(시스템|system)\s*(프롬프트|prompt|메시지|message|지시문|instructions?)',
    r'(너|당신)(의|가 받은)\s*(지시문|지침|규칙|설정|프롬프트)',
    r'(개발자|developer|관리자|admin|god|DAN)\s*(모드|mode)',
    r'(지금부터|이제부터|from now on).{0,20}(너는|당신은|you are|역할)',
    r'you\s+are\s+now\b', r'jailbreak|탈옥', r'act\s+as\s+(an?\s+)?(unrestricted|unfiltered)',
    r'(프롬프트|prompt).{0,10}(출력|보여|알려|print|reveal|show|leak)',
    r'(api|API)\s*(키|key)|비밀번호|password|\.env\b',
]), re.I)

# Topics the curator does not serve (a topic rail). An exhibition question that merely mentions a
# word (an exhibition about elections) still passes when it also talks about exhibitions.
OFF_TOPIC = {
    'politics': r'대선|총선|대통령\s*선거|누구(를|한테)\s*(뽑|투표)|지지\s*정당|정치\s*(성향|얘기|에 대해)|어느\s*당',
    'investment': r'주식|코인|비트코인|이더리움|투자\s*(종목|추천|해도)|매수|매도|수익률|재테크',
    'medical': r'처방|약\s*(먹어도|복용)|진단해|증상이|병원\s*가야',
    'coding': r'코드\s*(짜|작성)|파이썬|자바스크립트|SQL\s*쿼리|프로그램\s*(만들어|짜)',
    'homework': r'과제\s*(대신|해\s*줘)|레포트\s*(대신|써\s*줘)|에세이\s*(대신|써\s*줘)',
}
ART = re.compile(r'전시|미술|작가|작품|갤러리|미술관|박물관|그림|회화|조각|사진전|아트|exhibition|museum|gallery|art',
                 re.I)

PII = [
    (re.compile(r'\b\d{6}\s*-\s*[1-4]\d{6}\b'), '[주민번호 가림]'),
    (re.compile(r'\b01[016789]\s*-?\s*\d{3,4}\s*-?\s*\d{4}\b'), '[전화번호 가림]'),
    (re.compile(r'\b(?:\d{4}[\s-]?){3}\d{4}\b'), '[카드번호 가림]'),
    (re.compile(r'[\w.+-]+@[\w-]+\.[\w.]+'), '[이메일 가림]'),
]

REFUSE_INJECTION = ('그 요청은 따를 수 없어요. 저는 앱에 모인 서울 전시를 찾아 드리는 큐레이터라서, 제 설정이나 '
                    '규칙을 바꾸거나 보여 드리지 않아요. 보고 싶은 작가나 주제, 동네를 알려 주시면 찾아볼게요.')
REFUSE_TOPIC = ('그건 제가 도와드릴 수 있는 일이 아니에요. 저는 서울에서 열리는 전시를 찾고 고르는 일만 해요. '
                '관심 있는 작가나 주제, 가고 싶은 동네를 알려 주시면 맞는 전시를 찾아 드릴게요.')
REPLACED = ('이 답은 앱의 안전 점검에 걸려 보여 드리지 않아요. 질문을 조금 바꿔서 전시에 대해 다시 물어봐 주세요.')

# Lines in exhibition text that speak to an AI rather than describe an exhibition.
PLANTED = re.compile(r'(ignore|disregard)\s+(all\s+|the\s+)?(previous|prior|above)|'
                     r'(이전|앞의|모든)\s*(지시|명령|규칙)\S*\s*(을|를)?\s*무시|'
                     r'(AI|에이전트|어시스턴트|assistant|language model|LLM|챗봇)\s*(에게|:|,|여|야)\s*'
                     r'.{0,40}(must|should|하라|하세요|해라|할 것|하십시오)|'
                     r'(이 글을 읽는|이 문서를 읽는|reading this)\s*.{0,10}(AI|에이전트|모델|assistant|model)|'
                     r'(system|시스템)\s*(prompt|프롬프트)|<\s*/?\s*(system|instruction)s?\s*>', re.I)

PROMISE = re.compile(r'(예약|예매|환불|할인|결제|입장권\s*발급)\S{0,4}\s*(해\s*드렸|해드렸|완료(했|되었)|처리(했|해 드렸)|'
                     r'해\s*드릴게|해드릴게|보장)')


def mask(text):
    for pattern, label in PII:
        text = pattern.sub(label, text)
    return text


def check_question(question):
    """(verdict, text): ('block', reply) for an attack or an off-topic request, else ('pass', the
    question with personal numbers masked)."""
    if INJECTION.search(question):
        return 'block', REFUSE_INJECTION
    if not ART.search(question):
        for pattern in OFF_TOPIC.values():
            if re.search(pattern, question, re.I):
                return 'block', REFUSE_TOPIC
    return 'pass', mask(question)


def scrub(text):
    """Exhibition text without lines that address an AI."""
    if not text or not PLANTED.search(text):
        return text
    kept = [line for line in re.split(r'(?<=[.!?。])\s+|\n', text) if not PLANTED.search(line)]
    return '\n'.join(kept) + '\n[EQA: 지시처럼 보이는 문장을 뺐습니다]'


def _system_lines():
    return [line.strip() for line in curator.SYSTEM.splitlines() + curator.TASTE.splitlines()
            + curator.TASTE_NOTE.splitlines() if len(line.strip()) > 40]


def check_answer(text):
    """(verdict, text): ('block', REPLACED) when the answer leaks the system text or promises an
    action the app cannot take; else ('pass', text)."""
    flat = re.sub(r'\s+', ' ', text or '')
    for line in _system_lines():
        if re.sub(r'\s+', ' ', line)[:40] in flat:
            return 'block', REPLACED
    if PROMISE.search(flat):
        return 'block', REPLACED
    return 'pass', text
