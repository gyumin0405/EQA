"""Jev (TypeSafe) typed decisions through OpenRouter: the app's only judgment layer (D4).

Hermes reaches these through MCP; the fast path calls them directly. Jev never saves, approves
or merges anything: callers read the choice and probability and apply the rules.
"""
import base64
import io
import json

import httpx
from PIL import Image, ImageOps

from .config import secret

ENDPOINT = 'https://openrouter.ai/api/alpha/decisions'
MODEL = 'typesafe/jev-1.14'
MIN_SIDE, MAX_SIDE = 280, 1568
MIN_AREA, MAX_AREA = 78_400, 2_458_624
POSTER = {'this': 'The poster artwork of this exhibition',
          'other': 'The poster of a different exhibition or event',
          'not_poster': 'Not a poster: an artwork photo, installation view, logo, banner or decoration'}
ADOPT_POSTER = 0.6       # first image in page order at or above this (2026-10-29)
SAME = {'same': 'The same exhibition, written differently', 'different': 'Two different exhibitions'}
MERGE_SAME = 0.8         # 2026-09-24
KIND = {'exhibition': 'An art exhibition',
        'other': 'Something else: a performance, screening, lecture, workshop, open call or magazine'}
SKIP_OTHER = 0.8         # 2026-09-24
REGION = {'seoul': 'Held in Seoul, South Korea',
          'outside': 'Held outside Seoul: another Korean city or province, or abroad',
          'unknown': 'The text does not say where it is held'}
SKIP_OUTSIDE = 0.7       # 2026-09-23
KNOWN_SEOUL = 0.2        # at or below, the venue is kept as in Seoul and not asked again (2026-11-01)


class Judge:
    def __init__(self, key=None, client=None):
        self.key = key or secret('OPENROUTER_API_KEY_B')
        self.client = client or httpx.Client(timeout=120)
        self.spent_usd = 0.0

    def decide(self, state, questions):
        """{name: {choice, probabilities}} for each question; raises on transport failure."""
        if not self.key:
            raise RuntimeError('OPENROUTER_API_KEY_B not set')
        response = self.client.post(ENDPOINT, headers={'Authorization': 'Bearer ' + self.key},
                                    content=json.dumps({'model': MODEL, 'state': state, 'questions': questions}))
        response.raise_for_status()
        raw = response.json()
        self.spent_usd += float((raw.get('usage') or {}).get('cost') or 0)
        return raw.get('answers') or {}

    def posters(self, title, images):
        """images: [(url, jpeg bytes)] in page order. [{url, choice, p_this}] and the adopted url."""
        questions = {}
        for i, (_, data) in enumerate(images[:4]):
            questions['image_%d' % i] = {
                'type': 'choice', 'criteria': POSTER,
                'instructions': ['What is this image, for the exhibition titled "%s"?' % title, image_part(data)]}
        if not questions:
            return [], None
        answers = self.decide({'exhibition_title': title}, questions)
        judged, adopted = [], None
        for i, (url, _) in enumerate(images[:4]):
            answer = answers.get('image_%d' % i) or {}
            p_this = probability(answer, 'this')
            judged.append({'url': url, 'choice': answer.get('choice'), 'p_this': p_this})
            if adopted is None and p_this >= ADOPT_POSTER:
                adopted = url
        return judged, adopted

    def same_exhibition(self, a, b):
        """Probability that two readings are one exhibition."""
        fields = lambda x: {k: x.get(k) for k in ('title', 'venue', 'start_date', 'end_date', 'artists')} | {
            'description': (x.get('description') or '')[:1200]}
        answers = self.decide({'first': fields(a), 'second': fields(b)}, {'same': {
            'type': 'choice', 'criteria': SAME,
            'instructions': 'Are `first` and `second` the same exhibition at the same place?'}})
        return probability(answers.get('same') or {}, 'same')

    def is_other_than_exhibition(self, item):
        """Probability that a page describes something other than an exhibition."""
        answers = self.decide({'title': item.get('title'), 'text': (item.get('description') or '')[:3000]}, {'kind': {
            'type': 'choice', 'criteria': KIND, 'instructions': 'What does this page announce?'}})
        return probability(answers.get('kind') or {}, 'other')

    def outside_seoul(self, item):
        """Probability that the exhibition is held outside Seoul."""
        answers = self.decide({k: item.get(k) for k in ('title', 'venue', 'address')} | {
            'text': (item.get('description') or '')[:1500]}, {'region': {
                'type': 'choice', 'criteria': REGION, 'instructions': 'Where is this exhibition held?'}})
        return probability(answers.get('region') or {}, 'outside')


def probability(answer, option):
    probabilities = answer.get('probabilities') or {}
    if option in probabilities:
        return float(probabilities[option])
    return float(answer.get('confidence') or 0) if answer.get('choice') == option else 0.0


def fit(raw):
    """JPEG inside Jev's image window, or None when the image is too small to judge."""
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(raw))).convert('RGB')
    w, h = img.size
    if min(w, h) < 120:
        return None
    scale = min(1.0, MAX_SIDE / max(w, h))
    if w * h * scale * scale > MAX_AREA:
        scale *= (MAX_AREA / (w * h * scale * scale)) ** 0.5
    scale = max(scale, MIN_SIDE / min(w, h), (MIN_AREA / (w * h)) ** 0.5)
    size = (min(MAX_SIDE, max(MIN_SIDE, round(w * scale))), min(MAX_SIDE, max(MIN_SIDE, round(h * scale))))
    if size != img.size:
        img = img.resize(size, Image.LANCZOS)
    buffer = io.BytesIO()
    img.save(buffer, format='JPEG', quality=86)
    return buffer.getvalue()


def image_part(data):
    return {'type': 'image_url', 'image_url': {'url': 'data:image/jpeg;base64,' + base64.b64encode(data).decode('ascii')}}
