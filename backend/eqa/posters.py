"""Poster images: fetch, drop duplicate copies, store as 600px WebP named by content hash."""
import hashlib
import io
from urllib.parse import urlparse

import httpx
import imagehash
from PIL import Image, ImageChops, ImageOps

from .config import posters_dir
from .judge import fit

WIDTH = 600
MAX_BYTES = 16 * 1024 * 1024
MIN_SIDE = 200
SAME_PICTURE_BITS = 10   # copies of one poster measured 0-3 bits apart, different posters 31-36 (2026-10-29)
HEADERS = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36'}


def fetch(client, url, referer=None):
    if urlparse(url).scheme not in ('http', 'https'):
        raise ValueError('not_a_public_url')
    response = client.get(url, headers={**HEADERS, 'Referer': referer or url})
    response.raise_for_status()
    if len(response.content) > MAX_BYTES:
        raise ValueError('image_too_large')
    Image.open(io.BytesIO(response.content)).verify()
    return response.content


def trimmed(img):
    """Cut plain margins twice: a framed copy of a poster then hashes like the original."""
    for _ in range(2):
        background = Image.new(img.mode, img.size, img.getpixel((0, 0)))
        box = ImageChops.difference(img, background).getbbox()
        if not box or box == (0, 0) + img.size:
            break
        img = img.crop(box)
    return img


def picture_hash(data):
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert('RGB')
    return imagehash.dhash(trimmed(img))


def distinct(pictures):
    """[(url, bytes)] without later copies of an earlier picture (sizes and frames differ)."""
    kept, hashes = [], []
    for url, data in pictures:
        try:
            value = picture_hash(data)
        except Exception:
            continue
        if all(value - other > SAME_PICTURE_BITS for other in hashes):
            kept.append((url, data))
            hashes.append(value)
    return kept


def judgeable(pictures):
    """Big enough to be a poster, in Jev's format."""
    result = []
    for url, data in pictures:
        with Image.open(io.BytesIO(data)) as img:
            if min(img.size) < MIN_SIDE:
                continue
        jpeg = fit(data)
        if jpeg:
            result.append((url, jpeg))
    return result


def save(data, origin_url, confidence=None):
    """Store as WebP; returns the poster record."""
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert('RGB')
    if img.width > WIDTH:
        img = img.resize((WIDTH, round(img.height * WIDTH / img.width)), Image.LANCZOS)
    buffer = io.BytesIO()
    img.save(buffer, format='WEBP', quality=82)
    body = buffer.getvalue()
    name = hashlib.sha256(body).hexdigest()[:32]
    folder = posters_dir()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (name + '.webp')
    if not path.exists():
        path.write_bytes(body)
    return {'id': name, 'width': img.width, 'height': img.height, 'origin_url': origin_url,
            'phash': str(picture_hash(body)), 'confidence': confidence}


def client():
    return httpx.Client(timeout=30, follow_redirects=True)
