# Wild Moto Intelligence

Local, deterministic monitoring of official motorcycle manufacturer sources, with
a review dashboard built for DealerWebs' content workflow.

Wild Moto Intelligence watches official UK manufacturer pages, feeds and sitemaps,
detects **meaningful** changes (new models, model years, prices, colours,
specifications, press releases, possible discontinuations), records the evidence
for each one, and puts them in a review queue. **Routine monitoring never uses AI**
and makes zero paid API calls.

> Version 0.1.0 — Phase 1 (foundation) and the first slice of Phase 2 (real
> monitoring of Honda, Yamaha and Triumph UK), plus the DealerWebs CMS format and
> automatic Windows testing. See [Feature status](#feature-status).

---

## Quick start (Windows)

1. Install **Python 3.11+** from <https://www.python.org/downloads/> — tick *Add python.exe to PATH*.
2. Install **Node.js 20+ (LTS)** from <https://nodejs.org/> (only needed to build the dashboard).
3. Double-click **`install.bat`** (one time; takes a few minutes).
4. Double-click **`start.bat`**. Your browser opens <http://127.0.0.1:8765/>.

Then press **Scan all sources now** on the Overview page. The first scan of each
source stores a *baseline*; findings appear when later scans detect changes.

Full instructions: [docs/WINDOWS_INSTALL.md](docs/WINDOWS_INSTALL.md).
macOS/Linux (development): `./install.sh` then `./start.sh`.

---

## What it monitors today (verified live on 21 Nov 2026)

| Manufacturer | Source | What is extracted |
|---|---|---|
| Honda | UK motorcycle range (honda.co.uk) | 60 models: name, UK price, “New”/licence labels, model year (from official asset paths) |
| Honda | UK “2027 range” coming-soon page | 29 model teaser sections and their text |
| Honda | UK Media Newsroom RSS (hondanews.eu) | Press releases with publication dates; `27YM`-style model years |
| Honda | CBR650R specifications & price | 36 spec rows, colours, price |
| Yamaha | GB news (official GB sitemap) | 506 articles; new ones enriched with title/date from the page data |
| Yamaha | GB motorcycle pages (sitemap) | New product/category pages |
| Yamaha | Ténéré 700 (Low) product data | Model year, colours, 41 specs, licence category |
| Triumph | UK motorcycle pages (sitemap) | 251 pages; new model pages flagged |
| Triumph | UK news (sitemap) | 553 dated articles |
| Triumph | UK news RSS | Official feed (currently empty — kept so new items are caught) |
| Triumph | Trident 660 model page | “From” price, 37 specs, colours |

The other 19 manufacturers in the brief are pre-configured **without** URLs — no
source URL is invented. Add and verify them in the Source Library
([how](docs/ADAPTERS.md#adding-a-new-manufacturer)).

---

## Using it

| Task | Where |
|---|---|
| See monitoring health, open findings, recent scans | **Overview** |
| Configure a manufacturer's allowed domains and sources; scan one manufacturer | **Manufacturer Monitor** |
| Review new models, model years, price/spec/colour changes and press releases; mark reviewed / actioned / dismissed; export a report (HTML, CSV, JSON) | **New Model Intelligence** |
| Record dealerships (brands, in-scope paths) for future audits | **Dealership Audits** |
| Specification tables with provenance, history, conflicts; copy/download CMS HTML or JSON | **Technical Specifications** |
| Every source's provenance, scan history and logs, stored versions with diffs, raw evidence downloads, dry-run tests | **Source Library** |
| Scheduling, AI controls (off by default), backups/restore | **Settings** |

Command line (from the project folder): `wmi.bat sources`, `wmi.bat scan --all`,
`wmi.bat scan --source 3`, `wmi.bat backup`, `wmi.bat restore <file> --yes`.

### How findings are judged

* **First scan = baseline.** Nothing is reported for what already exists.
* **Item-level comparison.** Models, articles, prices, colours and spec rows are
  compared field by field; cookie banners, scripts, navigation, timestamps,
  whitespace and re-ordering are ignored.
* **Confidence is evidence, not a guess.** Each finding lists the rules behind
  its label (official UK source, structured extraction, explicit model-year field,
  price parsed, etc.). *High* = explicit value from an official UK structured
  source; *medium* = inferred or non-UK; *low* = text-only signal.
* **UK relevance** is shown on every finding. Non-UK sources are labelled
  “UK availability unconfirmed”.
* **Discontinuation is cautious.** A model must be missing from two consecutive
  successful scans, and the finding says removal does not by itself confirm
  discontinuation. If a page suddenly loses most of its items, or extraction
  returns nothing, the scan is treated as a failure and no data is changed.
* **Specs are never silently overwritten.** Changes are versioned; disagreeing
  sources raise a *specification conflict* finding.

---

## Feature status

| Area | Status | Notes |
|---|---|---|
| Local launch on Windows (`install.bat`, `start.bat`) | **Implemented & tested on Windows** | Every push runs `install.bat`, the full test suite (149 passed), `wmi.bat` and `start.bat` on a Windows machine via GitHub Actions. |
| Dashboard (8 sections, dark/light) | **Implemented & tested** | Playwright E2E covers the main workflows. |
| Manufacturer & source management, provenance, verification flag | **Implemented & tested** | |
| Honda / Yamaha / Triumph adapters | **Implemented & tested** | Fixture tests on saved real pages + live tests (`pytest -m live`) passed on 21 Nov 2026. |
| Generic adapters (RSS/Atom, sitemap, page text, heading sections) | **Implemented & tested** | Configurable per source without code. |
| Change detection, classification, evidence, dedupe, versions/diffs | **Implemented & tested** | |
| Central model catalogue (aliases, years, colours, spec provenance, conflicts) | **Implemented & tested** | Variants are recorded as separate models when the manufacturer lists them separately. |
| Scheduling (daily/weekly per source, retries/backoff, restart-safe) | **Implemented & tested** | Runs while the app is running; weekly full re-scan catches up after the PC was off; one failed scan shows a warning, repeated failures an error. Optional log-in start task (`scripts\register-startup-task.bat`, not yet tested on Windows). |
| robots.txt (RFC 9309), rate limiting, SSRF protection, local-only binding | **Implemented & tested** | |
| Findings review workflow & reports (HTML/CSV/JSON) | **Implemented & tested** | |
| Backups & restore | **Implemented & tested** | Automatic daily backup (newest 14 kept, manual ones never deleted); SQLite online backup; safety copy before restore. |
| Dealership records | **Implemented & tested** | Add/edit/remove in the dashboard. |
| Dealership website audits & comparison | **Planned (Phase 4)** | Data model and UI placeholder only. |
| AI guardrails (global switch off by default, approval, budget, usage ledger, key storage in OS credential store) | **Implemented & tested** | |
| AI content generation (Content Studio) | **Planned (Phase 5)** | No AI calls exist in this version. |
| DealerWebs CMS specification format | **Implemented & tested** | Standard DealerWebs field list in the house layout (from your Fantic workflow doc), per-field copy buttons, unpublished fields marked not confirmed, DealerWebs image file names. |
| Email notifications | **Planned (Phase 6)** | |
| Further manufacturers | **Planned (Phase 6)** | 19 configured without sources; add once URLs are verified. |
| Playwright browser rendering for JS-only sites | **Planned** | Not needed for the three current manufacturers. |
| PostgreSQL | **Migration path only** | SQLAlchemy + Alembic; tested on SQLite. |

---

## Testing

```
cd backend
.venv\Scripts\python -m pytest              # 149 deterministic tests (saved fixtures, no network)
.venv\Scripts\python -m pytest -m live      # 11 live checks against the real manufacturer sites
cd ..\frontend
npm run build && npm run e2e                # 3 Playwright end-to-end workflows
```

Results from the last development session are recorded in [PROGRESS.md](PROGRESS.md).

## Documentation

* [Windows installation](docs/WINDOWS_INSTALL.md)
* [Architecture](docs/ARCHITECTURE.md)
* [Manufacturer adapters & adding sources](docs/ADAPTERS.md)
* [Backup & restore](docs/BACKUP_RESTORE.md)
* [Troubleshooting](docs/TROUBLESHOOTING.md)
* [Progress log & decisions](PROGRESS.md)

## Data, privacy and etiquette

Everything is stored locally in `data\` (SQLite database, backups, logs). The app
listens on 127.0.0.1 only. It identifies itself honestly
(`WildMotoIntelligence/0.1`), honours robots.txt and Crawl-delay, waits at least
3 seconds between requests to the same site, and never bypasses logins, paywalls
or bot protection.
