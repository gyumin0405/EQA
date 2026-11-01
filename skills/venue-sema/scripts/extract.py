#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
SeMA (서울시립미술관) sema.seoul.go.kr -- current + upcoming 전시.

  python extract.py list          -> JSON list, every current + upcoming exhibition (3 requests, ~2 s)
  python extract.py detail <url>  -> JSON object for one exhibition page (1 request, ~1 s)

stdout: JSON only.  stderr: progress log.
  {"title","page_url","venue","start_date","end_date","artists","description","poster_url"}

No browser: /kr/whatson/landing is server-rendered and pages through
?currentPage=N.  Poster = detail page .c-image-hero img (there is no og:image).
"""
import json
import re
import sys

import httpx
from bs4 import BeautifulSoup

BASE = "https://sema.seoul.go.kr"
LIST = BASE + "/kr/whatson/landing"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

# whatsonMenuDivList=EX -> 전시 only (EP 교육 / CE 문화행사 / EB 비엔날레 / EO 사진축제 off)
LIST_QS = ("whatsonMenuDivList=EX&whatChoice2=N&whatChoice3=N"
           "&whatChoice4=N&whatChoice5=N&whenType=%s&currentPage=%d")

# route is picked by the card's data-ex-menu-div
DETAIL = {
    "EXM01": BASE + "/kr/whatson/exhibition/detail?exNo=%s",
    "EBM01": BASE + "/kr/whatson/series/detail?exNo=%s&clftCd=E1",
    "EPF01": BASE + "/kr/whatson/series/detail?exNo=%s&clftCd=E2",
    "EOM01": BASE + "/kr/whatson/outdoor/detail?exNo=%s",
}

PERMANENT = ("상시", "상설", "상설전시")
EMPTY = {"title": "", "venue": "", "start_date": "", "end_date": "",
         "artists": [], "description": "", "poster_url": ""}

DATE_PAIR = re.compile(r"(\d{4})[./\-]?(\d{2})[./\-]?(\d{2})\s*[~\-]\s*"
                       r"(\d{4})[./\-]?(\d{2})[./\-]?(\d{2})")


def log(*a):
    print(*a, file=sys.stderr)


def ws(s):
    return re.sub(r"[ \t\u00a0]+", " ", re.sub(r"\s*\n\s*", "\n", s or "")).strip()


def dates(match):
    g = match.groups()
    return "%s-%s-%s" % g[:3], "%s-%s-%s" % g[3:]


def fetch(client, url):
    r = client.get(url, headers={"User-Agent": UA, "Referer": LIST}, timeout=30)
    r.raise_for_status()
    r.encoding = "utf-8"
    return r.text


def total_pages(html):
    m = re.search(r"(\d+)\s*/\s*(\d+)\s*페이지", html)
    return int(m.group(2)) if m else 1


def parse_card(card):
    """One listing card -> an exhibition row. Cheap: no detail request."""
    t = card.select_one("strong.s_title")
    p = card.select_one("span.epEcPlaceNm")
    d = card.select_one("span.o_h3")
    span = ws(d.get_text(" ", strip=True)) if d else ""
    start = end = ""
    if span and span not in PERMANENT:
        m = DATE_PAIR.search(span)
        if m:
            start, end = dates(m)
    ex = (card.get("data-ex-menu-div") or "EXM01").strip()
    return {
        "idx": (card.get("data-idx") or "").strip(),
        "ex": ex,
        "title": ws(t.get_text(" ", strip=True)) if t else "",
        "venue": ws(p.get_text(" ", strip=True)).rstrip(",").strip() if p else "",
        "start_date": start,
        "end_date": end,
    }


def listing(client):
    """현재(FROM_TODAY) + 예정(PLAN_DAY), de-duped by data-idx. 3 requests for today's 22 shows."""
    out, seen = [], set()
    for when in ("FROM_TODAY", "PLAN_DAY"):
        page, last = 1, 1
        while page <= last:
            try:
                html = fetch(client, LIST + "?" + LIST_QS % (when, page))
            except Exception as e:
                log("listing %s page %d failed: %s" % (when, page, e))
                break
            if page == 1:
                last = total_pages(html)
                log("%s: %d page(s)" % (when, last))
            for card in BeautifulSoup(html, "lxml").select("div.viewLink"):
                if card.get("data-whatson-menu-div") != "EX":
                    continue
                r = parse_card(card)
                if not r["idx"] or r["idx"] in seen:
                    continue
                seen.add(r["idx"])
                out.append({
                    "title": r["title"],
                    "page_url": DETAIL.get(r["ex"], DETAIL["EXM01"]) % r["idx"],
                    "venue": r["venue"],
                    "start_date": r["start_date"],
                    "end_date": r["end_date"],
                    "artists": [],
                    "description": "",      # detail mode fills these for new shows
                    "poster_url": "",
                })
            page += 1
    log("listing: %d exhibition(s)" % len(out))
    return out


def header_title(soup):
    """h1 block = <a>전시와 프로그램</a><br>TITLE<br>20261028-20261220 (or 상시/상설전시)."""
    h1 = soup.select_one(".l-header-whitespace .o_h1")
    if h1 is None:
        return "", "", ""
    for a in h1.select("a"):
        a.decompose()
    title_parts, start, end = [], "", ""
    for raw in h1.get_text("\n").split("\n"):
        line = ws(raw)
        if not line or line == "전시와 프로그램":
            continue
        m = DATE_PAIR.search(line)
        if m:
            start, end = dates(m)
            continue
        if line in PERMANENT:
            continue
        title_parts.append(line)
    return " ".join(title_parts).strip(), start, end


def build_venue(place):
    """'서울시립미술관 서소문본관 2층 전시실' -> '서울시립미술관 서소문본관'."""
    rooms = [ws(x) for x in re.split(r"\n", place or "") if ws(x)]
    if not rooms:
        return ""
    v = re.split(r"\s*(?:\d+\s*층|지하\s*\d+\s*층|B\d)", rooms[0])[0].strip()
    v = re.sub(r"\s*\([^)]*\)\s*$", "", v).strip()      # drop trailing "(서울시 …)"
    out = []
    for w in v.split():                                    # dedupe doubled branch names
        if w not in out:
            out.append(w)
    return " ".join(out)


def venue_from_h2(soup):
    """야외조각 / pages with no spec table only say it in the header subtitle:
    '서울시립 북서울미술관에서 전시합니다.' or '2027년 02월 21일까지 …에서 전시합니다.'"""
    h2 = soup.select_one(".l-header-whitespace .o_h2")
    if h2 is None:
        return ""
    t = ws(h2.get_text(" ", strip=True))
    t = re.sub(r"^\d{4}\s*년\s*\d{1,2}\s*월\s*\d{1,2}\s*일\s*까지\s*", "", t)
    t = re.sub(r"\s*에서\s*전시합니다\.?\s*$", "", t).strip()
    # keep it only when what is left is a name, not a leftover date phrase
    return "" if (not t or re.search(r"[년월일]\s*\d", t) or re.search(r"^\d", t)) else t


def detail(html):
    soup = BeautifulSoup(html, "lxml")
    title, start, end = header_title(soup)

    kv = {}
    box = soup.select_one(".o_Ex_more")
    if box is not None:
        for p in box.select("p"):
            label = p.find_previous(class_="o_h1")
            if label is not None:
                kv.setdefault(ws(label.get_text(strip=True)),
                              ws(p.get_text("\n", strip=True)))

    if not start:                                          # 상시 pages print no dates at all
        m = DATE_PAIR.search(kv.get("전시기간", ""))
        if m:
            start, end = dates(m)

    artists = [a.strip() for a in re.split(r"[,、]", kv.get("참여작가", "")) if a.strip()]

    paras = []
    guide = soup.select_one("#exGuideArea")
    if guide is not None:
        body = guide.select_one(".o_textmore") or guide
        for p in body.select("p"):
            t = ws(p.get_text(" ", strip=True))
            if t and t not in paras:
                paras.append(t)

    poster = ""
    hero = soup.select_one(".c-image-hero img")
    if hero is not None:
        src = (hero.get("src") or "").strip()
        if "FILE_ID=" in src and "fileId+" not in src:
            poster = src if src.startswith("http") else BASE + src

    return {
        "title": title,
        "venue": build_venue(kv.get("전시장소", "")) or venue_from_h2(soup),
        "start_date": start,
        "end_date": end,
        "artists": artists,
        "description": "\n".join(paras),
        "poster_url": poster,
    }


def main(argv):
    mode = (argv[1] if len(argv) > 1 else "list").strip().lower()
    with httpx.Client(follow_redirects=True, timeout=30) as client:
        if mode == "detail":
            if len(argv) < 3 or not argv[2].startswith("http"):
                log("usage: extract.py detail <page_url>")
                return 2
            url = argv[2].strip()
            try:
                out = detail(fetch(client, url))
            except Exception as e:
                log("detail failed %s: %s" % (url, e))
                out = dict(EMPTY)
            log("detail: %s" % (out["title"][:60] or url))
        elif mode == "list":
            out = listing(client)
        else:
            log("usage: extract.py list | extract.py detail <page_url>")
            return 2
    sys.stdout.write(json.dumps(out, ensure_ascii=False, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
