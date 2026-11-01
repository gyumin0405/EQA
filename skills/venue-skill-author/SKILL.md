---
name: venue-skill-author
description: "Use to learn an exhibition source for the EQA app."
version: 1.0.0
author: EQA
license: MIT
platforms: [windows, linux, macos]
metadata:
  hermes:
    tags: [EQA, Scraping, Exhibitions, Korean]
    related_skills: [web-catalogue-harvesting, blocked-page-recovery]
---

# Venue skill author (EQA)

You learn one exhibition source so the EQA app can re-check it **without you**. What you leave
behind is a skill `venue-<slug>` whose `scripts/extract.py` the app runs on a schedule. The
saving, judging and approving belong to the app; you reach it only through the `mcp__eqa__*` tools.

## When to use

The task names a source address and a skill `venue-<slug>` to create (learn), or a broken skill to
fix (repair).

## Procedure

1. **Probe before scraping.** Load the page in the browser once. Look for the JSON/XHR endpoint
   behind the listing first (inline JS `.ajax`/`fetch`, Next.js RSC payload, `/api/` paths). An
   endpoint usually carries every field and the poster; it turns a minutes-long browser crawl into
   one request. Fall back to server-rendered HTML with httpx + BeautifulSoup. Use the browser to
   discover, not to harvest.
2. **Current and upcoming only.** Skip past exhibitions, performances, screenings, lectures,
   workshops, open calls and magazine issues. For a portal, skip anything outside Seoul (the venue's
   street address decides).
3. **Save from each exhibition's own detail page** with `mcp__eqa__save_exhibition`, at most the
   number the task allows, in listing order. Never save from a listing page: a listing mixes
   exhibitions. Copy the intro text verbatim as `description`. Dates `YYYY-MM-DD`; leave a date
   empty when the page does not print it. Set `period_from_image` when you read dates off a picture.
4. **Posters:** for each saved exhibition call `mcp__eqa__judge_posters(exhibition_id, page_url,
   image_urls)` with the detail page's large images in page order (og:image first). Do not judge
   posters yourself and do not call vision for it. Note **which field or page location** the
   adopted posters come from; the script must read the poster from there.
5. **Write the skill** with `skill_manage`:
   - `create` with name `venue-<slug>` and **no category** (it must sit at the top level of the
     skills directory). The description must be **60 characters or fewer**, one sentence.
   - `write_file` `scripts/extract.py` following the contract below.
   - SKILL.md body: how the source is built (endpoint or selectors, paging, filters), where the
     poster is, pitfalls you hit.
6. **Debug one item first, then the whole list.** Run the script yourself with the terminal only
   to debug; keep scratch files in the current working directory.
7. `mcp__eqa__test_site_script(source_url, skill_name)` until `ok` is true, then
   `mcp__eqa__register_skill(source_url, skill_name)`.
8. Report: how the source works, saved count, posters adopted, test result.

## Script contract (`scripts/extract.py`)

```
python extract.py list            -> stdout: JSON list of EVERY current and upcoming exhibition
python extract.py detail <url>    -> stdout: JSON object for one exhibition page
```

- Each exhibition: `{"title", "page_url", "venue", "start_date", "end_date", "artists",
  "description", "poster_url"}`. Dates `YYYY-MM-DD` or `""`. `page_url` is the exhibition's own
  page, the same address you saved.
- `list` must be **cheap**: one pass over the listing or endpoint, no per-item detail requests
  unless the listing itself has no title/URL. Fill whatever the listing already carries. The app
  calls `detail` only for exhibitions it has not seen, so a re-check takes seconds.
- `detail` returns every field for one page, including `description` and `poster_url`.
- Allowed imports only: the standard library modules for text, dates, json, re, html, urllib,
  concurrency and time, plus `httpx`, `bs4`, `lxml`. **No `os`, `subprocess`, `pathlib`, `open()`,
  `eval`/`exec`.** The app refuses scripts that use them.
- stdout carries only the JSON; logs go to stderr (`print(..., file=sys.stderr)`). Finish within
  120 s (`list`) and 60 s (`detail`). Send a browser-like User-Agent and a Referer.
- The app runs the script with its own Python (3.14) in UTF-8 mode; do not depend on the console
  encoding.

## Pitfalls seen on real sources

- Two copies of one poster (og:image original and a framed body copy) and "related exhibitions"
  posters on the same page: pass all large images to `judge_posters`; it separates them.
- Some sites have no og:image at all (SeMA): the poster is the detail hero image.
- Korean slugs appear percent-encoded in some places and plain in others; either is fine, the app
  normalises them.
- Portals list nationwide; artbava's `tags[0]` is the region. Filter by Seoul in the script when the
  source exposes it.
- An end date with no start date is fine: leave the start empty.
- **Listings filed by month** (네오룩 `archives/YYYYMM`, 서울 관광 포털 `selectedMonth=YYYYMM`): the
  script computes this month (and next month, for upcoming shows) from today's date in Seoul
  (`datetime.now(timezone(timedelta(hours=9)))`). Never hard-code the month of the day you learned it.
- **Filter at the source when it can:** if the listing has a region, category or "current" filter
  in its URL or endpoint, use it in the script (Seoul only, exhibitions only, current + upcoming)
  instead of fetching everything and filtering afterwards.
- **`list` must never fan out to detail pages.** When the listing row already carries title, URL, venue, dates and poster, emit them and leave `description` / `artists` empty — the app fetches `detail` only for exhibitions it has not seen yet. A `list` that re-reads every detail page is the most common way a working skill turns slow and rate-limited.
- Cut-off dates are Korean dates: compare `end_date` with today in Seoul, not the host clock, or a UTC runner drops shows that end today. Use `timezone(timedelta(hours=9))` (Korea has no daylight saving); `zoneinfo` fails on Windows, which ships without tzdata.
- `skill_manage create` refuses descriptions over 60 characters.
