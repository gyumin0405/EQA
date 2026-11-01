---
name: venue-mmca
description: "Scrape mmca.go.kr current and upcoming exhibitions."
version: 1.0.0
author: Hermes Agent
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [Scraping, Korean, Museum, MMCA, Seoul]
    related_skills: [venue-skill-author, venue-sema]
---

# MMCA — 국립현대미술관 (mmca.go.kr)

Source: `https://www.mmca.go.kr/exhibitions/progressList.do` (전시 → 진행중인 전시).

## When to Use

Any request for 국립현대미술관 exhibitions (현재 / 예정), poster harvesting from MMCA
서울·과천·덕수궁·청주·어린이미술관, or re-checking this venue for the EQA app.
Run `scripts/extract.py list` first; only re-probe the site if it returns an empty list.

```bash
python extract.py list            # JSON list, all current + upcoming (~1 s, 3 POSTs)
python extract.py detail <url>    # JSON object for one page (~1 s, 1 GET)
```

## How the site is built

The listing is **not** server-rendered: `progressList.do` ships an empty `div#listDiv` and
paints it from jQuery `$.ajax`. The JSON endpoint is the whole source of truth:

```
POST https://www.mmca.go.kr/exhibitions/AjaxExhibitionList.do
     exhFlag=1|2|3   searchExhPlaCd=  searchExhCd=  sort=1  pageIndex=<n>
```

- `exhFlag` **1 = 현재전시 (15 records), 2 = 예정전시 (6), 3 = 과거전시 (1280 — never fetch)**.
- `pageIndex` is 1-based, 8 records per page; `paginationInfo.totalPageCount` gives the loop bound.
  As GET the endpoint also answers, but POST (form-encoded) is what the page sends — use POST.
- `X-Requested-With: XMLHttpRequest` is not required; a Referer of `progressList.do` is enough.
- Response: `{paginationInfo, exhibitionsList:[…]}`. Each record already carries **everything**
  the detail page prints except the poster original:

```
exhId            202601200002041        → detail page id
 exhTitle, exhPlaNm (서울/과천/덕수궁/청주/어린이미술관), exhPlaCd (1xx), exhPlaDtl
exhStDt, exhEdDt 2026-08-27 / 2027-02-09  (already YYYY-MM-DD)
exhArtist        "이해민선, 이정우, …"  or  "9인"
exhContents      the full intro as HTML <p> blocks
exhContentsSumm  one-line summary (not used)
exhThumbImg      /upload/… — IDENTICAL to the hero poster (checked on all 8)
exhCd / exhTpCd  전시 / 기획전시·상설전시; 다원예술 and 필름앤비디오 are exhibitions too
exhTimeStatus    현재전시 / 예정전시
```

So `list` = 2–3 endpoint calls and needs no detail fetches at all.

## Detail page

```
GET /exhibitions/exhibitionsDetail.do?exhFlag=<1|2>&exhId=<id>
```

`exhFlag` is ignored by the renderer — the page answers identically for 1, 2, 3 and even with no
flag at all. **The script always emits `?exhFlag=1&exhId=<id>`** (the address the site itself
navigates to) because the app matches saved exhibitions on the exact `page_url` string; a bare
`?exhId=` would look like a brand-new exhibition on the next re-check. Pinning the flag also
keeps one show from forking into two URLs when it is promoted from 예정전시 to 현재전시.
`detail` accepts whichever form the app hands it (and upgrades a bare `?exhId=` to the pinned
address) but prints `page_url` exactly as given.

Markup (all inside `main#content .inner`):

```
div.heading h3.title                 title
 div.heading ul.barList li[0]        "2026-08-27 ~ 2027-02-09"
 div.heading ul.barList li[1]        "서울 지하1층 3,4,5 전시실 / 2층 MMCA 스튜디오"
 div.box.artInfo dl > dt + dd         기간 / 주최·후원 / 장소 / 관람료 / 작가 / 작품수
 div.contTextWrap .txtArea p         intro prose, one <p> per paragraph (empty <p> fillers)
 div.contSlide.exhibition-slide img  hero slides: [0] = POSTER, [1..] = artwork plates
```

Other `div.contSlide` blocks on the same page are **education / membership / related
programme** carousels (`/upload/education/…`) and must never be scraped for the poster.

## Poster: `div.contSlide.exhibition-slide img` first slide

- **No usable `og:image`** — the page ships `og:image = /asset/images/common/preview_logo.png`
  (site logo), which is worse than nothing.
- The poster is the first slide of the exhibition carousel, `/upload/exhibition/YYYY/MM/…`,
  portrait PNG/GIF, and it is the **same file as the listing's `exhThumbImg`**.
- Verified with `judge_posters` on all 8 sampled shows: the hero won with p=0.90–1.00, every
  `dse_*.jpg` artwork plate and every education banner scored 0.01–0.46. So `poster_url` = hero
  (or, equivalently for `list`, `exhThumbImg`).

## Description

`div.contTextWrap .txtArea` paragraphs joined with `\n`, normalised whitespace; drop empty
`<p>` fillers. This is the exhibition's own 서문 — copy it, do not summarise.
Note the pages are inconsistent about spaces around ‹ › « » (`설치작품‹패시지›`), keep what the
page prints. Some shows append linked-programme schedules (`● 스크리닝 & 토크 …`) — keep them,
they are part of the page's text.

## Venue

`exhPlaCd` decides the branch, 1:1 with `fn_Museum('<code>', …)` on the 장소 link:
`110 과천 · 120 덕수궁 · 130 서울 · 140 어린이미술관 · 150 청주` → `국립현대미술관 <branch>`.
The detail `장소` dd (`서울 지하1층 3,4,5 전시실`) and `barList[1]` already start with the branch
short name, so fall back to that first token when a code is unknown.

## Paging / coverage

- 현재(`exhFlag=1`) + 예정(`exhFlag=2`) is the complete current + upcoming set (21 at the time of
  writing: 15 + 6). Two page-level loops, 8 per page.
- De-duplicate by `exhId`: a show whose run spans today can appear under both flags.
- `exhFlag=3` (과거) is 160 pages — never fetch it.

## Pitfalls

- The listing HTML has **no cards**; scraping `div#listDiv` yields zero items. Parse the JSON.
- `exhContents` is HTML with inline styles and `<span>` fragments — strip tags, join `<p>`s.
- `paginationInfo.totalPageCount` must bound the loop; hardcoding 2 silently drops page 3+.
- Detail `page_url` must not carry `exhFlag`, otherwise 예정→현재 promotions create duplicates.
- `작가` dd can be `-` or `9인` (a count, not names) — keep the string, do not invent names.
- `업로드` paths are relative (`/upload/…`); prefix `https://www.mmca.go.kr`.
- Encoding is UTF-8 but `httpx` sometimes guesses latin-1: set `r.encoding = 'utf-8'` first.
- No `os`/`subprocess`/`pathlib`/`open` — the app rejects them.

## Script

`scripts/extract.py` — stdlib + `httpx` + `bs4`/`lxml`, no browser. `list` fills every field from
the endpoint (title, dates, venue, artists, description, poster); `detail` re-reads one page and
never returns an empty string for a field the listing had.
