"""MMCA (mmca.go.kr) exhibition harvester for the EQA app.

    python extract.py list          -> JSON list of every current + upcoming exhibition
    python extract.py detail <url>   -> JSON object for one exhibition page

The listing is painted client-side from POST /exhibitions/AjaxExhibitionList.do,
so `list` is three JSON requests (exhFlag 1 = current, 2 = upcoming).
"""

import json
import re
import sys

import httpx
from bs4 import BeautifulSoup

BASE = "https://www.mmca.go.kr"
LIST_URL = BASE + "/exhibitions/progressList.do"
AJAX_URL = BASE + "/exhibitions/AjaxExhibitionList.do"
DETAIL_URL = BASE + "/exhibitions/exhibitionsDetail.do"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Referer": LIST_URL,
    "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.8",
}

PLACE_NAMES = {
    "110": "과천",
    "120": "덕수궁",
    "130": "서울",
    "140": "어린이미술관",
    "150": "청주",
}

DATE_RE = re.compile(r"(\d{4})\s*[.\-/]\s*(\d{1,2})\s*[.\-/]\s*(\d{1,2})")


def log(msg):
    print(msg, file=sys.stderr)


def clean(text):
    """Collapse runs of whitespace (incl. nbsp) but keep the text itself."""
    if not text:
        return ""
    return re.sub(r"[ \t\r\n\u00a0]+", " ", text).strip()


def norm_date(raw):
    """'2026-8-27' / '2026.08.27' -> '2026-08-27'."""
    if not raw:
        return ""
    m = DATE_RE.search(raw)
    if not m:
        return ""
    y, mo, d = m.group(1), int(m.group(2)), int(m.group(3))
    if not (1 <= mo <= 12 and 1 <= d <= 31):
        return ""
    return "%s-%02d-%02d" % (y, mo, d)


def parse_period(text):
    """'2026-08-27 ~ 2027-02-09' -> ('2026-08-27', '2027-02-09')."""
    if not text:
        return "", ""
    found = DATE_RE.findall(text)
    if not found:
        return "", ""
    start = norm_date("%s-%s-%s" % found[0])
    end = norm_date("%s-%s-%s" % found[-1]) if len(found) > 1 else ""
    return start, end


def split_artists(raw):
    raw = clean(raw)
    if not raw or raw in ("-", "–", "—"):
        return []
    parts = [clean(p) for p in re.split(r"[,、/]", raw)]
    out = []
    for p in parts:
        p = re.sub(r"\s*등\s*$", "", p).strip()
        if p and p not in out:
            out.append(p)
    return out


def html_to_text(raw):
    """exhContents is inline-styled HTML: keep paragraph breaks, drop markup."""
    if not raw:
        return ""
    soup = BeautifulSoup(raw, "lxml")
    blocks = [clean(p.get_text(" ")) for p in soup.find_all("p")]
    blocks = [b for b in blocks if b]
    if not blocks:
        blocks = [clean(soup.get_text(" "))]
    return "\n".join(blocks)


def abs_url(src):
    if not src:
        return ""
    src = src.strip()
    if src.startswith("//"):
        return "https:" + src
    if src.startswith("/"):
        return BASE + src
    return src


def venue_from_code(code, place_nm="", place_dtl=""):
    branch = PLACE_NAMES.get(clean(code))
    if not branch:
        token = clean(place_nm).split()
        branch = token[0] if token else clean(place_nm)
    if not branch:
        head = clean(place_dtl).split()
        branch = head[0] if head else ""
    return clean("국립현대미술관 " + branch) if branch else "국립현대미술관"


def item_from_record(rec):
    """Build a full item straight from one AjaxExhibitionList record."""
    eid = clean(rec.get("exhId"))
    # The renderer ignores exhFlag, so pin it at 1: a show promoted from
    # 예정전시 to 현재전시 keeps the same page_url instead of forking.
    start = norm_date(rec.get("exhStDt"))
    end = norm_date(rec.get("exhEdDt"))
    artists = split_artists(rec.get("exhArtist"))
    return {
        "title": clean(rec.get("exhTitle")),
        "page_url": "%s?exhFlag=1&exhId=%s" % (DETAIL_URL, eid) if eid else "",
        "venue": venue_from_code(rec.get("exhPlaCd"), rec.get("exhPlaNm"), rec.get("exhPlaDtl")),
        "start_date": start,
        "end_date": end,
        "artists": artists,
        "description": html_to_text(rec.get("exhContents")),
        "poster_url": abs_url(rec.get("exhThumbImg")),
    }


def fetch_page(client, exh_flag, page_index):
    payload = {
        "exhFlag": str(exh_flag),
        "searchExhPlaCd": "",
        "searchExhCd": "",
        "sort": "1",
        "pageIndex": str(page_index),
    }
    resp = client.post(AJAX_URL, data=payload, headers=HEADERS)
    resp.raise_for_status()
    resp.encoding = "utf-8"
    return resp.json()


def collect(client, exh_flag):
    data = fetch_page(client, exh_flag, 1)
    records = list(data.get("exhibitionsList") or [])
    info = data.get("paginationInfo") or {}
    try:
        total_pages = int(info.get("totalPageCount") or 1)
    except (TypeError, ValueError):
        total_pages = 1
    total_pages = max(1, min(total_pages, 40))
    for page in range(2, total_pages + 1):
        try:
            more = fetch_page(client, exh_flag, page)
        except Exception as exc:  # keep whatever we already have
            log("exhFlag=%s page %s failed: %s" % (exh_flag, page, exc))
            break
        records.extend(more.get("exhibitionsList") or [])
    return records


def cmd_list():
    items = []
    seen = set()
    with httpx.Client(timeout=25.0, follow_redirects=True) as client:
        for exh_flag in (1, 2):  # 1 = 현재전시, 2 = 예정전시; 3 = 과거 (never)
            try:
                records = collect(client, exh_flag)
            except Exception as exc:
                log("exhFlag=%s listing failed: %s" % (exh_flag, exc))
                continue
            for rec in records:
                eid = clean(rec.get("exhId"))
                if not eid or eid in seen:
                    continue
                seen.add(eid)
                item = item_from_record(rec)
                if item["title"]:
                    items.append(item)
    log("list: %s exhibitions" % len(items))
    print(json.dumps(items, ensure_ascii=False))


def empty_item(page_url):
    return {
        "title": "",
        "page_url": page_url,
        "venue": "",
        "start_date": "",
        "end_date": "",
        "artists": [],
        "description": "",
        "poster_url": "",
    }


def spec_pairs(soup):
    pairs = {}
    box = soup.select_one("div.box.artInfo")
    if not box:
        return pairs
    for dl in box.select("dl"):
        dt = dl.select_one("dt")
        dd = dl.select_one("dd")
        if not dt or not dd:
            continue
        key = clean(dt.get_text(" "))
        val = clean(dd.get_text(" "))
        if key and val and key not in pairs:
            pairs[key] = val
    return pairs


def cmd_detail(url):
    if not url:
        log("detail: no url given")
        print(json.dumps(empty_item(""), ensure_ascii=False))
        return

    page_url = url
    if url.startswith("/"):
        page_url = BASE + url
    elif not url.startswith("http"):
        page_url = BASE + "/" + url.lstrip("/")
    # Normalise to the one address form the app saves (idempotent): drop any
    # exhFlag, then pin exhFlag=1 before exhId. A bare ?exhId= page renders
    # identically, so it is accepted as input too.
    page_url = re.sub(r"([?&])exhFlag=\d+", r"\1", page_url)
    page_url = page_url.replace("?&", "?").replace("&&", "&")
    page_url = re.sub(r"[?&]$", "", page_url)
    if "exhId=" in page_url:
        page_url = re.sub(r"([?&])exhId=", r"\1exhFlag=1&exhId=", page_url, count=1)

    item = empty_item(page_url)
    try:
        with httpx.Client(timeout=25.0, follow_redirects=True) as client:
            resp = client.get(page_url, headers=HEADERS)
            resp.raise_for_status()
            resp.encoding = "utf-8"
            html = resp.text
    except Exception as exc:
        log("detail: fetch failed for %s: %s" % (page_url, exc))
        print(json.dumps(item, ensure_ascii=False))
        return

    soup = BeautifulSoup(html, "lxml")

    heading = soup.select_one("div.heading h3.title")
    if heading:
        item["title"] = clean(heading.get_text(" "))

    bars = []
    for li in soup.select("div.heading ul.barList li"):
        txt = clean(li.get_text(" "))
        if txt and not txt.startswith(("조회수", "스크랩", "SNS")):
            bars.append(txt)

    specs = spec_pairs(soup)

    start, end = parse_period(bars[0] if bars else "")
    if not start and not end:
        start, end = parse_period(specs.get("기간", ""))
    if not item["title"]:
        item["title"] = clean(specs.get("전시명", ""))
    item["start_date"] = start
    item["end_date"] = end

    place = specs.get("장소") or specs.get("전시장소") or ""
    place_dtl = place or (bars[1] if len(bars) > 1 else "")
    code_m = re.search(r"fn_Museum\(['\"](\d+)", html)
    item["venue"] = venue_from_code(
        code_m.group(1) if code_m else "", "", place_dtl
    )

    item["artists"] = split_artists(specs.get("작가") or specs.get("참여작가") or "")

    txt_area = soup.select_one("div.contTextWrap .txtArea")
    if txt_area:
        paras = [clean(p.get_text(" ")) for p in txt_area.select("p")]
        paras = [p for p in paras if p]
        if not paras:
            paras = [clean(txt_area.get_text(" "))]
        item["description"] = "\n".join(p for p in paras if p)

    hero = soup.select_one("div.contSlide.exhibition-slide img")
    if hero:
        item["poster_url"] = abs_url(hero.get("src") or hero.get("data-src") or "")

    print(json.dumps(item, ensure_ascii=False))


def main(argv):
    mode = argv[1] if len(argv) > 1 else ""
    if mode == "list":
        cmd_list()
    elif mode == "detail":
        cmd_detail(argv[2] if len(argv) > 2 else "")
    else:
        log("usage: extract.py list | detail <url>")
        sys.exit(2)


if __name__ == "__main__":
    main(sys.argv)
