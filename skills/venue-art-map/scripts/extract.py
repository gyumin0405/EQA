#!/usr/bin/env python3
"""ARTMAP (art-map.co.kr) — current + upcoming Seoul exhibitions.

    python extract.py list
    python extract.py detail <page_url>

Stdout is JSON only; logs go to stderr.
"""

import html as H
import json
import re
import sys
import time
from datetime import datetime, timedelta, timezone

import httpx
from bs4 import BeautifulSoup

BASE = "https://art-map.co.kr"
LISTING = BASE + "/exhibition/new_list.php?type=ing"
XHR = BASE + "/data/new_exhibition.php"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.8",
    "Referer": LISTING,
    "X-Requested-With": "XMLHttpRequest",
}

KST = timezone(timedelta(hours=9))
SEOUL = "서울"
REGIONS = {
    "서울", "경기", "인천", "대전", "대구", "부산", "울산",
    "경남", "경북", "광주", "전라", "전북", "전남", "충북",
    "충남", "충청", "세종", "제주", "강원",
}

# One listing card inside the XHR fragment (note: single-quoted attributes).
ITEM_RE = re.compile(
    r"view\.php\?idx=(\d+)'.*?<img[^>]*?src='([^']+)'.*?"
    r"<span id='ttl_\d+'>(.*?)</span>\s*<br\s*/?>\s*"
    r"<span>(.*?)</span>\s*<br\s*/?>\s*<span>(.*?)</span>",
    re.S,
)
DATE_RE = re.compile(r"(\d{4})[.\-/](\d{2})[.\-/](\d{2})")


def log(*a):
    print(*a, file=sys.stderr)


def client():
    return httpx.Client(headers=HEADERS, timeout=25.0, follow_redirects=True)


def today_kst():
    return datetime.now(KST).date()


def iso(d):
    return d.strftime("%Y-%m-%d")


def strip_thumb(url):
    return re.sub(r"_thumb(\.[A-Za-z0-9]+)$", r"\1", url)


def parse_period(text):
    """'2026.10.17 ~ 2027.02.14' or '2026-10-17 - 2027-02-14' -> ISO pair."""
    found = ["%s-%s-%s" % m for m in DATE_RE.findall(text or "")]
    return (found[0] if found else "", found[1] if len(found) > 1 else "")


def split_venue(raw):
    """'소마미술관/서울' -> ('소마미술관', '서울'); '갤러리 메일란' -> ('갤러리 메일란', '')."""
    raw = H.unescape(raw or "").strip()
    if "/" in raw:
        name, tail = raw.rsplit("/", 1)
        if tail.strip() in REGIONS:
            return name.strip(), tail.strip()
    return raw, ""


def fetch_page(c, typ, area, start, wrap):
    data = {
        "start": str(start),
        "wrap": str(wrap),
        "type": typ,
        "area": str(area),
        "cate": "",
        "od": "0",
        "v_cnt": "0",
        "online": "0",
    }
    r = c.post(XHR, data=data)
    if r.status_code != 200:
        log("xhr", typ, area, start, "->", r.status_code)
        return ""
    return r.text or ""


def iter_rows(c, typ, area="1", max_pages=40):
    """Walk the infinite-scroll XHR and yield raw listing dicts in page order."""
    start, wrap = 0, 1
    for _ in range(max_pages):
        body = fetch_page(c, typ, area, start, wrap)
        stripped = body.strip()
        if not stripped or stripped == "end":
            log("paging stops at", typ, area, "start", start)
            return
        items = ITEM_RE.findall(body)
        if not items:
            log("no items parsed on", typ, area, "start", start)
            return
        for idx, thumb, title, venue, period in items:
            yield {
                "idx": idx,
                "thumb": H.unescape(thumb).strip(),
                "title": H.unescape(title).strip(),
                "venue_raw": venue,
                "period": period,
            }
        start += 4
        wrap += 1
        time.sleep(0.15)


def clean_html(fragment):
    """Strip tags from an intro fragment that may be escaped twice."""
    text = H.unescape(fragment or "")
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</(p|div|li|h[1-6]|tr|blockquote)>\s*", "\n", text)
    text = BeautifulSoup("<x>" + text + "</x>", "lxml").get_text()
    text = H.unescape(text).replace("\r", "")
    text = re.sub(r"[ \t\u00a0]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def split_artists(raw):
    raw = (raw or "").strip()
    if not raw:
        return []
    parts = re.split(r"\s*[,，、]\s*", raw)
    if len(parts) == 1 and re.search(r"[가-힣]\.\s", raw):
        parts = re.split(r"\.\s*", raw)
    return [p.strip(" .·") for p in parts if p.strip(" .·")]


def cmd_list():
    today = today_kst()
    out, seen = [], set()
    with client() as c:
        for typ in ("ing", "exp"):
            for row in iter_rows(c, typ, area="1"):
                idx = row["idx"]
                if idx in seen:
                    continue
                venue, region = split_venue(row["venue_raw"])
                if region and region != SEOUL:
                    continue
                start_date, end_date = parse_period(row["period"])
                if end_date and end_date < iso(today):
                    continue
                seen.add(idx)
                out.append(
                    {
                        "title": row["title"],
                        "page_url": f"{BASE}/exhibition/view.php?idx={idx}",
                        "venue": venue,
                        "start_date": start_date,
                        "end_date": end_date,
                        "artists": [],
                        "description": "",
                        "poster_url": strip_thumb(row["thumb"]),
                    }
                )
    log("kept", len(out), "Seoul exhibitions")
    print(json.dumps(out, ensure_ascii=False))


def info_rows(soup):
    """Read the '#view_table' key/value table into a dict."""
    info = {}
    for tr in soup.select("#view_table tr"):
        th = tr.select_one("th")
        tds = tr.select("td")
        if not th or not tds:
            continue
        key = th.get_text(" ", strip=True).replace("|", "").strip()
        if key:
            info[key] = tds[0].get_text(" ", strip=True)
    return info


def cmd_detail(url):
    if not url:
        log("usage: extract.py detail <page_url>")
        return 2
    page_url = url if url.startswith("http") else BASE + "/" + url.lstrip("/")
    with client() as c:
        r = c.get(page_url)
    if r.status_code != 200:
        log("detail", page_url, "->", r.status_code)
        return 1
    soup = BeautifulSoup(r.text, "lxml")

    head = soup.select_one(".container > div")
    title = head.get_text(" ", strip=True) if head else ""
    info = info_rows(soup)

    venue, _ = split_venue(info.get("장소", ""))
    start_date, end_date = parse_period(info.get("기간", ""))

    artist_raw = info.get("작가", "")
    if not artist_raw:
        block = soup.select_one(".aut_wrap_other")
        if block:
            artist_raw = block.get_text(" ", strip=True)
    artists = split_artists(artist_raw)

    pre = soup.select_one(".info_wrap pre")
    description = clean_html(pre.decode_contents()) if pre else ""

    poster = ""
    hero = soup.select_one(".img_wrap img")
    if hero and hero.get("src"):
        poster = hero["src"].strip()
    if not poster:
        for img in soup.select(".info_wrap .img_list img"):
            if img.get("src"):
                poster = img["src"].strip()
                break

    item = {
        "title": title,
        "page_url": page_url,
        "venue": venue,
        "start_date": start_date,
        "end_date": end_date,
        "artists": artists,
        "description": description,
        "poster_url": poster,
    }
    log("detail", page_url, "|", title, "|", venue, start_date, end_date)
    print(json.dumps(item, ensure_ascii=False))
    return 0


def main(argv):
    if len(argv) < 2 or argv[1] not in ("list", "detail"):
        log("usage: extract.py list | extract.py detail <page_url>")
        return 2
    if argv[1] == "list":
        cmd_list()
        return 0
    return cmd_detail(argv[2] if len(argv) > 2 else "")


if __name__ == "__main__":
    sys.exit(main(sys.argv))
