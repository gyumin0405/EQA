---
name: venue-neolook
description: "Harvest Seoul exhibitions from neolook.com archives."
version: 1.0.0
author: Hermes Agent
license: MIT
platforms: [windows, linux, macos]
metadata:
  hermes:
    tags: [EQA, Scraping, Exhibitions, Korean, Seoul, HTML]
    related_skills: [venue-skill-author]
---

# 네오룩 neolook.com exhibition archive

## When to use

`https://neolook.com/archives/202611` — 네오룩(이미지올로기연구소), a nationwide Korean
exhibition portal: one article per show, filed by month, written by the venue or
by neolook's own editor. Many venues; this skill keeps Seoul only.

```
python extract.py list           -> JSON list, every current + upcoming Seoul exhibition
python extract.py detail <url>   -> JSON object for one exhibition page
```

`list` is 1 listing request + 1 request per listing row (98 today) in a pool of
6: ~1.3 s, 40 Seoul exhibits kept. `detail` is one request, ~0.3 s.

## How the site is built

Server-rendered **Phoenix (Elixir)** site — plain HTML, no JSON/XHR endpoint.
`/archives.json`, `/api/archives` (401), `?format=json` and `?page=2` are all
dead ends. Do not look for an API; parse the HTML.

**Listing**: `GET /archives` is one page that already splits rows by date into
seven `<h2>` sections:

| section | keep? |
|---|---|
| `● upcoming … solo 个展` / `… group 群展` | yes |
| `● current 進行 solo` / `… group 群展` | yes |
| `● events …` (행사·공모) | no |
| `● journal …` (정간물 목차) | no |
| `● now&new` | no |

Because the site itself decides current vs upcoming, **no month arithmetic is
needed** — `/archives` is always "today", so a re-check never has to know which
month it is. (`/archives/202611` gives only that month's uploads and is *not*
what the script reads; it stays valid as the source address because the app
only uses the source for identity.)

Each row is `a[href^='/archives/']` whose href matches `/archives/\d{8}[a-z]?`
(8-digit date + optional letter for a second show that day), containing:

```html
<img data-src="/archives/2026110301a.jpg">     <!-- 60px thumb, lazysizes placeholder -->
<ul><li class="text-bright-red" title="양해영展 / …">…</li>   <!-- artist/title line -->
    <li title="파랑의 변주 / VARIATION OF BLUE">…</li>        <!-- show title -->
    <li>2026_1103 ▶ 2026_1122</li>                            <!-- period -->
    <li title="@ 스페이스 성북 | SPACE SEONGBUK">…</li></ul>   <!-- venue -->
```

**Detail**: `/archives/<slug>`. The article is `div.document` — a centred header
div, then `<p>`/`<dl>` body:

- `h1` = title (Korean; the English subtitle is a sibling `h2`/`h3`)
- header `h2 > span.line[2]` = `2026_1103 ▶ 2026_1122 / 월요일 휴관`
- `<address>` = venue line 1, English name, **street address**, tel, links
- `h5` "전시작가" block = artists, `_`-separated, sometimes one name per line
- body `<p>` = the editorial intro; `<dl>` = artwork captions (skip)
- `p.tag` ("Vol.20261103a | …") at the end = skip

## Region: the address is the only place it exists

The listing carries **no region tag** — the site has no region filter anywhere
(no `select`, no query param, `/archives/seoul` is a 404 page, `/search` is
403). The region appears only as the street address inside `<address>`, e.g.
`서울 마포구 동교로17길 37 2층`. So `list` must read each detail page to filter
Seoul — that is why it fans out. Address line 1 is the venue name; the address
is the first line matching `^(서울|부산|…|제주)(특별시|광역시|…)?\s`. A venue named
*전북도립미술관 서울분관* is in Seoul (it has a 서울 address) — let the address
decide, never the venue name.

## Poster

`og:image` is the poster: `https://neolook.com/archives/<slug>01x.jpg`, and it is
also the first `<img>` of the header `<dl>` (the framed hero copy, 500px wide).
`poster_url` = `og:image`. Body images `…02x.jpg …15x.jpg` are artworks under
the article, never the poster. `judge_posters` adopted `…01x.jpg` for all
checked shows whose first image was a real poster (5 of 8); for the three
poster-less shows (all-artwork pages) it adopted none — the app then keeps the
first image as a fallback poster from `list`.

## Selection rules used by the script

- Rows from the upcoming/current `solo`/`group` sections only (events, journal,
  now&new dropped) — that also drops 공모/공고/학술행사 and magazine issues.
- Also drop a title containing 공모 / 모집 / 학술행사 / 심포지엄 / 포럼 / 워크숍 /
  워크샵 / 강연 / 렉처 / 아카데미.
- Keep only rows whose `<address>` street line starts with `서울`.
- Drop rows whose `end_date` is before today in Seoul. Read the clock as
  `ZoneInfo("Asia/Seoul")`, with a fixed `+09:00` fallback — the app's Python on
  Windows has **no tzdata**, so `ZoneInfo('Asia/Seoul')` raises
  `ZoneInfoNotFoundError`; Korea has no DST, so +9 is exact.
- Output order = listing order (the page's own order), upcoming first.

## What each mode fills

| field | `list` | `detail` |
|---|---|---|
| `title`, `page_url`, `venue`, `start_date`, `end_date`, `artists`, `poster_url` | yes | yes |
| `description` | `""` — left to `detail` (the intro runs to 5 kB) | body `<p>` text, newline-joined |

`list` already fetches each detail page for the address, so every other field
is filled from that same response; only the long `description` is emptied, and
the app calls `detail` for shows it has not seen.

## Pitfalls

- **Dates are `2026_1103`, not `2026_11_03`** — one underscore after the year,
  then MMDD. `(\d{4})_(\d{1,2})_(\d{2})` matches nothing and silently yields
  empty dates; use `(\d{4})_(\d{2})(\d{2})`.
- The header's first `▶` line is the show's period; later `▶` lines are
  관람시간 blocks that can list a *different* run (순회展: `2026_0901 ▶ 2026_1107`
  in one venue, `2026_1107 ▶ 2026_1214` in another). Take only the first.
- Row `▶ 2026_1103` with no start = a show already running; leave `start_date`
  empty rather than inventing one.
- The listing thumb is `data-src` (lazysizes), and `src` is
  `/images/placeholder-120x120.png` — read `data-src` first.
- `h1` is often only the Korean title; the English title is a separate `h2`. Do
  not join them into one title.
- Group shows have no `전시작가` block; fall back to the `○○展 / ENG / …` header
  span, which holds only the group/solo label (e.g. `김세이展`), not a full cast.
- `<address>` sometimes wraps `관람시간` (unclosed tags) — take line 1 only.
- Without any UA the listing returns **200 with a 0-byte body**, so always send
  headers; a normal Chrome UA + `Referer: /archives` gets 200.
- Trailing slash on a detail URL 404s — keep the URL exactly as on the listing.

## 2026-11-01 snapshot

`/archives`: 98 rows in the upcoming/current sections → 40 Seoul exhibitions
(2 of them already ended and dropped). `list` 1.3 s; `detail` 0.3 s. Saved the
first 8 in listing order; judge adopted posters for 5 (all `…01x.jpg`).
