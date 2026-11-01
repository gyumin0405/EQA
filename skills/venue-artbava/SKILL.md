---
name: venue-artbava
description: "Harvest Seoul exhibitions from artbava.com/exhibits."
version: 1.0.0
author: Hermes Agent
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [Scraping, Korean, Exhibitions, Seoul, API]
---

# ARTBAVA (artbava.com) exhibition listing

## When to use

`https://www.artbava.com/exhibits` — a national Korean art-exhibition aggregator
(not a single venue). The script has the two modes from the venue-skill-author
contract and never needs a browser:

```
C:/Users/rnrmf/Desktop/EQA/.venv/Scripts/python.exe extract.py list
C:/Users/rnrmf/Desktop/EQA/.venv/Scripts/python.exe extract.py detail <page_url>
```

`list` prints a JSON list of every current/upcoming Seoul exhibition, logs on
stderr, ~5 s for 137 rows (11 listing pages, zero detail requests). `detail`
takes an exhibition page URL — percent-encoded or plain Korean, both work — and
prints one JSON object in ~1 s. No-argument runs print usage and exit 2.

## How the site is built

Next.js App Router (Turbopack build, served by Vercel). No `__NEXT_DATA__`, no
visible JSON-LD — the data comes from a separate Django REST Framework host
discovered in the RSC flight payload embedded in the HTML:

- **List**: `GET https://api.artbava.com/api/exhibits/?page=N` → `{count, next, previous, results[]}`,
  20 per page, 220 items = 11 pages (`page=12` is 404). Ordered newest-start-first.
  **All 220 rows are current or upcoming** (nothing in the list ends before
  today), so the same list also serves the site's archive tab; filter past
  shows by date yourself if you need to.
- **Detail**: `GET https://api.artbava.com/api/exhibits/<slug>/` where `<slug>`
  is the URL path segment of `https://www.artbava.com/exhibits/<slug>`
  (Korean text included, percent-encoded, trailing slash required). The script
  reads the slug back out of the page URL, so it never has to keep a mapping.

Fields (list and detail share most of them):

| field | notes |
|---|---|
| `name` | title |
| `slug` | detail key and page path |
| `start_date` / `end_date` | already `YYYY-MM-DD` |
| `image` | **the poster** — `https://cdn.artbava.com/media/exhibit-img/<file>.jpg` |
| `images[]` | gallery array, `{image, caption}`; usually one entry, same file under `/media/img/` |
| `description` | exhibition's own intro, **HTML** (`<p><span style=…>`), only on the detail endpoint |
| `artists[]` | almost always empty; artist names live in the description text |
| `gallery` | `{name_kr, name_en, address_kr, url, closed_day, opening_hours[], latitude, longitude}` |
| `exhibit_category` | dict `{id, title}`: 전시회 / 아트페어 / 페스티벌 / 문화행사 / 어린이 / 비엔날레 / 스크리닝 / 공모 |
| `tags` | first entry is the region (서울, 경기, 광주, …), then genres (회화, 설치, 미디어아트, …) |
| `ends_days` | human string ("35일 남음", "오픈 예정") — do not parse this, use the dates |

Detail page HTML (`https://www.artbava.com/exhibits/<slug>`) is a client-rendered
shell: the rendered `<img>` is a `cdn.artbava.com/media/xlarge/img/<file>.webp`
and the static meta tag is `og:image` = the same `exhibit-img/*.jpg`. The API
returns both, so no HTML parsing is needed.

## What each mode fills

| field | `list` | `detail` |
|---|---|---|
| `title`, `page_url`, `venue`, `start_date`, `end_date`, `poster_url` | yes (`name`, `slug`, `gallery.name_kr`, dates, `image`) | yes |
| `artists` | `[]` — no artist field in the listing payload | parsed from the description |
| `description` | `""` — the listing payload has no intro text | cleaned HTML of `description` |

The listing rows carry every contract field except `description` and `artists`,
so `list` answers with them empty rather than fetching 137 detail pages (~55 s
and the main source of 429s). The app calls `detail` only for exhibitions it has
not seen, so a re-check costs one pass over 11 pages.

## Selection rules used by the script

- Drop rows whose `exhibit_category.title` is 공모 / 문화행사 / 페스티벌 /
  스크리닝 / 아트페어 / 교육, and any row tagged 퍼포먼스 / 영화 / 교육.
  (`비엔날레` and `어린이` are kept — they are real exhibitions.)
- Drop rows with `end_date` before today in Seoul (`zoneinfo`), not the host's
  local date: a UTC runner would otherwise drop shows that end today.
- Keep only rows whose region tag (or `address_kr` prefix) is `서울`.
- Output order = the API's listing order (the same order as the web listing).

## Poster

`image` is the poster. The Jev judge adopted `exhibit-img/<file>.jpg` for every
checked exhibition; it lives both as the `og:image` meta and as the single
`<img>` on the detail page hero, i.e. the first (and normally only) image in
page order. `images[0].image` (`/media/img/…`) and the rendered `/media/xlarge/…webp`
are equivalent copies of the same artwork — use `image`.

## Pitfalls

- **Rate limiting is the one real trap.** The API answers `429` to bursts.
  Sequential requests are fine; the script keeps one global 0.45 s gap with a
  short bounded backoff (capped at 5 s, 4 tries) and gives up on a page rather
  than stalling past the app's time limit. `list` makes 11 requests, so it is
  nowhere near the limit — do not reintroduce per-item fan-out.
- A `?page=1` right after heavy probing can 429 too — the shared backoff in
  `get_json()` handles it; never `raise_for_status()` on the list call.
- `GET /api/exhibits/<id>/` (numeric) is **404/301**, not redirect-aware — only
  the slug form works.
- Unknown query params (`city=`, `region=`, `area=`, `tags=`, `status=`,
  `ordering=`, `search=`, `limit=`, `expand=`) are silently ignored by the API:
  `count` stays 220 whatever you pass (`category=` is worse — it 500s). Do the
  filtering client-side; don't fight the endpoint.
- The listing page's own filters (분류 / 장르 / 지역) are pure client state —
  clicking them does not change the URL, so a filter URL cannot be copied.
- `artists[]` is empty for nearly every show. Names come from the description:
  lines starting `참여작가` / `참여 작가` / `작가:`, comma-separated, sometimes
  one name per line over the following lines (가나아트 shows).
- Descriptions are HTML with inline `font-size` spans; convert `<br>`/`</p>` to
  newlines, unescape entities, drop tags — otherwise every paragraph collapses
  into one line.
- The page carries a Kakao map with dozens of `kakaocdn.net` tile images and two
  AdSense slots; ignore every `img` that is not on `cdn.artbava.com`.
- `www.` matters for page URLs, `api.` for data; both are https.

## 2026-11-01 snapshot

220 list rows / 137 kept (Seoul, exhibition category, not ended); 145 Seoul rows
before the category filter. Categories present overall: 전시회 206, 비엔날레 4,
어린이 4, 페스티벌 2, 공모 2, 문화행사 2. `list` 5.5 s, `detail` ~1 s,
`test_site_script` ok with `mode=list` and 137/137 posters.
