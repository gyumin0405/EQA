#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
서울문화포털 culture.seoul.go.kr -- current + upcoming 전시, Seoul only.

  python extract.py list          -> JSON list, every current + upcoming Seoul exhibition (1 request)
  python extract.py detail <url>  -> JSON object for one exhibition page (1 request)

stdout: JSON only.  stderr: progress log.
  {"title","page_url","venue","start_date","end_date","artists","description","poster_url"}

No browser: the list page's <ul id="dataList"> is empty and filled by jQuery from
/culture/culture/cultureEvent/jsonList.json.  That endpoint carries every listing field
plus atchFileId -- the same image file as the detail page hero.
"""
import json
import re
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

from bs4 import BeautifulSoup

try:                                       # tzdata is not bundled with Python on Windows
    from zoneinfo import ZoneInfo as _ZoneInfo
    SEOUL = _ZoneInfo("Asia/Seoul")
except Exception:                          # Korea has no DST: a fixed +09:00 is exact
    SEOUL = timezone(timedelta(hours=9))

BASE = "https://culture.seoul.go.kr"
LIST_URL = BASE + "/culture/culture/cultureEvent/list.do?menuNo=200009"
LIST_API = BASE + "/culture/culture/cultureEvent/jsonList.json"
DETAIL_URL = BASE + "/culture/culture/cultureEvent/view.do?cultcode=%s&menuNo=200009"
IMG_URL = BASE + "/cmmn/file/getImage.do?atchFileId=%s"

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
HEADERS = {"User-Agent": UA, "Referer": LIST_URL, "Accept-Language": "ko,en;q=0.8"}

# 분야=전시.  The page's checkbox name is `field` but the endpoint only honours `searchField`.
QUERY = {"menuNo": "200009", "searchField": "EXHIBITION", "edate": "2099-12-31"}
PAGES = 40          # 10 rows a page; the portal has ~85 exhibitions today
BOILERPLATE = re.compile(r"^※\s*해당 행사 상세 정보")
DATE = re.compile(r"(\d{4})[.\-/]?\s*(\d{1,2})[.\-/]?\s*(\d{1,2})")
ROOM = re.compile(r"\s+(?:제?\s*\d+\s*(?:층|관|홀)|B\d+|지하\s*\d+\s*층|\d+\s*전시실)")
TAIL = re.compile(r"^(?:\d+|B\d+|층|관|홀|로비|전시실|전시장|전관|지하)$")


def log(*a):
    print(*a, file=sys.stderr)


def ws(s):
    return re.sub(r"[ \t\u00a0]+", " ", (s or "").replace("\r", " ")).strip()


def today_seoul():
    return datetime.now(SEOUL).strftime("%Y-%m-%d")


def iso(text):
    """'2026-10-01' / '2026.10.01' / '2026. 10. 1.' -> '2026-10-01'; '' when nothing parses."""
    m = DATE.search(text or "")
    if not m:
        return ""
    return "%s-%02d-%02d" % (m.group(1), int(m.group(2)), int(m.group(3)))


def fetch(url, data=None):
    body = urllib.parse.urlencode(data).encode("utf-8") if data else None
    req = urllib.request.Request(url, data=body, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")


def page_url(cultcode):
    return DETAIL_URL % cultcode


def listing():
    """One pass over jsonList.json.  Cheap: no detail requests."""
    today = today_seoul()
    query = dict(QUERY, sdate=today)
    rows, seen = [], set()
    for page in range(1, PAGES + 1):
        data = dict(query, pageIndex=page)
        try:
            payload = json.loads(fetch(LIST_API, data))
        except Exception as e:
            log("listing page %d failed: %s" % (page, e))
            break
        batch = payload.get("resultList") or []
        if not batch:
            break
        for it in batch:
            code = str(it.get("cultcode") or "").strip()
            if not code or code in seen:
                continue
            addr = ws(it.get("addr"))
            if not addr.startswith("서울"):        # portal lists a few 경기 venues
                continue
            end = iso(it.get("endDate"))
            if end and end < today:                # already over
                continue
            seen.add(code)
            atch = (it.get("atchFileId") or "").strip()
            rows.append({
                "title": ws(it.get("title")),
                "page_url": page_url(code),
                "venue": clean_venue(ws(it.get("facName")), ws(it.get("title"))),
                "start_date": iso(it.get("strtdate")),
                "end_date": end,
                "artists": [],
                "description": "",
                "poster_url": IMG_URL % atch if atch else "",
            })
        log("listing page %d: %d row(s)" % (page, len(batch)))
    log("listing: %d Seoul exhibition(s)" % len(rows))
    return rows


def clean_venue(place, title):
    """'무계원(서울시 종로구 창의문로 5가길 2)' -> '무계원';
    '아트센터림 1층 아트윈도우, 2층 갤러리 1,2관' -> '아트센터림';
    '문화역서울284 1, 2층' -> '문화역서울284'.
    facName is sometimes the event title itself -- drop it then."""
    text = ws(place)
    text = re.sub(r"\s*\(([^)]*)\)", lambda m: "" if "서울" in m.group(1) or "구 " in m.group(1) else m.group(0), text)
    text = text.split(",")[0].strip()
    for _ in range(4):
        before = text
        text = ROOM.split(text)[0].strip()                     # '… 1층 전시실', '… B1 제1관'
        words = text.split()
        while len(words) > 1 and TAIL.fullmatch(words[-1]):
            words.pop()
        if len(words) == 1 and words[0] in ("갤러리", "전시장", "홀", "공간"):
            break                                              # '갤러리 지하' is a real name
        text = " ".join(words).strip(" .·-")
        if text == before:
            break
    if title and text and (text == title or (text in title and len(text) > 12)):
        return ""
    return text


def key_values(soup):
    out = {}
    for li in soup.select(".type-box li"):
        th, td = li.select_one(".type-th"), li.select_one(".type-td")
        if th is not None and td is not None:
            label = ws(th.get_text(" ", strip=True))
            if label and label not in out:
                out[label] = ws(td.get_text(" ", strip=True))
    return out


def body_lines(soup):
    """'.culture-content' prose, one line per block, boilerplate tail dropped."""
    box = soup.select_one(".culture-content")
    if box is None:
        return []
    for tag in box.select("script, style"):
        tag.decompose()
    lines = []
    for raw in box.get_text("\n").split("\n"):
        line = ws(raw)
        if not line:
            continue
        if BOILERPLATE.match(line):
            break
        if not lines or lines[-1] != line:
            lines.append(line)
    # the trailing "... '홈페이지 바로가기' 에서 참고 부탁드립니다." often loses its ※
    while lines and ("홈페이지 바로가기" in lines[-1] or re.fullmatch(r"[에서에'\"]*", lines[-1] or "")):
        lines.pop()
    return lines


def artists_of(lines):
    """'참여작가' list from the intro: inline '참여작가: a, b' or a bulleted block below it."""
    for i, line in enumerate(lines):
        inline = re.match(r"^.*?참여\s*작가\s*[:：]\s*(.+)$", line)
        if inline:
            return [n.strip(" .") for n in re.split(r"[,、]", inline.group(1)) if n.strip(" .")]
        if re.fullmatch(r"[●○■▶*\-]?\s*참여\s*작가\s*", line):
            picked = []
            for nxt in lines[i + 1:i + 6]:
                if re.match(r"^[●○■▶※]", nxt):
                    break
                if "," not in nxt and not re.search(r"(?:등|외\s*\d+)", nxt):
                    if picked:
                        break
                    continue
                picked.append(nxt)
                if not nxt.rstrip().endswith(","):
                    break
            return [n.strip(" .") for n in re.split(r"[,、]", " ".join(picked)) if n.strip(" .")]
    return []


def poster_of(soup):
    hero = soup.select_one(".intro-top .img-box img")
    for img in ([hero] if hero is not None else []) + soup.select(".culture-content img"):
        src = (img.get("src") or "").strip()
        if not src or "noImg" in src or src.endswith(".gif"):
            continue
        return src if src.startswith("http") else BASE + src
    return ""


def detail(url):
    soup = BeautifulSoup(fetch(url), "lxml")
    h2 = soup.select_one(".event-title h2")
    title = ws(h2.get_text(" ", strip=True)) if h2 is not None else ""
    kv = key_values(soup)

    start, end = "", ""
    if kv.get("기간"):
        found = DATE.findall(kv["기간"])
        if found:
            start = "%s-%02d-%02d" % (found[0][0], int(found[0][1]), int(found[0][2]))
            last = found[-1]
            end = "%s-%02d-%02d" % (last[0], int(last[1]), int(last[2]))
    lines = body_lines(soup)
    return {
        "title": title,
        "page_url": url,
        "venue": clean_venue(kv.get("장소", ""), title),
        "start_date": start,
        "end_date": end,
        "artists": artists_of(lines),
        "description": "\n".join(lines),
        "poster_url": poster_of(soup),
    }


def main(argv):
    mode = (argv[1] if len(argv) > 1 else "list").strip().lower()
    if mode == "detail":
        if len(argv) < 3 or not argv[2].startswith("http"):
            log("usage: extract.py detail <page_url>")
            return 2
        url = argv[2].strip()
        try:
            out = detail(url)
        except Exception as e:
            log("detail failed %s: %s" % (url, e))
            out = {"title": "", "page_url": url, "venue": "", "start_date": "", "end_date": "",
                   "artists": [], "description": "", "poster_url": ""}
        log("detail: %s" % (out["title"][:60] or url))
    elif mode == "list":
        out = listing()
    else:
        log("usage: extract.py list | extract.py detail <page_url>")
        return 2
    sys.stdout.write(json.dumps(out, ensure_ascii=False, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
