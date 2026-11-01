#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
neolook.com (네오룩 이미지올로기연구소) -- current + upcoming Seoul exhibitions.

  python extract.py list          -> JSON list, every current + upcoming Seoul exhibition
  python extract.py detail <url>  -> JSON object for one exhibition page

stdout: JSON only.  stderr: progress log.

The source is a server-rendered Phoenix (Elixir) site: there is no JSON/XHR
endpoint behind the listing.  /archives is one page that already splits rows
into "● upcoming solo/group" and "● current solo/group" by today's date, so no
month arithmetic is needed.  Each detail page /archives/<YYYYMMDD><a-d> carries
the address, and the address is the only place the region appears -- so `list`
reads one detail page per row (no separate region filter exists anywhere on the
site) and fills every field from that same response.
"""
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import httpx
from bs4 import BeautifulSoup

try:                                            # Windows hosts often ship without tzdata
    from zoneinfo import ZoneInfo
    KST = ZoneInfo("Asia/Seoul")
except Exception:                               # noqa: BLE001 - Korea has no DST, fixed +9 is exact
    KST = timezone(timedelta(hours=9), "KST")

BASE = "https://neolook.com"
LIST_URL = BASE + "/archives"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
HDRS = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
    "Referer": LIST_URL,
}

PAGE_RE = re.compile(r"/archives/\d{8}[a-z]?$")
# neolook writes "2026_1103 ▶ 2026_1122": year, then MMDD with no separator
DATE_RE = re.compile(r"(\d{4})_(\d{2})(\d{2})\s*▶\s*(?:(\d{4})_(\d{2})(\d{2}))?")
# a Korean address line begins with one of these region names
REGION_RE = re.compile(
    r"^(서울|부산|대구|인천|광주|대전|울산|세종|경기|강원|충북|충남|충전|전북|전남|경북|경남|제주)"
    r"(?:특별시|광역시|특별자치시|특별자치도|도|시)?\s")
SEOUL = "서울"
# titles that are not exhibitions: open calls, talks, workshops, symposiums
SKIP_TITLE = ("공모", "모집", "학술행사", "심포지엄", "포럼", "워크숍", "워크샵",
              "강연", "렉처", "아카데미")
MAX_WORKERS = 6
MAX_ROWS = 140          # safety cap for the fan-out
EMPTY = {"title": "", "page_url": "", "venue": "", "start_date": "", "end_date": "",
         "artists": [], "description": "", "poster_url": ""}


def log(*a):
    print(*a, file=sys.stderr)


def ws(s):
    return re.sub(r"[ \t\u00a0]+", " ", (s or "")).strip()


def abspath(src):
    src = (src or "").strip()
    if not src:
        return ""
    return src if src.startswith("http") else BASE + src


def parse_dates(text):
    """'2026_1103 ▶ 2026_1122 / 월요일 휴관' -> ('2026-11-03', '2026-11-22')."""
    m = DATE_RE.search(text or "")
    if not m:
        return "", ""
    y1, m1, d1, y2, m2, d2 = m.groups()
    start = "%s-%s-%s" % (y1, m1, d1)
    end = "%s-%s-%s" % (y2, m2, d2) if y2 else ""
    return start, end


def fetch(client, url):
    r = client.get(url, headers=HDRS, timeout=25)
    r.raise_for_status()
    r.encoding = "utf-8"
    return r.text


def listing_rows(html):
    """Rows of the '● upcoming …' and '● current …' sections, in page order."""
    soup = BeautifulSoup(html, "html.parser")
    section = ""
    rows, seen = [], set()
    for el in soup.find_all(["h2", "a"]):
        if el.name == "h2":
            section = el.get_text(" ", strip=True)
            continue
        if not ("upcoming" in section or "current" in section):
            continue
        href = str(el.get("href") or "")
        if not PAGE_RE.search(href) or href in seen:
            continue
        seen.add(href)
        lis = [ws(li.get_text(" ", strip=True)) for li in el.select("ul li")]
        img = el.find("img")
        thumb = ""
        if img is not None:
            thumb = abspath(img.get("data-src") or img.get("src") or "")
        rows.append({"href": href, "lis": lis, "thumb": thumb,
                     "start": "", "end": ""})
    for r in rows:
        for li in r["lis"]:
            if "▶" in li and not r["start"]:
                r["start"], r["end"] = parse_dates(li)
                break
    return rows


def region_of(lines):
    """First Korean address line decides the region ('서울시 성북구 …' -> 서울)."""
    for line in lines:
        m = REGION_RE.match(line)
        if m:
            return m.group(1)
    return ""


def clean_venue(line):
    v = re.sub(r"\s*(?:지하\s*)?\d+\s*층", "", line or "")
    v = re.sub(r"\s*B\d+\s*$", "", v)
    return ws(v)


def parse_detail(html, url):
    """One exhibition page -> contract object, large images in page order, region."""
    soup = BeautifulSoup(html, "html.parser")
    out = dict(EMPTY, page_url=url)
    doc = soup.select_one("div.document")
    if doc is None:
        og = soup.find("meta", property="og:title")
        out["title"] = ws(og.get("content") if og else "")
        return out, [], ""

    blocks = doc.find_all(recursive=False)
    head = blocks[0] if blocks else doc

    h1 = head.find("h1")
    if h1 is not None:
        out["title"] = ws(h1.get_text(" ", strip=True))
    if not out["title"]:
        og = soup.find("meta", property="og:title")
        out["title"] = ws(og.get("content") if og else "")

    # dates: the first "▶" line of the header block (the show's own period)
    for raw in head.get_text("\n").split("\n"):
        line = ws(raw)
        if "▶" in line or DATE_RE.search(line):
            start, end = parse_dates(line)
            if start:
                out["start_date"], out["end_date"] = start, end
                break

    addr = head.find("address") or soup.find("address")
    addr_lines = []
    if addr is not None:
        addr_lines = [ws(x) for x in addr.get_text("\n", strip=True).split("\n") if ws(x)]
    region = region_of(addr_lines)
    if addr_lines:
        out["venue"] = clean_venue(addr_lines[0])
    # artists: an explicit 전시작가 block, else the "○○展 / ENG / …" header line
    artists = []
    for tag in doc.find_all(["h5", "h2"]):
        lines = [ws(x) for x in tag.get_text("\n").split("\n") if ws(x)]
        if lines and lines[0].startswith("전시작가"):
            for line in lines[1:]:
                for tok in line.split("_"):
                    tok = ws(tok)
                    if tok:
                        artists.append(tok)
            break
    if not artists:
        for span in head.find_all("span"):
            t = ws(span.get_text(" ", strip=True))
            if "展" in t and "▶" not in t and "/" in t:
                name = ws(t.split("展")[0])
                if name and len(name) <= 40:
                    artists = [name]
                break
    out["artists"] = artists

    # description: the editorial paragraphs of the article body
    paras = []
    for p in doc.find_all("p"):
        if p.find_parent("dl") is not None:
            continue
        if "tag" in (p.get("class") or []):
            continue
        t = ws(p.get_text(" ", strip=True))
        if len(t) > 30 and t not in paras:
            paras.append(t)
    out["description"] = "\n".join(paras)

    og = soup.find("meta", property="og:image")
    if og is not None and og.get("content"):
        out["poster_url"] = str(og.get("content")).strip()

    # large images in page order, og:image first (the poster is normally the first)
    images = []
    if out["poster_url"]:
        images.append(out["poster_url"])
    for holder in (head, doc):
        for img in holder.find_all("img"):
            src = abspath(img.get("src") or "")
            if src and src not in images:
                images.append(src)
    return out, images, region


def catalogue_url(url):
    """A monthly archive URL (…/archives/202611) is still a valid source address,
    but the live listing always comes from /archives itself."""
    return LIST_URL


def listing(client):
    html = fetch(client, LIST_URL)
    rows = listing_rows(html)[:MAX_ROWS]
    log("listing: %d row(s) in the upcoming/current sections" % len(rows))
    today = datetime.now(KST).date().isoformat()

    def one(row):
        url = BASE + row["href"]
        try:
            page, _images, region = parse_detail(fetch(client, url), url)
        except Exception as e:                       # noqa: BLE001 - never kill the batch
            log("detail failed %s: %s" % (row["href"], e))
            page = dict(EMPTY, page_url=url)
            page["title"] = row["lis"][0] if row["lis"] else ""
            page["start_date"], page["end_date"] = row["start"], row["end"]
            region = row["lis"][-1] if row["lis"] else ""
        return row, page, region

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        results = list(pool.map(one, rows))

    out = []
    for row, page, region in results:
        # the street address on the detail page decides the region
        if not region:
            region = region_of([row["lis"][-1]] if row["lis"] else [])
        if region != SEOUL:
            continue
        title = page["title"] or (row["lis"][0] if row["lis"] else "")
        if any(k in title for k in SKIP_TITLE):
            continue
        if page["end_date"] and page["end_date"] < today:   # already over today in Seoul
            continue
        page["title"] = title
        # the long intro is left to detail mode: a re-check only needs the new shows' text
        page["description"] = ""
        if not page["venue"] and row["lis"]:
            # listing row ends with "@ 스페이스 성북 | SPACE SEONGBUK"
            page["venue"] = ws(row["lis"][-1].lstrip("@").split("|")[0])
        if not page["poster_url"]:
            page["poster_url"] = row["thumb"]
        out.append(page)
    log("listing: %d Seoul exhibition(s) current or upcoming" % len(out))
    return out


def main(argv):
    mode = (argv[1] if len(argv) > 1 else "list").strip().lower()
    t0 = time.time()
    with httpx.Client(follow_redirects=True, timeout=25) as client:
        if mode == "detail":
            if len(argv) < 3 or not argv[2].startswith("http"):
                log("usage: extract.py detail <page_url>")
                return 2
            url = argv[2].strip()
            try:
                out, _images, _region = parse_detail(fetch(client, url), url)
            except Exception as e:                   # noqa: BLE001
                log("detail failed %s: %s" % (url, e))
                out = dict(EMPTY, page_url=url)
            log("detail: %s" % (out["title"][:60] or url))
        elif mode == "list":
            out = listing(client)
        else:
            log("usage: extract.py list | extract.py detail <page_url>")
            return 2
    log("done in %.1fs" % (time.time() - t0))
    sys.stdout.write(json.dumps(out, ensure_ascii=False, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
