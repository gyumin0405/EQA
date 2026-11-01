---
name: venue-culture
description: "Harvest Seoul exhibitions from culture.seoul.go.kr"
version: 1.0.0
author: Hermes Agent
license: MIT
platforms: [windows, linux, macos]
metadata:
  hermes:
    tags: [EQA, Scraping, Exhibitions, Korean, Seoul, JSON]
    related_skills: [venue-skill-author]
---

# 서울문화포털 culture.seoul.go.kr exhibition listing

## When to use

`https://culture.seoul.go.kr/culture/culture/cultureEvent/list.do?menuNo=200009` — 서울문화포털,
the Seoul city culture portal. `menuNo=200009` is the 전시 (exhibition) tab; `200008` is 공연,
`200010` 축제, `200011` 교육/체험, `200013` 기타. The portal lists **many venues** — city museums,
private galleries, 재단 spaces, pop-ups — and only some are inside Seoul, so the region filter
matters.

```
python extract.py list           -> JSON list, every current + upcoming Seoul exhibition (1 request)
python extract.py detail <url>   -> JSON object for one exhibition page (1 request)
```

`list` is one POST (~1 s, 82 Seoul exhibitions today, all fields but description/poster). `detail`
is one GET (~0.5 s).
## How the site is built

The list page is a shell: the `<ul id="dataList">` on `list.do` is **empty** and filled by jQuery.
The real listing is a JSON endpoint (found in `sub.js` / the inline `searchUserPageJSON`) — use it,
never scrape the shell.

**Listing endpoint** — `POST /culture/culture/cultureEvent/jsonList.json` (form-encoded, no CSRF):

| field | value |
|---|---|
| `menuNo` | `200009` (전시 tab; endpoint is category-agnostic, this just keeps the tab's own filter) |
| `searchField` | `EXHIBITION` — the 분야 filter. **This is the one that filters** |
| `sdate` | today, `YYYY-MM-DD` — only shows ending on/after this day |
| `edate` | far future — only shows starting on/before this day |
| `pageIndex` | 1, 2, 3 … (10 rows a page; `pageSize`/`pageUnit`/`recordCountPerPage` are ignored) |

Notes learned the hard way:

- `field=EXHIBITION` (the checkbox name on the page) is **ignored** by the endpoint; it must be
  `searchField`. With `field=` you get every 공연/축제/교육 row mixed in.
- `searchField` (singular) **does** filter server-side. `searchField=EXHIBITION` alone returns 83
  rows; without it, 590 rows of every category.
- `sdate`/`edate` filter on the *overlap* window, not on start dates: `sdate=today&edate=+10y`
  returns every show still running or coming, including long-run ones that started in 2020 and
  one ending 2099-12-31. So `edate` can be a fixed far date; no month arithmetic needed.
- `jsonList.json` answers to **GET too** (same params) — POST is what the page does, GET is
  cheaper to reason about; this script uses GET.
- The endpoint also drives the map (`mapBuilder`) and carries `xCoord`/`yCoord`, `thumbDesc`
  (the poster's alt text) and `atchFileId`.

Each row: `cultcode`, `title`, `strtdate`, `endDate`, `facName` (venue), `addr` (street address),
`subjcodeGroup` (`EXHIBITION`), `atchFileId`, `thumbDesc` (poster alt text, not the intro).

**Region filter**: `addr` starts with `서울` for Seoul rows and `경기 …` for the rest. 82 of 83
rows are Seoul today; one 경기 과천 (서울대공원) row must be dropped — the venue's street address
decides, not the portal.

**Poster**: the listing row's `atchFileId` is the *same image file* as the detail page hero —
`/cmmn/file/getImage.do?atchFileId=<atchFileId>` returns byte-identical data to
`/cmmn/file/imageSrc.do?fileStreCourse=…&streFileNm=…` from `.intro-top .img-box img`. So list
can emit the poster for free; `detail` confirms it from the hero `<img>`.

**Detail page**: `GET /culture/culture/cultureEvent/view.do?cultcode=<cultcode>&menuNo=200009`,
server-rendered.

| field | location |
|---|---|
| title | `.event-title h2` |
| category | `.event-title p.type` (`전시/미술`) |
| venue / 기간 / 시간 / 요금 | `.type-box li` pairs: `.type-th` = label (`장소`, `기간`, …), `.type-td` = value |
| period | `기간` = `2026-10-01 ~ 2026-11-01` (ISO, reliable) |
| description | `.culture-content` text — the 전시소개 block, often with poster/title lines at the top |
| poster | `.intro-top .img-box img` (first, largest img) |
| second large img | `editor_*.jpg` inside `.culture-content` — usually the poster again or a leaflet |

`og:image` is **not** the poster — it is the portal's own `culturePotalImg2.jpg` on every page.
Do not use it.

## Pitfalls

- `og:image` / `og:description` are boilerplate (og:description does carry the intro one-liner
  `사이트 소개, 제목, 기간, 장소, 요금` — not the intro text).
- `list.do` HTML holds only the *recommended* carousel (a `<ul id="culturalMainEventList">` with a
duplicated handful of rows) and an **empty** `dataList`. Scraping it yields 16 stale rows.
  Use `jsonList.json`.
- The `pageIndex` of the JSON and of the HTML list page differ; trust the JSON's row count, stop
  on the first empty `resultList`.
- Venue: `facName` is the space's name as registered (`경춘선숲길 갤러리`), but for pop-ups and
  events it is sometimes the *event title* (`2026 더아트프라자: 팔레트립 by IBK`). Prefer the detail
  page's `장소`, trimmed of floor/room suffixes; fall back to `facName` only when it is not a
  title.
- `장소` often carries the street address in parentheses,
  e.g. `무계원(서울시 종로구 창의문로 5가길 2)` — strip the parenthesis for `venue`.
- Body text ends with the boilerplate `※ 해당 행사 상세 정보는 상단의 '홈페이지 바로가기' 에[서] 참고 부탁드립니다.`
  Drop it; sentence fragments of it appear as separate lines.
- Some intros are just the poster image with no prose: `description` is then empty. Leave it empty.
- Dates are Korean-local; compare against today in Asia/Seoul, not the host clock. **`ZoneInfo("Asia/Seoul")`
  fails on this Windows host** (`No time zone found with key Asia/Seoul` — no `tzdata` package), so
  the script wraps it in try/except and falls back to a fixed `timezone(timedelta(hours=9))`.
  Korea has no DST, so the fixed offset is exact. Do not hard-code the month of the day you learned
  the skill: `list` sends `sdate=<today in Seoul>`.
- `list.do` prints </html> **before** its scripts run; a plain `curl` of it has no rows at all.
  There is no `pageSize` knob; 10 rows a page is fixed and `pageIndex` alone pages it.
- `facName`/`장소` for a one-room space is just `갤러리 지하`, `문래예술공장` and similar — a
  single-word name that happens to look like a room. Keep it unless the venue had more than one
  token to begin with (the `clean_venue` guard).

## What `list` and `detail` return

`list` fills `title`, `page_url` (`view.do?cultcode=…&menuNo=200009`), `venue` (`facName`),
`start_date`, `end_date`, `poster_url` (`getImage.do?atchFileId=…`), and leaves `artists` empty
and `description` empty — the app calls `detail` only for exhibitions it has not seen.
`detail` fills every field, including `description` (`.culture-content` prose, boilerplate
removed) and `poster_url` (hero image, absolute).
