# Wild Moto Intelligence — Progress Log

This file is the hand-over record between development sessions. Update it at the
end of every session.

## Current status (end of session 2 — 2026-12-17)

**Phase 1 (foundation) is complete and the first slice of Phase 2 (real monitoring
for Honda, Yamaha and Triumph UK) is working against the live websites.** The
authoritative implemented / partial / planned table is in `README.md` → *Feature status*.

### Verified in this session

| Check | Result |
|---|---|
| Backend unit/integration tests (`pytest`) | **137 passed**, 11 deselected live tests |
| Live tests against real sites (`pytest -m live`) | **11/11 passed** (all seeded sources fetched and extracted) |
| Playwright end-to-end (`npm run e2e`) | **3/3 passed** — add test source → baseline → change detected → version diff → evidence review → export; dealership; backup; theme |
| Frontend typecheck + production build | Passed (TypeScript 7, Vite 8) |
| Real scans, 3 passes over all 11 sources | Pass 1 baseline; passes 2–3 **unchanged** (no false positives). Yamaha product data answered 304 to ETag. |
| Fresh install from a clean copy (`install.sh`, Linux) | Passed: pinned requirements, build, DB init, app serves dashboard |
| Windows scripts (`install.bat`, `start.bat`, `wmi.bat`, `scripts\register-startup-task.bat`) | **Not executed** — no Windows/PowerShell in the dev environment. Same steps verified via `install.sh`. |

### Real-world defects found and fixed by live testing

1. Compressed responses were decompressed twice (`DecodingError` on every gzip site) — fixed + regression test.
2. Yamaha adapter sent its conditional request on the page model instead of the product data (could hide price/spec changes) — fixed.
3. Triumph UK returns HTTP 500 to `If-Modified-Since` — fetcher now falls back and disables conditional requests per URL (migration 0002).
4. Colour observations from two sources collided on a unique constraint — now unique per source (migration 0003).
5. Spec values differing only by spacing (`810mm` vs `810 mm`) were flagged — now normalised.
6. Headline years such as "EICMA 2026" were read as model years — headline rules now require the year to qualify a model/range.

## Architectural decisions (keep these stable unless deliberately revisited)

| # | Decision | Why |
|---|----------|-----|
| D1 | Python 3.11+ / FastAPI / SQLAlchemy 2 / Alembic / SQLite (WAL) | Brief's preferred stack; zero-admin on Windows; PostgreSQL path open. |
| D2 | Routine monitoring is 100 % deterministic. `wmi.monitor`, `wmi.adapters`, `wmi.net`, `wmi.extract` never import `wmi.ai`. | Non-negotiable zero-AI-cost requirement; enforced by `tests/test_system.py`. |
| D3 | Adapters registered by key and configured per source with JSON `config`. | New manufacturers without core rewrites. |
| D4 | Item-level change detection; first scan is a baseline (no findings). | Avoids flooding the review queue. |
| D5 | Confidence = label from named evidence rules, never an invented percentage. | Brief §4. |
| D6 | APScheduler dispatch job every N minutes; schedule state (`next_scan_at`) in the DB; weekly comprehensive re-scan without conditional requests. | Restart-safe, no pickled job store. |
| D7 | robots.txt per RFC 9309 (4xx = allow, 5xx/unreachable = disallow), Crawl-delay honoured, honest User-Agent, no anti-bot evasion. | Brief §3/§12. |
| D8 | SSRF guard on every request and redirect hop; per-manufacturer domain allow-lists. | Brief §12. |
| D9 | Snapshot stored only when versioned content changes; every scan recorded with a readable log. | History + evidence without unbounded growth. |
| D10 | React + TypeScript dashboard served by FastAPI from `frontend/dist`; bound to 127.0.0.1; Host/Origin checks. | One process; not exposed. |
| D11 | Secrets via `keyring` (Windows Credential Manager); redacted from logs; never in DB/config. | Brief §12. |
| D12 | Yamaha product data: follow only the `hyperdriveEndpoint` the page model advertises; never construct/guess API calls. | Respect site terms/access intent. |
| D13 | Empty extraction or >50 % item drop = failure/warning; data untouched; removals need N consecutive absences (default 2). | No false "discontinued" floods on redesigns or partial pages. |
| D14 | Spec values are versioned (`current` flag); cross-source disagreements raise `spec_conflict`; exports refuse to merge sources. | "Never silently overwrite conflicting specifications." |

## Verified sources (checked live on 2026-11-21)

See `backend/wmi/seed_data/manufacturers.json` (each source carries its own
`verification_note`) and `docs/ADAPTERS.md` → *Manufacturer notes*.

Cloud development environment: a dedicated environment `freshguard-privacy` was
created allowing `www.honda.co.uk`, `hondanews.eu`, `www.yamaha-motor.eu`,
`hyperdrive.yamaha-motor.eu`, `www.triumphmotorcycles.co.uk`, `www.triumphmotorcycles.com`.
Adding more manufacturers in a cloud session requires allow-listing their hosts
first. (On the user's Windows PC no such restriction exists.)

Known not-usable: `https://www.honda.co.uk/motorcycles/ride-with-us/news.html`
301-redirects to `justride.honda.co.uk` (not allow-listed).

## Next steps (prioritised)

1. **Back up the DealerWebs audit app**: from its local session, push it to a private GitHub repo
   (exclude database, `.env`, CMS credentials). It currently has no off-machine copy we know of.
2. **Kawasaki and Suzuki UK adapters** (Marriott's brands; hosts allow-listed, robots.txt checked).
3. **News commercial relevance scoring** (offers/finance/UK prices/new models first; racing and
   corporate last) with offer amount/APR/expiry extraction and a stated reason per story.
4. DealerWebs product images (1280×720 white canvas, bike centred, wheels never cropped;
   watermark needs the user's SVG) — naming rules already implemented.
5. Connect the audit app to Wild Moto Intelligence's API (manufacturer data crawled once,
   reused for every dealer) instead of each crawling manufacturers separately.
6. Daily digest (new findings, live offers, next most valuable task).
7. Email notifications (SMTP via keyring).

## Session log

### Session 2 — 2026-12-04 and 2026-12-17
- GitHub access fixed by the user; both session-1 commits pushed.
- The DealerWebs Website Audit app (Marriott audit, CMS integration) lives in a **local** Claude
  Code session on the user's PC ("Wild Moto Intelligence development"); a cloud session cannot
  reach it. Remote Control folder sharing is listed but "not available" (Claude desktop app likely
  needs updating). See repo-root `CLAUDE.md`.
- Environment allow-list extended: `www.marriottmotorcycles.com`, `www.kawasaki.co.uk`,
  `bikes.suzuki.co.uk` (robots.txt read: Kawasaki sitemap `sitemap-index.xml`, Suzuki
  `sitemap-bikes.xml`, Marriott disallows `/*?`, `/ajax/`, `/admin/`). No crawling done yet.
- Added `CLAUDE.md` handover at the repo root.
- Health: one failed scan → **warning**; error after `failures_before_error` (2) consecutive.
  Fixed sources staying amber after recovering.
- Automatic daily backups (keep 14, manual never pruned) and weekly full re-scan, both via an
  hourly catch-up job (PCs are often off at night). SQLite handles now closed (Windows locks).
- **GitHub Actions CI** (`.github/workflows/wild-moto-intelligence.yml`): Windows runs
  `install.bat`, tests, `wmi.bat`, `start.bat` + dashboard check; Linux runs install, tests, E2E.
  First run **caught a real bug**: database setup crashed on every Windows install
  (`invalid interpolation syntax`, drive-letter colon rendered as `%3A`). Fixed + regression test.
  Second run: **Windows 149 passed, all steps green; Linux tests + E2E green.**
- **DealerWebs CMS specification format** (`wmi/dealerwebs.py`), from the user's Drive doc
  "DealerWebs Fantic Bike Workflow Prompt": 22 standard fields, house layout, values verbatim,
  weight qualifiers kept, unpublished → "not confirmed". Honda/Triumph/Yamaha each map 21/22.
  Dashboard panel with per-field copy buttons and DealerWebs image file names.
- Live re-scan (17 Dec) detected a **real change**: Triumph added a "Standard Equipment" list to
  the UK Trident 660 page (classified *equipment*, high confidence, official UK).

### Session 1 — 2026-11-21
- Inspected environment; manufacturer hosts were blocked by the cloud network policy → created a dedicated environment and allow-listed the official hosts.
- Probed and verified real source structures; saved trimmed fixtures.
- Built backend (collection, adapters, detection, catalogue, scheduler, API, backups, AI guardrails), dashboard, tests, docs, scripts.
- Ran live scans (3 passes), live tests, E2E tests and a clean-copy install (results above).
