#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Extract current + upcoming Seoul exhibitions from ARTBAVA (artbava.com).

No browser. Two modes, per the venue-skill-author contract:

    python extract.py list            -> JSON list, every current/upcoming Seoul exhibition
    python extract.py detail <url>    -> JSON object for one exhibition page

`list` is cheap: 11 listing pages, no detail requests, ~8 s. The listing already
carries title, page_url, venue, dates and poster, so only `detail` fetches the
intro text.

Data source (discovered in the RSC flight payload of https://www.artbava.com/exhibits):
  list   GET https://api.artbava.com/api/exhibits/?page=N     (20 per page, count/next)
  detail GET https://api.artbava.com/api/exhibits/<slug>/     (slug = URL path segment)
"""
import html
import json
import re
import sys
import threading
import time
import urllib.parse
from datetime import date, datetime

import httpx

LIST_API = "https://api.artbava.com/api/exhibits/"
DETAIL_API = "https://api.artbava.com/api/exhibits/{slug}/"
SITE = "https://www.artbava.com"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.8",
    "Referer": "https://www.artbava.com/exhibits",
}

# Category titles that are not exhibitions (open call, event, festival, screening, fair).
SKIP_CATEGORIES = {"공모", "문화행사", "페스티벌", "스크리닝", "아트페어", "교육"}
# Genre tags that turn a listing into a non-exhibition event.
SKIP_GENRES = {"퍼포먼스", "영화", "교육", "강연", "워크숍"}
REGIONS = {
    "서울", "경기", "인천", "부산", "대구", "광주", "대전", "울산", "세종",
    "강원", "충북", "충남", "전북", "전남", "경북", "경남", "제주",
}
TARGET_REGION = "서울"
MAX_BACKOFF = 5.0

FIELD_COUNT = 8  # title, page_url, venue, start_date, end_date, artists, description, poster_url (address is extra)

START_TS = time.monotonic()


def log(msg):
    try:
        print(msg, file=sys.stderr)
    except UnicodeEncodeError:
        print(msg.encode("ascii", "replace").decode("ascii"), file=sys.stderr)


def emit(payload):
    """Write the JSON on stdout as UTF-8 bytes, whatever the console encoding is."""
    text = json.dumps(payload, ensure_ascii=False)
    buf = getattr(sys.stdout, "buffer", None)
    if buf is not None:
        sys.stdout.flush()
        buf.write(text.encode("utf-8"))
        buf.write(b"\n")
        buf.flush()
    else:  # pragma: no cover - wrapped stdout
        sys.stdout.write(text + "\n")
        sys.stdout.flush()


def today_seoul() -> str:
    """Today in Seoul as YYYY-MM-DD.

    A hosted runner's clock can sit in UTC; the artbava listing is Korean, so
    the date cut-off must be Korean too, otherwise shows that ended today
    disappear for nine hours of the day.
    """
    try:
        from zoneinfo import ZoneInfo

        return datetime.now(ZoneInfo("Asia/Seoul")).date().isoformat()
    except Exception:  # noqa: BLE001 - no tzdata: fall back to the local date
        return date.today().isoformat()


def clean_text(fragment: str) -> str:
    """HTML fragment -> plain text, paragraph breaks preserved."""
    if not fragment:
        return ""
    txt = re.sub(r"(?i)<br\s*/?>", "\n", fragment)
    txt = re.sub(r"(?i)</p\s*>", "\n\n", txt)
    txt = re.sub(r"(?i)</div\s*>", "\n\n", txt)
    txt = re.sub(r"(?s)<[^>]+>", "", txt)
    txt = html.unescape(txt).replace("\xa0", " ").replace("\r", "")
    txt = re.sub(r"[ \t]+\n", "\n", txt)
    txt = re.sub(r"\n{3,}", "\n\n", txt)
    return txt.strip()


def norm_date(value: str) -> str:
    """'2026-11-06' / '2026.11.06' / '2026. 11. 6.' -> '2026-11-06' ('' when unknown)."""
    if not value:
        return ""
    m = re.search(r"(\d{4})\D{1,3}(\d{1,2})\D{1,3}(\d{1,2})", str(value))
    if not m:
        return ""
    y, mo, d = (int(x) for x in m.groups())
    return "%04d-%02d-%02d" % (y, mo, d)


def category_of(item: dict) -> str:
    cat = item.get("exhibit_category")
    if isinstance(cat, dict):
        return (cat.get("title") or "").strip()
    return str(cat or "").strip()


def region_of(item: dict) -> str:
    base = item.get("gallery") or {}
    for tag in item.get("tags") or []:
        if tag in REGIONS:
            return tag
    addr = (base.get("address_kr") or base.get("address_en") or "").strip()
    for r in REGIONS:
        if addr.startswith(r) or r in addr[:8]:
            return r
    return ""


def page_url_of(slug: str) -> str:
    return SITE + "/exhibits/" + urllib.parse.quote(slug, safe="")


def slug_from_url(url: str) -> str:
    """The last path segment of an exhibition page URL, percent-encoded or plain."""
    path = urllib.parse.urlsplit(url.strip()).path.rstrip("/")
    slug = path.rsplit("/", 1)[-1]
    return urllib.parse.unquote(slug).strip()


def parse_artists(detail: dict, text: str):
    """artists[] is nearly always empty; recover names from the description block."""
    out = []
    for a in detail.get("artists") or []:
        if isinstance(a, dict):
            a = a.get("name") or a.get("name_kr") or ""
        a = str(a).strip()
        if a:
            out.append(a)
    lines = [ln.strip() for ln in text.split("\n")]
    for i, line in enumerate(lines):
        if not re.match(r"^참여\s*작가|^작가\s*[:：]", line):
            continue
        rest = re.sub(r"^(참여\s*작가|작가)\s*[:：]?\s*", "", line).strip()
        chunk = [rest] if rest else []
        j = i + 1
        # contributor blocks sometimes put names on the following lines
        while j < len(lines) and len(chunk) < 40:
            nxt = lines[j]
            if not nxt or ":" in nxt or nxt.startswith(("*", "출처", "주최", "후원")):
                break
            chunk.append(nxt)
            j += 1
        for block in chunk:
            if len(block) > 300:
                continue
            parts = [p.strip() for p in re.split(r"[,、]", block) if p.strip()]
            if parts and all(len(p) < 40 for p in parts):
                for p in parts:
                    if p not in out:
                        out.append(p)
    seen, dedup = set(), []
    for a in out:
        if a and a not in seen:
            seen.add(a)
            dedup.append(a)
    return dedup


class Pacer:
    """Adaptive global throttle: widens the gap on 429, narrows it on success."""

    def __init__(self, gap=0.45, gap_max=1.5):
        self.gap = gap
        self.gap_max = gap_max
        self.lock = threading.Lock()
        self.next_ok = 0.0
        self.streak = 0

    def wait(self):
        with self.lock:
            now = time.monotonic()
            sleep_for = max(0.0, self.next_ok - now)
            self.next_ok = max(now, self.next_ok) + self.gap
        if sleep_for:
            time.sleep(sleep_for)

    def penalty(self):
        with self.lock:
            self.gap = min(self.gap * 1.5, self.gap_max)
            self.streak = 0
            self.next_ok = time.monotonic() + self.gap

    def reward(self):
        with self.lock:
            self.streak += 1
            if self.streak >= 10:
                self.gap = max(self.gap / 1.5, 0.45)
                self.streak = 0


PACER = Pacer()


def get_json(client: httpx.Client, url: str, params=None, label="request", budget=100.0, tries=4):
    """GET with pacing + bounded backoff. Returns (data, error).

    Never raises on 4xx/5xx: the caller decides what a missing page means.
    """
    delay = 1.0
    last = "no attempt"
    for attempt in range(1, tries + 1):
        if time.monotonic() - START_TS > budget:
            return None, "%s skipped: time budget spent" % label
        PACER.wait()
        try:
            r = client.get(url, params=params)
        except Exception as exc:  # noqa: BLE001
            last = "network error %s" % exc
            log("%s -> %s, retry %d" % (label, last, attempt))
            time.sleep(min(delay, MAX_BACKOFF))
            delay = min(delay * 2, MAX_BACKOFF)
            continue
        if r.status_code == 200:
            PACER.reward()
            try:
                return r.json(), ""
            except ValueError:
                return None, "%s returned non-JSON" % label
        last = "HTTP %s" % r.status_code
        if r.status_code in (429, 500, 502, 503, 504):
            PACER.penalty()
            ra = (r.headers.get("Retry-After") or "").strip()
            wait = float(ra) if ra.isdigit() else delay
            wait = min(max(wait, 2.0), MAX_BACKOFF)
            log("%s -> %s, backoff %.1fs" % (label, last, wait))
            time.sleep(wait)
            delay = min(delay * 2, MAX_BACKOFF)
            continue
        return None, "%s: %s" % (label, last)
    return None, "%s: gave up (%s)" % (label, last)


def fetch_listing(client: httpx.Client):
    """One pass over the listing endpoint; 11 pages of 20. No detail requests."""
    items, page, errors = [], 1, []
    while page <= 60:
        data, err = get_json(client, LIST_API, params={"page": page}, label="list p%d" % page)
        if data is None:
            errors.append(err)
            break
        items.extend(data.get("results") or [])
        if not data.get("next"):
            break
        page += 1
    log("listing: %d rows over %d page(s)" % (len(items), page))
    return items, errors


def wanted(item: dict, today: str) -> bool:
    """Current or upcoming, an exhibition (not a fair/event/open call), and in Seoul."""
    if category_of(item) in SKIP_CATEGORIES:
        return False
    if set(item.get("tags") or []) & SKIP_GENRES:
        return False
    end = norm_date(item.get("end_date"))
    if end and end < today:
        return False
    return region_of(item) == TARGET_REGION


def row_from_listing(item: dict) -> dict:
    """Everything the listing row already carries; description needs the detail call."""
    slug = item.get("slug") or ""
    gallery = item.get("gallery") or {}
    return {
        "title": (item.get("name") or "").strip(),
        "page_url": page_url_of(slug) if slug else "",
        "venue": (gallery.get("name_kr") or gallery.get("name_en") or "").strip(),
        "start_date": norm_date(item.get("start_date")),
        "end_date": norm_date(item.get("end_date")),
        "artists": [],
        "description": "",
        "poster_url": item.get("image") or "",
        "address": (gallery.get("address_kr") or "").strip(),
    }


def row_from_detail(detail: dict, fallback: dict) -> dict:
    """Full record for one exhibition. `fallback` is the listing row (may be {})."""
    text = clean_text(detail.get("description") or "")
    gallery = detail.get("gallery") or fallback.get("gallery") or {}
    imgs = [x for x in (detail.get("images") or []) if isinstance(x, dict) and x.get("image")]
    poster = detail.get("image") or fallback.get("image") or (imgs[0]["image"] if imgs else "")
    slug = detail.get("slug") or fallback.get("slug") or ""
    return {
        "title": (detail.get("name") or fallback.get("name") or "").strip(),
        "page_url": page_url_of(slug) if slug else (fallback.get("page_url") or ""),
        "venue": (gallery.get("name_kr") or gallery.get("name_en") or "").strip(),
        "start_date": norm_date(detail.get("start_date") or fallback.get("start_date")),
        "end_date": norm_date(detail.get("end_date") or fallback.get("end_date")),
        "artists": parse_artists(detail, text),
        "description": text,
        "poster_url": poster or "",
        "address": (gallery.get("address_kr") or "").strip(),
    }


def mode_list(client: httpx.Client) -> int:
    today = today_seoul()
    items, errors = fetch_listing(client)
    if not items:
        log("listing came back empty: %s" % "; ".join(errors) or "unknown reason")
        return 1
    rows = [row_from_listing(it) for it in items if wanted(it, today)]
    rows = [r for r in rows if r["title"] and r["page_url"]]
    log("kept %d of %d rows (%s, current/upcoming, exhibition)" % (len(rows), len(items), TARGET_REGION))
    emit(rows)
    return 0


def mode_detail(client: httpx.Client, page_url: str) -> int:
    slug = slug_from_url(page_url)
    if not slug:
        log("detail: no slug in %r" % page_url)
        return 2
    data, err = get_json(
        client, DETAIL_API.format(slug=urllib.parse.quote(slug, safe="")), label="detail " + slug, budget=50.0
    )
    if data is None:
        log("detail %s -> %s" % (slug, err))
        return 1
    emit(row_from_detail(data, {}))
    return 0


def main(argv) -> int:
    mode = (argv[1].strip().lower() if len(argv) > 1 else "")
    with httpx.Client(headers=HEADERS, timeout=25.0, follow_redirects=True) as client:
        if mode == "list":
            return mode_list(client)
        if mode == "detail":
            if len(argv) < 3 or not argv[2].strip():
                log("usage: extract.py detail <page_url>")
                return 2
            return mode_detail(client, argv[2].strip())
    log("usage: extract.py list | extract.py detail <page_url>")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
