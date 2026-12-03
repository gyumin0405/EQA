---
name: venue-art-map
description: "Harvest Seoul exhibitions from art-map.co.kr listing."
version: 1.0.0
author: Hermes Agent
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [Scraping, Korean, Exhibitions, Seoul, Portal]
---

# ARTMAP (art-map.co.kr) exhibition listing

## When to use

`https://art-map.co.kr/exhibition/new_list.php?type=ing` — a nationwide Korean
exhibition portal (many venues, not one museum). The script keeps Seoul only and
never needs a browser:

```
python extract.py list            # JSON list, all current + upcoming Seoul shows
python extract.py detail <url>    # JSON object for one exhibition page
```

## How the site is built

Plain PHP, server-rendered, with an **infinite-scroll XHR** for the rows.

- The listing page `new_list.php?type=ing` is a **shell**: its `#main_exh` div is
  empty in the raw HTML (the browser fetches row 1 itself), so scraping the page
  HTML yields nothing. All rows come from
  `POST https://art-map.co.kr/data/new_exhibition.php`.
- Body (form-encoded): `start`, `wrap`, `type`, `area`, `cate`, `od`, `v_cnt`,
  `online`.
  - `start` is the row offset, starting at **0** for the first page and advancing
    by **4** per page; `wrap` is the page number, starting at 1 and advancing by 1.
    (`start = (wrap - 1) * 4`.)
  - `type`: `ing` = 현재전시, `exp` = 예정전시, `end` = 지난전시. **Use `ing` plus
    `exp`**; never `end`.
  - `area`: `1` = 서울, `0` = 전국 (2 경기·인천, 3 부산·울산·경남, 4 대구·경북,
    5 광주·전라, 6 대전·충청·세종, 7 제주·강원). Filter at the source with `area=1`.
  - `od`: `0` 최신순 (the default listing order), `1` 종료순, `2` 인기순. Keep 0 so the
    output order matches what a visitor sees.
  - `cate=` empty = all genres; `online=0`, `v_cnt=0` as the page sends them.
- Response is an HTML fragment: `<div class='wrap'>` blocks of 4 items, each
  `<a href='view.php?idx=NNN'>` + `<img src='…_thumb.jpg'>` +
  `<span id='ttl_N'>title</span><br/><span>venue/region</span><br/><span>2026.10.17 ~ 2027.02.14</span>`.
  Note the **single quotes** in the fragment (the server-rendered page uses
  double quotes — don't copy a regex from one to the other).
- **End of paging:** the last page returns fewer than 4 items and the next call
  returns an **empty body** (`''`) — not `end`. `end` is only returned when the
  very first page has no matches at all (e.g. `type=exp` today). Stop on either.
- Detail page: `https://art-map.co.kr/exhibition/view.php?idx=NNN`, fully
  server-rendered, no JS needed.

## Fields on the detail page

| field | where |
|---|---|
| title | `.container > div` (the first div under `.container`) |
| 기간 | `#view_table` row whose `th` is `기간`, text `2026-10-17 - 2027-02-14` |
| 장소 | same table, `장소` → `소마미술관/서울` (the part before `/` is the venue name) |
| 주소 | same table, `주소` → full street address |
| 작가 | same table, `작가` (often empty; also in `.aut_wrap_other`) |
| description | `.info_wrap pre` — the exhibition's own intro, **often empty** |
| poster | `.img_wrap img` (the hero image, left column) |
| extra images | `.info_wrap .img_list img` (gallery shots, not posters) |

There is **no usable `og:image`**: every page carries the site-wide
`https://art-map.co.kr/img/artmap.png`. Read the poster from `.img_wrap img`.

## Poster

The listing thumb is the poster with `_thumb` appended before the extension:
`…/exhibition/<hash>_thumb.png` in the fragment, `…/exhibition/<hash>.png` on the
detail page. Both files have the same byte size (the site does not actually
downscale). The Jev judge adopted the `.img_wrap` hero for all checked shows, so
`list` can emit the thumb URL with `_thumb` stripped and `detail` reads
`.img_wrap img` — they are the same file.

## What each mode fills

| field | `list` | `detail` |
|---|---|---|
| `title`, `page_url`, `venue`, `start_date`, `end_date`, `poster_url` | yes, from the fragment | yes |
| `artists` | `[]` | from the `작가` row / `.aut_wrap_other`, split on commas |
| `description` | `""` | text of `.info_wrap pre`, HTML stripped |

`list` makes ~7 XHR calls (21 Seoul rows) and never touches a detail page; a
re-check costs about 1 s.

## Selection rules used by the script

- Ask the endpoint for `area=1` (Seoul) — do not fetch nationwide and filter.
- Also drop any row whose `venue/region` suffix is a region other than `서울`
  (the endpoint occasionally returns a Seoul-area venue with no suffix at all;
  keep those).
- Drop rows whose `end_date` is before today in Seoul
  (`datetime.now(timezone(timedelta(hours=9)))`) — a UTC runner would otherwise
  drop shows that end today.
- Query `type=ing` and then `type=exp`, concatenated in that order, deduped by
  `idx`. Today `exp` is empty on the site, so the feed is all 현재전시.

## Pitfalls

- **Do not scrape `new_list.php` for rows.** The page HTML contains zero
  `view.php?idx=` links; the `#main_exh` div ships empty and jQuery fills it.
- **Paging starts at `start=0&wrap=1`**, not `start=4&wrap=2` — the page's hidden
  `check_2` starts at 0 and the first XHR asks for rows 0–3.
- The fragment's `end` sentinel only appears on an empty *first* page; a mid-list
  empty body is the normal terminator. Handle both or the loop won't stop.
- Some detail pages store the intro **HTML-escaped twice** (`&lt;p&gt;&lt;span&gt;…`):
  `html.unescape` the `pre` contents *before* stripping tags, otherwise the
  description comes out as raw markup.
- Five of eight sampled Seoul shows have an **empty** `.info_wrap pre` — the
  portal simply has no intro for them. Save `""`; do not substitute the listing
  title or invent text.
- Title can contain `<상설전>` style entities — unescape the fragment before
  emitting.
- `area=0` (전국) includes online-only shows with an empty `venue/region` and no
  coordinates (e.g. idx 32875); `area=1` excludes them.
- Poster files live on `media.art-map.co.kr/art-map/public/upload/YYYY/MM/exhibition/`;
  `/art-map/public/upload/…` on `art-map.co.kr` is the same file. Use the media
  host.
- Every page also carries Kakao map scripts, AdSense and a login/inquiry modal;
  ignore all `img` tags outside `.img_wrap` / `.info_wrap .img_list`.

## 2026-11-16 snapshot

`type=ing&area=0` = 58 rows over 15 pages; `area=1` = 21 rows over 7 pages;
`type=exp` empty for both areas. Saved the first 8 in listing order (idx 32829,
32828, 32817, 32810, 32808, 32800, 32791, 32412); 8/8 posters adopted from
`.img_wrap img`.
