#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Extract all current + upcoming Seoul exhibitions from ARTBAVA (artbava.com).

No arguments, no browser. Prints a JSON list on stdout; logs go to stderr.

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
from concurrent.futures import ThreadPoolExecutor
from datetime import date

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
MAX_BACKOFF = 6.0  # seconds; the app allows 120 s total, so never stall on one row


def log(msg):
    try:
        print(msg, file=sys.stderr)
    except UnicodeEncodeError:
        print(msg.encode("ascii", "replace").decode("ascii"), file=sys.stderr)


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


def region_of(item: dict) -> str:
    base = item.get("gallery") or {}
    for tag in item.get("tags") or []:
        if tag in REGIONS:
            return tag
    addr = (base.get("address_kr") or base.get("address_en") or "").strip()
    for r in REGIONS:
        if addr.startswith(r) or addr[:8].find(r) >= 0:
            return r
    return ""


def category_of(item: dict) -> str:
    cat = item.get("exhibit_category")
    if isinstance(cat, dict):
        return (cat.get("title") or "").strip()
    return str(cat or "").strip()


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
    """Adaptive global throttle: widens the gap on 429, narrows it on success.

    The API tolerates a steady few requests per second but 429s any burst, and
    each 429 costs seconds of sleep — so the script paces itself instead of
    retrying hard.
    """

    def __init__(self, gap=0.55, gap_max=0.9):
        self.gap = gap
        self.gap_max = gap_max
        self.lock = threading.Lock()
        self.next_ok = 0.0
        self.streak = 0

    def wait(self):
        with self.lock:
            now = time.monotonic()
            if now < self.next_ok:
                sleep_for = self.next_ok - now
            else:
                sleep_for = 0.0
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
            if self.streak >= 15:
                self.gap = max(self.gap / 1.5, 0.55)
                self.streak = 0


PACER = Pacer()
START_TS = time.monotonic()
BUDGET = 100.0  # seconds; the app kills the run at 120 s, leave room to print


def past_deadline():
    return time.monotonic() - START_TS > BUDGET


def get_json(client: httpx.Client, url: str, params=None, label="request", tries=3):
    """GET with adaptive pacing + short bounded backoff on 429/5xx."""
    delay = 1.0
    for attempt in range(1, tries + 1):
        if past_deadline():
            log("%s -> skipped, time budget spent" % label)
            return None
        PACER.wait()
        try:
            r = client.get(url, params=params)
        except Exception as exc:  # noqa: BLE001
            log("%s network error (%s), retry %d" % (label, exc, attempt))
            time.sleep(min(delay, MAX_BACKOFF / 2))
            delay = min(delay * 2, MAX_BACKOFF)
            continue
        if r.status_code == 200:
            PACER.reward()
            return r.json()
        if r.status_code in (429, 500, 502, 503, 504):
            PACER.penalty()
            ra = (r.headers.get("Retry-After") or "").strip()
            wait = float(ra) if ra.isdigit() else delay
            wait = min(max(wait, 2.0), MAX_BACKOFF)
            log("%s -> HTTP %s, backoff %.1fs" % (label, r.status_code, wait))
            time.sleep(wait)
            delay = min(delay * 2, MAX_BACKOFF)
            continue
        raise httpx.HTTPStatusError(
            "%s -> HTTP %s" % (label, r.status_code), request=r.request, response=r
        )
    log("%s -> gave up after %d tries" % (label, tries))
    return None


def fetch_list(client: httpx.Client):
    items, page = [], 1
    while page <= 60:
        data = get_json(client, LIST_API, params={"page": page}, label="list p%d" % page)
        if not data:
            break
        items.extend(data.get("results") or [])
        if not data.get("next"):
            break
        page += 1
        time.sleep(0.2)
    log("list: %d items over %d page(s)" % (len(items), page))
    return items


def fetch_detail(client: httpx.Client, slug: str):
    url = DETAIL_API.format(slug=urllib.parse.quote(slug, safe=""))
    return get_json(client, url, label="detail " + slug)


def main():
    today = date.today().isoformat()
    with httpx.Client(headers=HEADERS, timeout=25.0, follow_redirects=True) as client:
        listed = fetch_list(client)

        keep = []
        for it in listed:
            if category_of(it) in SKIP_CATEGORIES:
                continue
            if set(it.get("tags") or []) & SKIP_GENRES:
                continue
            end = norm_date(it.get("end_date"))
            if end and end < today:  # already over
                continue
            if region_of(it) != TARGET_REGION:
                continue
            keep.append(it)
        log("candidates: %d (%s, current/upcoming, exhibition)" % (len(keep), TARGET_REGION))

        results = {}
        todo = [s for s in (it.get("slug") or "" for it in keep) if s]

        def work(slug):
            return slug, fetch_detail(client, slug)

        # The Pacer enforces a single global request gap, so a couple of workers
        # only overlap network latency (~1.8 req/s overall, under the API's
        # ~120 req/min cap). More workers do not raise throughput, they 429.
        with ThreadPoolExecutor(max_workers=2) as pool:
            for i, (slug, detail) in enumerate(pool.map(work, todo), 1):
                results[slug] = detail
                if i % 25 == 0:
                    log("details: %d/%d" % (i, len(todo)))

        missing = [s for s in todo if results.get(s) is None]
        if missing:
            log("retrying %d missing detail(s)" % len(missing))
            for s in missing:
                time.sleep(1.0)
                results[s] = fetch_detail(client, s)

        rows = []
        for it in keep:
            slug = it.get("slug") or ""
            d = results.get(slug) or {}
            text = clean_text(d.get("description") or "")
            imgs = [x for x in (d.get("images") or []) if isinstance(x, dict) and x.get("image")]
            poster = d.get("image") or it.get("image") or (imgs[0]["image"] if imgs else "")
            gallery = d.get("gallery") or it.get("gallery") or {}
            rows.append({
                "title": (d.get("name") or it.get("name") or "").strip(),
                "page_url": SITE + "/exhibits/" + urllib.parse.quote(slug, safe=""),
                "venue": (gallery.get("name_kr") or gallery.get("name_en") or "").strip(),
                "start_date": norm_date(d.get("start_date") or it.get("start_date")),
                "end_date": norm_date(d.get("end_date") or it.get("end_date")),
                "artists": parse_artists(d, text),
                "description": text,
                "poster_url": poster or "",
            })

    rows = [r for r in rows if r["title"] and r["page_url"]]
    log("extracted: %d exhibition(s)" % len(rows))
    payload = json.dumps(rows, ensure_ascii=False)
    # The app may run us under a non-UTF-8 console (cp949 on Korean Windows):
    # write UTF-8 bytes straight to the buffer so nothing is lost or crashes.
    buf = getattr(sys.stdout, "buffer", None)
    if buf is not None:
        sys.stdout.flush()
        buf.write(payload.encode("utf-8"))
        buf.write(b"\n")
        buf.flush()
    else:  # pragma: no cover - fallback for wrapped stdout
        sys.stdout.write(payload + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
