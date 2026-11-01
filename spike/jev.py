"""Jev poster judgment for the Phase 0 spike: one request, one 3-way choice per image."""
import base64
import io
import json
import os
from pathlib import Path

import httpx
from PIL import Image, ImageOps

ENDPOINT = 'https://openrouter.ai/api/alpha/decisions'
MODEL = 'typesafe/jev-1.14'
MIN_SIDE, MAX_SIDE = 280, 1568
MIN_AREA, MAX_AREA = 78_400, 2_458_624
MAX_BYTES = 8 * 1024 * 1024
POSTER = {'this': 'The poster artwork of this exhibition',
          'other': 'The poster of a different exhibition or event',
          'not_poster': 'Not a poster: an artwork photo, installation view, logo, banner or decoration'}
ADOPT = 0.6


def key():
    value = os.environ.get('OPENROUTER_API_KEY_B')
    if value:
        return value
    for line in (Path(__file__).resolve().parent.parent / '.env').read_text(encoding='utf-8').splitlines():
        name, _, rest = line.partition('=')
        if name.strip() == 'OPENROUTER_API_KEY_B':
            return rest.strip()
    raise RuntimeError('OPENROUTER_API_KEY_B not set')


def fit(raw):
    """JPEG inside Jev's window, or None when the image is too small to judge."""
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(raw)))
    img = img.convert('RGB')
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
    buf = io.BytesIO()
    img.save(buf, format='JPEG', quality=86)
    return buf.getvalue()


def download(client, url, referer):
    response = client.get(url, headers={'Referer': referer or url})
    response.raise_for_status()
    if len(response.content) > MAX_BYTES:
        raise ValueError('image_too_large')
    return response.content


def judge_posters(title, image_urls, page_url):
    """[{url, choice, p_this}] in page order, plus the adopted url (first p_this >= ADOPT)."""
    judged, questions = [], {}
    with httpx.Client(timeout=30, follow_redirects=True, headers={'User-Agent': 'Mozilla/5.0'}) as client:
        for i, url in enumerate(image_urls[:4]):
            try:
                data = fit(download(client, url, page_url))
            except Exception as exc:
                judged.append({'url': url, 'error': type(exc).__name__})
                continue
            if data is None:
                judged.append({'url': url, 'error': 'too_small'})
                continue
            part = {'type': 'image_url', 'image_url': {
                'url': 'data:image/jpeg;base64,' + base64.b64encode(data).decode('ascii')}}
            questions['image_%d' % i] = {
                'type': 'choice',
                'instructions': ['What is this image, for the exhibition titled "%s"?' % title, part],
                'criteria': POSTER}
            judged.append({'url': url, 'question': 'image_%d' % i})
        if not questions:
            return {'images': judged, 'adopted': None, 'cost_usd': 0}
        response = client.post(ENDPOINT, timeout=120, headers={'Authorization': 'Bearer ' + key()},
                               content=json.dumps({'model': MODEL, 'state': {'exhibition_title': title},
                                                   'questions': questions}))
        response.raise_for_status()
        raw = response.json()
    answers = raw.get('answers') or {}
    adopted = None
    for item in judged:
        answer = answers.get(item.pop('question', None)) or {}
        if not answer:
            continue
        item['choice'] = answer.get('choice')
        probabilities = answer.get('probabilities') or {}
        item['p_this'] = probabilities.get('this', answer.get('confidence') if item['choice'] == 'this' else 0)
        if adopted is None and (item['p_this'] or 0) >= ADOPT:
            adopted = item['url']
    return {'images': judged, 'adopted': adopted, 'cost_usd': (raw.get('usage') or {}).get('cost')}
