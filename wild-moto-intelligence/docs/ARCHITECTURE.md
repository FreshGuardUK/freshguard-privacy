# Architecture

## Overview

```
 ┌──────────────── Browser (dashboard, React + TypeScript) ────────────────┐
 │  Overview · Manufacturers · Intelligence · Dealerships · Content Studio │
 │  Technical Specifications · Source Library · Settings                   │
 └───────────────────────────────▲─────────────────────────────────────────┘
                                 │ JSON over HTTP, same origin (127.0.0.1:8765)
 ┌───────────────────────────────┴─────────────────────────────────────────┐
 │ FastAPI app (wmi.main)  ── LocalOnly middleware (Host + Origin checks)   │
 │   api/monitoring  api/findings  api/catalogue  api/admin                │
 │                                                                         │
 │   ScanExecutor (thread pool) ◄── MonitorScheduler (APScheduler)         │
 │          │                         • dispatch due sources every 5 min   │
 │          ▼                         • weekly comprehensive re-scan       │
 │   monitor.scanner ──► adapters.* ──► net.fetcher ──► official websites   │
 │          │               │             (SSRF guard, robots, rate limit, │
 │          │               ▼              retries, conditional requests)  │
 │          │          extract.* (normalise, model year, sitemap/feed,     │
 │          │                     price & spec parsing)                    │
 │          ▼                                                              │
 │   monitor.diff → monitor.classify → monitor.catalogue                    │
 │          │                                                              │
 │          ▼                                                              │
 │   SQLite (SQLAlchemy 2, Alembic migrations)       ai.guard (OFF; never  │
 │                                                   imported by monitor)  │
 └─────────────────────────────────────────────────────────────────────────┘
```

## Key design decisions

The decision log with rationale is in [PROGRESS.md](../PROGRESS.md#architectural-decisions-keep-these-stable-unless-deliberately-revisited).
Highlights:

* **Deterministic monitoring.** `wmi.monitor`, `wmi.adapters`, `wmi.net` and
  `wmi.extract` never import `wmi.ai` — enforced by `tests/test_system.py`.
* **Adapters are pure.** An adapter receives a `ScanContext` (source info + a
  per-scan fetch session) and returns `ExtractedItem`s, normalised text and the
  raw documents. It never touches the database.
* **Items, not pages.** Change detection compares extracted items field by field.
  Page text is versioned for evidence, and only drives findings for text adapters.
* **Baseline first.** A source's first successful scan stores data but raises no findings.
* **Fail safe.** Empty extraction, sudden large item drops, robots blocks and
  network errors never alter stored data; they mark the source unhealthy and
  back off (1 h, 2 h, 4 h … up to the source's schedule).
* **Evidence everywhere.** Each finding stores named evidence rules, the source
  URL, the item URL, and links to the stored snapshot versions (raw bytes,
  gzip-compressed, downloadable from the dashboard).

## Scan pipeline (`wmi.monitor.scanner`)

1. Create a `scans` row (`running`), load stored validators (ETag / Last-Modified)
   and known item keys. A per-source lock prevents concurrent scans of one source.
2. Run the adapter through a `FetchSession`:
   * URL guard → robots.txt → per-host rate limiter → GET with retries;
   * conditional headers are sent only after a baseline exists; if a server errors
     on them (verified: Triumph UK returns HTTP 500), the request is repeated
     unconditionally and conditional requests are disabled for that URL.
3. Outcomes: `not_modified` (304), `error`/`blocked` (failure path), or results.
4. Compute an items hash and a text hash; a new **snapshot version** is stored only
   when the versioned content changed.
5. Diff stored items against the new ones (`added`, `modified`, `returned`);
   count absences (`missing` → `removed` after N scans).
6. Classify each change into categories with confidence + evidence.
7. Update the **catalogue** (models, aliases, years, colours, spec values) and
   collect specification conflicts between sources.
8. Insert findings, de-duplicated by a SHA-256 of
   `(source, category, item, field, previous value, new value)`.
9. Save validators, update source health and `next_scan_at`.

## Data model (main tables)

| Table | Purpose |
|---|---|
| `manufacturers` | Name, allowed domains (SSRF allow-list), notes |
| `sources` | One official URL + adapter + JSON config, market, schedule, provenance (verified, note, extraction method), health |
| `scans` | Every execution: trigger, status, timings, requests, bytes, counts, error, readable log |
| `snapshots` / `snapshot_documents` | Stored versions: normalised text, extracted items, raw documents (gzip) |
| `source_items` | Current state of every extracted item per source (active / missing / removed) |
| `findings` | Categorised changes with previous/new values, evidence, confidence, UK relevance, review status |
| `models`, `model_aliases`, `model_years`, `colour_options`, `spec_values` | Central catalogue with per-source provenance; superseded spec values kept (`current=false`) |
| `dealerships` | Dealer sites, brands, in-scope paths (audits: Phase 4) |
| `ai_usage`, `app_settings` | AI ledger (empty unless AI is enabled and used) and settings |
| `http_cache` | Per-source conditional-request validators and support flag |

Migrations live in `backend/wmi/migrations/versions/` and run automatically at
start-up. `tests/test_system.py` checks that the migrations exactly match the ORM models.

## Moving to PostgreSQL later

Set `WMI_DATABASE_URL=postgresql+psycopg://user:pass@host/db` (install `psycopg`),
start the app once to run the migrations, then copy data across (e.g. with a
small SQLAlchemy script or `pgloader`). Timestamps are stored as naive UTC on both
engines (`UTCDateTime`), JSON columns use the portable SQLAlchemy `JSON` type, and
there are no circular foreign keys. The built-in backup feature is SQLite-only.

## Security

* Bound to 127.0.0.1; Host-header check (DNS-rebinding defence) and Origin check
  on state-changing requests (CSRF defence).
* All outbound URLs pass the SSRF guard (scheme, port, credentials, domain allow-list,
  private-address rejection), including every redirect hop.
* XML parsed with entity resolution and network access disabled (no XXE).
* Raw evidence is served as `text/plain` attachments; exported HTML is generated
  with escaping and validated (no scripts, event handlers or inline styles);
  CSV exports neutralise spreadsheet formulas.
* API keys go to the OS credential store via `keyring` and are redacted from logs.
* Parameterised queries throughout (SQLAlchemy ORM).
