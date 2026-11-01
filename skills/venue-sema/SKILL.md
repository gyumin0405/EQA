---
name: venue-sema
description: "Scrape sema.seoul.go.kr current+upcoming exhibitions."
version: 1.0.0
author: Hermes Agent
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [Scraping, Korean, Museum, SeMA, Seoul]
    related_skills: [web-catalogue-harvesting, jev-image-decisions]
---

# SeMA — 서울시립미술관 (sema.seoul.go.kr)

## When to use

Any request for Seoul Museum of Art exhibitions (현재 / 예정 / 과거), poster
harvesting from SeMA, or re-checking the venue for the EQA app. Source of truth
is `https://sema.seoul.go.kr/kr/whatson/landing`.

Run `scripts/extract.py list` first — it prints **all** current + upcoming 전시 in
one pass over the listing (3 requests, ~2 s, no browser). Only probe the site
again if it returns an empty list.

```bash
python extract.py list            # -> JSON list, every current + upcoming exhibition
python extract.py detail <url>    # -> JSON object for one exhibition page
```

`list` is deliberately cheap: it reads only what the listing cards carry. The app
calls `detail` for pages it has not seen yet, so a routine re-check costs seconds.

---

## How the site is built

No JSON/XHR listing endpoint. The landing page is **fully server-rendered** and
paged with a plain query parameter, so `httpx` + `bs4` is enough — do not drive
a browser for the harvest.

### Listing

```
GET https://sema.seoul.go.kr/kr/whatson/landing
    ?whatsonMenuDivList=EX            # EX = 전시; EP = 교육, CE = 문화행사, EB = 비엔날레, EO = 사진축제
    &whatChoice2=N&whatChoice3=N&whatChoice4=N&whatChoice5=N   # turn the other 4 "무엇을" boxes off
    &whenType=FROM_TODAY              # FROM_TODAY = 현재전시, PLAN_DAY = 예정전시, PAST_DAY = 과거전시, ALL_DAY = 전체(71 pages)
    &currentPage=1
```

That URL is exactly what the nav links / `goPage()` submit, so it can be fetched
directly. `currentPage` **is** honoured as a GET parameter (the JS form-POST is
not required). Page size is 12.

Card markup (`div.viewLink`):

```
div#dv_<exNo>.viewLink
    data-idx="1597041"              ← detail id (exNo)
    data-whatson-menu-div="EX"     ← EX 전시 / EP 교육 / CE 문화행사
    data-ex-menu-div="EXM01"       ← EXM01 전시 · EBM01 비엔날레 · EPF01 사진축제 · EOM01 야외조각
  strong.s_title                    title
  span.epEcPlaceNm                  venue, WITH a trailing comma — strip it
  span.o_h3                         "2026/10/28~2026/12/20"  or  "상시" (permanent)
  .o_thumb img[src]                 thumbnail = /common/imgFileView?FILE_ID=…
```

Pager total: regex `(\d+)\s*/\s*(\d+)\s*페이지` — "1 / 2 페이지" for 현재.

### Detail

Route depends on `data-ex-menu-div` (from the card's click handler):

| ex-menu-div | URL |
|---|---|
| `EXM01` 전시 | `/kr/whatson/exhibition/detail?exNo=<id>` |
| `EBM01` 비엔날레 | `/kr/whatson/series/detail?exNo=<id>&clftCd=E1` |
| `EPF01` 사진축제 | `/kr/whatson/series/detail?exNo=<id>&clftCd=E2` |
| `EOM01` 야외조각 | `/kr/whatson/outdoor/detail?exNo=<id>` |

The detail page is a plain server-rendered `#contents` with these blocks:

```
.l-header-whitespace .o_h1     "전시와 프로그램" <a> + <br> + TITLE + <br> + "20261015-20261129"
                               (or just "상시" for permanent shows — no dates at all)
.l-header-whitespace .o_h2     "2026년 12월 20일까지 …전시합니다."   (rendering only, ignore)
.c-image-hero img[src]         ← THE POSTER
.o_Ex_more                     spec table: div.o_h1 label + sibling <p> value
    전시장소 / 전시기간 / 관람료 / 전시부문 / 전시장르 / 참여작가 / 작품수 /
    주최 및 후원 / 전시문의 / 관람문의 / 도슨트안내
#exGuideArea                   intro prose
    .o_textmore > p             one <p> per paragraph
#magerWorksArea                주요 작품 — <img> alt = "〈작품〉 작가 연도, 재료, 크기"
```

## Poster: `.c-image-hero img` — verified by the Jev judge

- **There is no `og:image`.** The site ships only `charset`, `viewport`,
  `X-UA-Compatible`, `format-detection` meta tags. Any og:image extraction
  returns nothing.
- The poster is the hero image: `/common/imgFileView?FILE_ID=<n>`, usually
  **763×1080 / 999×1414 (A4-ish portrait, ~200–900 KB JPEG)**, no caption.
- Jev `judge_posters` over `[hero, 주요작품 #1, #2, #3]` adopted the **hero** with
  p=0.96–1.00 in all 8 sampled shows, while artwork plates scored 0.01–0.41.
  So `poster_url` = hero `src`, no judging needed at harvest time.
- Some detail pages have **no hero at all** (`야외조각전시 - *`, which use
  `/whatson/outdoor/detail`) → `poster_url` is `""`. Expected, not a bug.
  Those pages also have **no `.o_Ex_more` spec table**: the venue is only in the
  header subtitle `.l-header-whitespace .o_h2` (`서울시립 북서울미술관에서 전시합니다.`),
  and the date phrase must be stripped off before `에서 전시합니다.`. Without this
  fallback `detail` returns `venue: ""` and wipes the card's venue on merge.
- `#magerWorksArea` images are artwork plates. Never take those as the poster.

## Description: `#exGuideArea .o_textmore p`

Join paragraphs with `\n`. Watch out:

- The block can be **absent entirely** (e.g. 자치구 협력전시 《SeMA Collection:
  시선의 결》, most `EOM01` 야외조각 pages) — then `description` is `""`. The text
  is simply not on the site; do not substitute the spec table.
- The first `<p>` is often a one-line venue caveat
  (`*이 전시는 사진미술관 1층 로비 에서 진행됩니다 …`) — keep it, it is the
  exhibition's own intro text.
- `권병준`-style pages also embed the robot performance timetable as `<p>`s and a
  trailing `링크 : https://…`. Harmless.
- Empty `<p><br></p>` fillers exist — drop paragraphs that are empty after
  whitespace normalisation.

## Dates

- Listing `span.o_h3` uses `YYYY/MM/DD~YYYY/MM/DD`; the detail header uses
  `YYYYMMDD-YYYYMMDD`; spec `전시기간` uses `YYYY.MM.DD~YYYY.MM.DD`. Parse the
  header first, fall back to 전시기간, then to the listing card.
- **`상시` / `상설전시` = permanent.** There is no start date on the page, so emit
  `""` for both dates. Do **not** read `input#exEnddtVal` — it holds an internal
  sentinel like `20350630` / `20201231` / empty, not a real closing date.
- `FROM_TODAY` (현재전시) already includes the `상시` shows mixed in with dated ones.

## Venue

`전시장소` is one `<p>` whose `<br>`s separate rooms:
`서울시립미술관 서소문본관 2층 전시실` / `서울시립 북서울미술관 B1 전시실 5` /
`노원아트뮤지엄 … (서울시 노원구 중계로 181 …)`.

Take the part **before** the first `N층` / `지하 N층` / `B1`, strip a trailing
`(주소)`, and dedupe repeated words (`서울시립 난지미술창작스튜디오 난지미술창작스튜디오`
→ one copy). The list card's `span.epEcPlaceNm` is a good cross-check but keeps a
trailing comma.

SeMA branches seen: 서소문본관 · 북서울미술관 · 남서울미술관 · 서서울미술관 ·
사진미술관(도봉) · 미술아카이브(모음동) · 난지미술창작스튜디오 ·
백남준을 기억하는 집 · 서울시청 신청사(컬렉션 라운지) · 노원아트뮤지엄
(자치구 협력전). **All are inside Seoul** — no geographic filtering needed.

The `detail` venue is refined (it keeps `모음동` / `노원 문화예술회관 …`), the
`list` venue is the coarse card value. Both are correct; only new pages go through
`detail`, so do not try to make the two spellings identical.

## Paging / coverage

- 현재(`FROM_TODAY`) + 예정(`PLAN_DAY`) is the full "current and upcoming" set.
  At the time of writing: 2 pages + 1 page = 22 exhibitions.
- `ALL_DAY` is 71 pages of history — never fetch it for this task.
- De-duplicate by `data-idx`: a show whose run spans today can appear under both
  FROM_TODAY and PLAN_DAY.

## Two modes, one pass each

- `list` = 3 listing requests (FROM_TODAY p1-2, PLAN_DAY p1), no detail fetches.
  It fills `title`, `page_url`, `venue` (from `span.epEcPlaceNm`, coarse),
  `start_date`, `end_date` (from `span.o_h3`) and leaves `artists`,
  `description`, `poster_url` empty on purpose.
- `detail <page_url>` = 1 request, fills every field. The app merges
  `{**list_item, **detail}`, so `detail` must never return an **empty string**
  for a field the listing had: that is why `venue` falls back to the header
  `.o_h2` on `EOM01` pages (see below).

## Classification

`whatsonMenuDivList=EX` is the site's own 전시 filter and is the correct scope.
It already excludes 교육프로그램 (`EP`) and 문화행사 (`CE`) — the default
landing page mixes all of them, so **always pass `whatsonMenuDivList=EX`** rather
than scraping the default page and filtering by eye.

`EOM01` 야외조각전시 entries (야외조각전시 - 북서울미술관 / 서소문본관 /
난지미술창작스튜디오) ARE exhibitions — keep them, but expect no poster and no
description.

## Pitfalls

- **No `og:image`, anywhere.** Confirmed on both listing and detail pages.
- The card thumbnail is the same FILE_ID as the hero — using it is fine, but take
  the poster from the detail page so it matches the page the app links to.
- `#exGuideArea` and `#magerWorksArea` do **not** exist on every detail page.
  Guard the selectors (`.select_one(...)`), never assume.
- `div.o_h1` labels inside `.o_Ex_more` are **not** headings in the h1–h6 sense,
  so `find('h4')` finds nothing. Walk `p` and take `find_previous(class_='o_h1')`.
- `&nbsp;` (`\xa0`) inside `전시장소` / `전시문의` — normalise or reprs look broken.
- The list page contains a hidden `scFrm` with `targetDate=YYYYMMDD`; ignore it,
  it is not the exhibition's date.
- Full run = 22 detail fetches ≈ **19 s**; the `list` mode is **3 fetches ≈ 2 s** and
  is what a re-check uses. Keep the plain per-item loop, no threading needed.
  Budgets: 120 s (`list`), 60 s (`detail`).
- Every paging loop needs its `page += 1` — a missing increment makes `list` spin
  on page 1 until the runner's timeout, which looks like a site hang, not a bug.
- The header `.o_h1` also contains the breadcrumb `전시와 프로그램`; drop that line
  explicitly or it ends up glued onto the title.
- Encoding: pages are UTF-8 but `httpx` sometimes guesses latin-1 — set
  `r.encoding = 'utf-8'` before `.text`.

## Script

`scripts/extract.py` — stdlib + `httpx` + `bs4`/`lxml`, no browser. Two modes:

```bash
python extract.py list            # JSON list, all current + upcoming (~2 s)
python extract.py detail <url>    # JSON object for one page (~1.4 s)
```

Item shape:

```json
[{"title","page_url","venue","start_date","end_date","artists","description","poster_url"}]
```

Anything not on a listing card is `[]` / `""` in `list`; `detail` fills it. A
failed `detail` fetch logs to stderr and prints the empty shape rather than
crashing the run.

```bash
C:/Users/rnrmf/Desktop/EQA/.venv/Scripts/python.exe extract.py list > out.json
```
