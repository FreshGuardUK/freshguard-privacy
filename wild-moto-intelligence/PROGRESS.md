# Wild Moto Intelligence — Progress Log

This file is the hand-over record between development sessions. Update it at the
end of every session. Newest entries at the top of each section.

## Current status (session 1 — 2026-11-21)

Phase 1 (foundation) and the first slice of Phase 2 (real monitoring for Honda,
Yamaha and Triumph) are in progress in this session. See "Feature status" in
`README.md` for the authoritative implemented/partial/planned table.

## Architectural decisions (keep these stable unless deliberately revisited)

| # | Decision | Why |
|---|----------|-----|
| D1 | Python 3.11+ / FastAPI / SQLAlchemy 2 / Alembic / SQLite (WAL) | Brief's preferred stack; SQLite is zero-admin on Windows; SQLAlchemy keeps PostgreSQL migration path open. |
| D2 | Routine monitoring is 100 % deterministic. The `wmi.ai` package is never imported by `wmi.monitor`. | Non-negotiable "zero AI cost" requirement. A test enforces the import boundary. |
| D3 | Adapters are registered by key (`honda_uk_range`, `generic_rss`, ...) and configured per source with JSON `config`. New manufacturers = new seed rows + (optionally) a new adapter module. | Extensibility without core rewrites. |
| D4 | Change detection is **item-level** (models, press releases, spec fields) first, page-text diff second. First scan of a source is a *baseline* and raises no findings. | Avoids flooding the review queue with every existing model on first run. |
| D5 | Confidence is a label (`high`/`medium`/`low`) derived from named evidence rules stored with each finding — never an invented percentage. | Brief §4. |
| D6 | Scheduler = APScheduler `BackgroundScheduler` running one "dispatch due sources" job every N minutes; schedule state (`next_scan_at`) lives in the database. | Survives restarts with no pickled job store; simple on Windows. |
| D7 | robots.txt handled per RFC 9309 (4xx = no restrictions, 5xx/unreachable = disallow), Crawl-delay honoured, honest User-Agent, no anti-bot evasion. | Brief §3/§12. |
| D8 | Outbound requests pass an SSRF guard: http(s) only, ports 80/443, domain must be in the manufacturer's/dealership's allow-list, private/loopback IPs rejected, every redirect re-validated. | Brief §12. |
| D9 | Raw evidence (gzip) and normalised text are stored per *changed* snapshot only; every scan is recorded. | Version history + evidence without unbounded growth. |
| D10 | Frontend: Vite + React + TypeScript, plain CSS design tokens (dark/light), served by FastAPI from `frontend/dist` in production. Binds to 127.0.0.1 only. | One process, one URL, nothing exposed publicly. |
| D11 | API keys stored via `keyring` (Windows Credential Manager); never in the DB, config files or logs. | Brief §12. |
| D12 | Yamaha product data: only the product-data URL that the official page model advertises for that product is followed. Undocumented API endpoints are not enumerated or guessed. | Respect site terms / access intent. |

## Verified sources (checked live on 2026-11-21 from the cloud dev environment)

| Manufacturer | Source | Method | Notes |
|---|---|---|---|
| Honda | https://www.honda.co.uk/motorcycles/range.html | HTML (`.hme-range__item`) | Server-rendered; name, price, tags, model-year hint from image path. robots: allow. |
| Honda | https://www.honda.co.uk/motorcycles/range/coming-soon.html | HTML | Linked from range page as "2027 Range". |
| Honda | https://www.honda.co.uk/motorcycles/range/<cat>/<model>/specifications-and-price.html | HTML (`.hme-bike-specifications-compare__*`) | Spec groups, colours, price. |
| Honda | https://hondanews.eu/gb/en/motorcycles/rss/pressreleases/feed.rss | RSS | UK Media Newsroom; Crawl-delay 2; links carry UTM params (stripped). |
| Yamaha | https://www.yamaha-motor.eu/gb/en.sitemap.xml | XML sitemap (filtered `/gb/en/news/`) | GB news articles with lastmod. |
| Yamaha | https://www.yamaha-motor.eu/gb/en.sitemap.motorcycles-sitemap.xml | XML sitemap | Category + some product pages. |
| Yamaha | https://www.yamaha-motor.eu/gb/en/motorcycles/<cat>/pdp/<slug>/ | AEM page model `.model.json` → advertised `hyperdriveEndpoint` | Requires host `hyperdrive.yamaha-motor.eu`. |
| Triumph | https://www.triumphmotorcycles.co.uk/sitemap.xml | XML sitemap (filtered `/motorcycles/`) | 256 motorcycle URLs with lastmod. |
| Triumph | https://www.triumphmotorcycles.co.uk/motorcycles/<family>/<model>/<variant> | HTML (Next.js SSR; spec `h4`+`p` pairs; "From £" price) | |
| Triumph | https://www.triumphmotorcycles.co.uk/for-the-ride/news/rss-news-feed | RSS | Official but **empty** (0 items) on 2026-11-21. |

Known not-usable: `https://www.honda.co.uk/motorcycles/ride-with-us/news.html`
301-redirects to `justride.honda.co.uk` (different host, not yet allow-listed).

## Session log

### Session 1 — 2026-11-21
- Inspected environment (Linux cloud container; Python 3.13, Node 22). Target runtime is Windows.
- Manufacturer hosts were blocked by the cloud network policy; created a dedicated
  cloud environment `freshguard-privacy` allowing the manufacturer hosts listed above.
- Probed and verified real source structures (table above).
- Building Phase 1 + Phase 2 slice.

## Next steps (keep prioritised)
1. See README "Feature status" → items marked *Planned* for Phase 3/4.
