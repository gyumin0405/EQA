#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
korean.visitseoul.net (서울 공식 관광정보, 전시&공연·한류) -- current + upcoming exhibitions.

  python extract.py list          -> JSON list, every current + upcoming exhibition
  python extract.py detail <url>  -> JSON object for one exhibition page

stdout: JSON only.  stderr: progress log.

How the source is built
-----------------------
The listing is server-rendered HTML at /exhibition (the portal's own
전시&공연·한류 menu, 8 rows per page):

    /exhibition?curPage=N                -> 진행중  (N = 1..4 today)
    /exhibition?srchSchdul=U&curPage=N   -> 진행예정 (N = 1..2 today)

Every row is already a link to the show's own detail page and carries title,
dates ("2026.10.15 ~ 2026.11.29") and a thumbnail, so `list` never opens a
detail page.  The venue is not in the HTML row, so one small JSON call per
involved date fills it:

    GET /comm/api/eventListDay/ko/<YYYYMMDD>/exhibitions
    -> {"eventList": [{cid, postSj, postUri, schdulInfoBgnde,
                       schdulInfoEndde, sumry, cmmnPlace, thumbUrl, ...}]}

That API answers for a single day and returns every show overlapping it, so
`list` asks once for today (all current shows) plus once per distinct upcoming
start date -- about a dozen tiny requests, no detail pages.

VisitSeoul is the Seoul tourism portal and every entry is in Seoul (the street
address on each detail page, the only 주소 field anywhere, is always 서울 ...),
so the region filter is the source itself.  The menu lumps exhibitions
together with performing arts, so `list` drops rows whose title or venue marks
a stage production.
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

BASE = "https://korean.visitseoul.net"
LIST_PATH = "/exhibition"
DAY_API = BASE + "/comm/api/eventListDay/ko/%s/exhibitions"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
HEADERS = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
    "Referer": BASE + "/",
}

MAX_PAGES = 12          # safety cap; the real listing is 4 + 2 pages of 8 today
MAX_DAYS = 14           # safety cap on the venue API fan-out
PAGE_RE = re.compile(r"^/exhibition/[^/]+/[A-Za-z0-9]+$")
DATE_RE = re.compile(r"(\d{4})[.\-](\d{2})[.\-](\d{2})\s*~\s*(\d{4})[.\-](\d{2})[.\-](\d{2})")
ONE_DATE_RE = re.compile(r"(\d{4})[.\-](\d{2})[.\-](\d{2})")
# rows that are not exhibitions: open calls, docent programmes, talks, workshops
SKIP_TITLE = ("공모", "모집", "워크숍", "워크샵", "강연", "해설", "아카데미",
              "심포지엄", "포럼", "설명회", "클래스")
# the menu also lists stage productions; these words mark them
PERF_TITLE = ("공연", "연극", "뮤지컬", "무용", "발레", "오페라", "콘서트",
              "음악회", "리사이틀", "심포니", "오케스트라", "국악", "판소리",
              "안무", "창작극", "앙상블", "연주회", "넌버벌", "퍼레이드")
PERF_VENUE = ("극장", "아트홀", "콘서트홀", "공연장", "씨어터", "국악당", "소극장")
EMPTY = {"title": "", "page_url": "", "venue": "", "start_date": "", "end_date": "",
         "artists": [], "description": "", "poster_url": ""}


def log(*a):
    print(*a, file=sys.stderr)


def ws(s):
    return re.sub(r"[ \t\r\n\u00a0]+", " ", (s or "")).strip()


def abspath(src):
    src = (src or "").strip()
    if not src:
        return ""
    if src.startswith("//"):
        return "https:" + src
    if src.startswith("/"):
        return BASE + src
    return src


def parse_dates(text):
    """'2026.10.15 ~ 2026.11.29' -> ('2026-10-15', '2026-11-29')."""
    m = DATE_RE.search(text or "")
    if m:
        return "%s-%s-%s" % m.group(1, 2, 3), "%s-%s-%s" % m.group(4, 5, 6)
    m = ONE_DATE_RE.search(text or "")
    if m:
        return "%s-%s-%s" % m.group(1, 2, 3), ""
    return "", ""


def fetch_html(client, params):
    r = client.get(BASE + LIST_PATH, params=params, headers=HEADERS, timeout=25)
    r.raise_for_status()
    r.encoding = "utf-8"
    return r.text


def max_page(soup):
    pages = []
    for a in soup.select("div.paging-lst a"):
        m = re.search(r"[?&]curPage=(\d+)", a.get("href") or "")
        if m:
            pages.append(int(m.group(1)))
        elif a.get_text(strip=True).isdigit():
            pages.append(int(a.get_text(strip=True)))
    return max(pages) if pages else 1


def listing_rows(soup):
    """One row per <li class="item"> of ul.article-list, in page order."""
    rows = []
    for li in soup.select("ul.article-list li.item"):
        a = li.find("a", href=True)
        if a is None:
            continue
        href = abspath(a.get("href"))
        path = href[len(BASE):] if href.startswith(BASE) else href
        if not PAGE_RE.match(path):     # /events/... rows are festivals, sports, fairs
            continue
        title = li.select_one("span.title")
        date = li.select_one("span.text-dot-d")
        img = li.select_one("div.thumb img")
        rows.append({
            "cid": path.rsplit("/", 1)[-1],
            "title": ws(title.get_text(" ", strip=True)) if title else "",
            "page_url": BASE + path,
            "dates": ws(date.get_text(" ", strip=True)) if date else "",
            "thumb": abspath(img.get("src") if img is not None else ""),
        })
    return rows


def day_map(client, days):
    """{cid: {venue, start, end}} from the per-day JSON API."""
    out = {}

    def one(day):
        try:
            r = client.get(DAY_API % day.replace("-", ""), headers=HEADERS, timeout=20)
            r.raise_for_status()
            return day, r.json().get("eventList") or []
        except Exception as e:                       # noqa: BLE001 - never kill the batch
            log("day api failed %s: %s" % (day, e))
            return day, []

    with ThreadPoolExecutor(max_workers=6) as pool:
        for day, items in pool.map(one, days[:MAX_DAYS]):
            log("api: %s -> %d row(s)" % (day, len(items)))
            for it in items:
                cid = it.get("cid") or ""
                if cid and cid not in out:
                    out[cid] = {
                        "venue": ws(it.get("cmmnPlace")),
                        "start": (it.get("schdulInfoBgnde") or "").strip(),
                        "end": (it.get("schdulInfoEndde") or "").strip(),
                    }
    return out


def detail_fields(soup):
    """The dl rows of the detail box: 행사 기간 / 장소 / 주소 / 이용시간 ..."""
    out = {}
    for dl in soup.select("div.detial-cont-element dl"):
        dt, dd = dl.find("dt"), dl.find("dd")
        if dt is None or dd is None:
            continue
        key = ws(dt.get_text(" ", strip=True))
        if key and key not in out:
            out[key] = ws(dd.get_text(" ", strip=True))
    return out


def parse_detail(html, url):
    soup = BeautifulSoup(html, "html.parser")
    out = dict(EMPTY, page_url=url)

    h2 = soup.select_one("div.infor-title h2")
    if h2 is not None:
        out["title"] = ws(h2.get_text(" ", strip=True))
    if not out["title"]:
        og = soup.find("meta", property="og:title")
        out["title"] = ws(og.get("content") if og else "").split("|")[0]

    info = detail_fields(soup)
    out["start_date"], out["end_date"] = parse_dates(info.get("행사 기간", ""))
    out["venue"] = info.get("장소", "")

    # the intro, verbatim: the <p> blocks of the article body div.text-area
    paras, seen = [], set()
    ta = soup.select_one("div.text-area")
    if ta is not None:
        for junk in ta.find_all(["script", "style", "input", "button"]):
            junk.decompose()
        for p in ta.find_all("p") or [ta]:
            t = ws(p.get_text("\n", strip=True))
            if t and t not in seen:
                seen.add(t)
                paras.append(t)
    out["description"] = "\n".join(paras)

    og = soup.find("meta", property="og:image")
    if og is not None and og.get("content"):
        out["poster_url"] = abspath(og.get("content"))
    return out


def is_stage_show(title, venue):
    if any(k in (title or "") for k in PERF_TITLE):
        return True
    return any(k in (venue or "") for k in PERF_VENUE)


def listing(client):
    soup = BeautifulSoup(fetch_html(client, {"curPage": 1}), "html.parser")
    current_pages = min(max_page(soup), MAX_PAGES)
    up_soup = BeautifulSoup(fetch_html(client, {"srchSchdul": "U", "curPage": 1}), "html.parser")
    upcoming_pages = min(max_page(up_soup), MAX_PAGES)

    jobs = [({"curPage": 1}, soup)]
    jobs += [({"curPage": n}, None) for n in range(2, current_pages + 1)]
    jobs += [({"srchSchdul": "U", "curPage": 1}, up_soup)]
    jobs += [({"srchSchdul": "U", "curPage": n}, None) for n in range(2, upcoming_pages + 1)]

    rows, seen = [], set()
    for params, prepared in jobs:
        sp = prepared or BeautifulSoup(fetch_html(client, params), "html.parser")
        batch = listing_rows(sp)
        log("listing: %s page %s -> %d row(s)"
            % ("upcoming" if "srchSchdul" in params else "current", params.get("curPage"), len(batch)))
        for row in batch:
            if row["page_url"] in seen:
                continue
            seen.add(row["page_url"])
            rows.append(row)

    today = datetime.now(KST).date().isoformat()
    days = [today]
    for row in rows:
        start, _end = parse_dates(row["dates"])
        if start and start > today and start not in days:
            days.append(start)
    venues = day_map(client, days)

    out = []
    for row in rows:
        title = row["title"]
        if not title or any(k in title for k in SKIP_TITLE):
            continue
        start, end = parse_dates(row["dates"])
        meta = venues.get(row["cid"]) or {}
        start = start or meta.get("start", "")
        end = end or meta.get("end", "")
        if end and end < today:            # already over today in Seoul
            continue
        venue = meta.get("venue", "")
        if is_stage_show(title, venue):
            log("skip stage show: %s @ %s" % (title[:40], venue[:30]))
            continue
        item = dict(EMPTY)
        item.update({
            "title": title,
            "page_url": row["page_url"],
            "venue": venue,
            "start_date": start,
            "end_date": end,
            "poster_url": row["thumb"],
        })
        out.append(item)
    log("listing: %d exhibition(s) current or upcoming" % len(out))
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
                r = client.get(url, headers=HEADERS, timeout=25)
                r.raise_for_status()
                r.encoding = "utf-8"
                out = parse_detail(r.text, url)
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
