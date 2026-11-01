---
name: venue-visitseoul
description: "Harvest Seoul exhibitions from korean.visitseoul.net"
version: 1.0.0
author: EQA
license: MIT
platforms: [windows, linux, macos]
metadata:
  hermes:
    tags: [EQA, Scraping, Exhibitions, Korean, Seoul]
    related_skills: [venue-skill-author]
---

# korean.visitseoul.net (서울 공식 관광정보)

VisitSeoul is the Seoul tourism portal. Its `전시&공연·한류` menu lists current and
upcoming exhibitions by every venue in the city, and `scripts/extract.py` reads it.

## How the source is built

Server-rendered HTML, no JSON endpoint for the full list. `/exhibition` is one page of
8 rows; the date-only filter `srchSchdul` splits current from upcoming:

| state | URL |
|---|---|
| 진행중 (current) | `/exhibition?curPage=N`, N = 1..4 today |
| 진행예정 (upcoming) | `/exhibition?srchSchdul=U&curPage=N`, N = 1..2 today |

Never hard-code the page count — read it from `div.paging-lst a[href="?curPage=…"]`
(`MAX_PAGES` caps it). Each row is `ul.article-list li.item`:

- `a[href]` → the exhibition's own page `/exhibition/<Slug>/<cid>` (`data-vs-content-id` is the same cid)
- `span.title` → title
- `span.text-dot-d` → `2026.10.15 ~ 2026.11.29`
- `div.thumb img[src]` → thumbnail

Every row links straight to a detail page, so `list` never opens one.

`/exhibition-events` is the portal-wide calendar mixing 축제&행사 (its rows are
`events/...` paths). It is not used: it has no clean current/upcoming paging and the
`전시` menu already excludes festivals.

### Venue: the one field the listing lacks

The rows carry no venue. Fill it from the per-day JSON API the calendar widget uses:

```
GET /comm/api/eventListDay/ko/<YYYYMMDD>/exhibitions
-> {"eventList":[{cid, postSj, postUri, schdulInfoBgnde, schdulInfoEndde,
                   sumry, cmmnPlace, thumbUrl, mainThumbUrl}, ...]}
```

It returns every show overlapping that one day, so `list` asks once for today
(all current shows) and once per distinct upcoming start date — a dozen cheap calls.
`cmmnPlace` is the venue. `/comm/api/dayListMonth/ko/YYYYMM/…` only returns per-day
counts; `/comm/api/eventListMonth|Week|Period/…` are 404. The calendar's day-colour
dots also come from `/comm/api/dayListMonth` and are not needed.

### Seoul-only

Every entry is in Seoul — the `주소` dl row on every detail page starts with `서울`, and
no region filter exists anywhere. The region filter is therefore the source itself;
the script does not re-check it.

## Detail page

`div.sub-contents` holds the article:

- title — `div.infor-title h2`
- `div.detial-cont-element dl` rows: `행사 기간` (`2026.10.15 ~ 2026.11.29`), `장소`
  (venue, more specific than the API's `cmmnPlace`), `주소`, `전화번호`, `이용시간`, `이용요금`
- intro — `div.text-area div.se-contents p`, verbatim; copy it as `description`
- **poster — `meta[property="og:image"]`**, a `comm/getImage?srvcId=MEDIA&parentSn=…` URL.
  The carousel images (`div.wide-slide-element img`, `&thumbTy=L`) are exhibition
  installation shots, not the poster. Pass og:image first, then the carousel; the judge
  adopts og:image in almost every case and can return `adopted: null` when a show has
  no designed poster (e.g. 조선시대 목가구 이야기).

No other og:image fallback is needed. Detail pages also contain 11 hidden
`div.guide-layer-popup` blocks (reservation notices) — never scrape text from the page
body at large or they leak into the description.

## Pitfalls

- The menu lumps exhibitions with stage productions (연극, 뮤지컬, 무용, 국악, 콘서트,
  퍼레이드) and with fairs. `list` drops rows whose title or venue marks a performance —
  see `PERF_TITLE` / `PERF_VENUE`; adding words there is how the list is tuned.
- Rows whose `href` is `/events/...` (fairs, sports, festivals) are skipped by the
  `/exhibition/<slug>/<cid>` URL pattern before anything else.
- `11월 외국어 전시해설` is a docent programme filed under exhibitions: `SKIP_TITLE`
  (해설, 강연, 워크숍 …) removes it.
- Dates are Korean date strings on both listing and detail; compare `end_date` with
  today in `Asia/Seoul` (`zoneinfo`, fixed +9 fallback), never the host clock.
- Titles carry stray leading spaces in the HTML (`" 린 허쉬만 리슨…"`) — collapse whitespace.
- Long-running shows (루이 비통, 서울기록원, 페인터즈) sit in the current list with a
  2028 end date; the listing is sorted by post date, not by start, so do not re-sort.

## Script

```
python scripts/extract.py list          # every current + upcoming exhibition
python scripts/extract.py detail <url>  # one exhibition page
```

`list` is ~1.2 s: 6 listing pages + ~10 day-API calls, no detail requests.
