# Claude instructions for this repository

Read this first in every session. It exists so a fresh session (for example after
the daily session refresh) starts with the full context.

## What lives where

| System | Where | What it does |
|---|---|---|
| **Wild Moto Intelligence** (this repo, `wild-moto-intelligence/`) | GitHub `FreshGuardUK/freshguard-privacy`, branch `claude/wild-moto-intelligence-qj1ios` | Deterministic monitoring of official manufacturer sources (Honda, Yamaha, Triumph UK so far): model ranges, prices, specs, colours, press releases; findings review dashboard; spec exports. FastAPI + SQLite + React. |
| **DealerWebs Website Audit app** | Local Claude Code session "Wild Moto Intelligence development" on the user's PC (DESKTOP-VE6A3NE), not in this repo | Dealer website audits (e.g. Marriott Motorcycles), health score, banners, news, DealerWebs CMS integration. A cloud session **cannot** see its files, database or CMS credentials. |
| `README.md`, `privacy-policy.html` (repo root) | Unrelated FreshGuard files | Leave untouched. |

If the user mentions the Marriott audit, CMS records or audit history, that data is
in the local app, not here. Say so instead of guessing; do not fabricate audit data.

## Start of session checklist

1. Read `wild-moto-intelligence/PROGRESS.md` (decisions, verified sources, next steps).
2. `git fetch` and check for new branches (the local app may have been pushed).
3. Backend tests: `cd wild-moto-intelligence/backend && .venv/bin/python -m pytest`
   (create the venv with `../install.sh` if missing).

## Hard rules (from the user's briefs)

- Routine monitoring must never call a paid AI API. `wmi.monitor`, `wmi.adapters`,
  `wmi.net`, `wmi.extract` must not import `wmi.ai` (a test enforces it).
- Never invent source URLs, specifications, prices, availability, news dates, CMS
  records or test results. Unverifiable → label it *unverified*.
- Never publish, enable, delete or modify live DealerWebs CMS records without the
  user's explicit approval. Read-only research on public sites is allowed.
- Respect robots.txt and rate limits; honest User-Agent; never bypass bot protection,
  logins or paywalls. Do not guess undocumented API endpoints.
- No paid APIs, subscriptions or heavy new dependencies without asking.
- British English in everything user-facing.
- The user is a graphic designer, not a developer: explain in plain language.

## DealerWebs content formats (from the user's Drive: "DealerWebs Fantic Bike Workflow Prompt")

- Specification layout: **Label** (bold), line break, value; blank line between specs.
- Descriptions: intro paragraph, main heading, feature sections with headings in capitals;
  no external links or citations.
- Images: 1280 × 720 JPG on pure white, bike centred, wheels/handlebars never cropped;
  filenames lowercase-hyphenated `brand-model-colour.jpg`, zip `brand-model-images.zip`.

## Cloud environment

The cloud environment `freshguard-privacy` allow-lists the manufacturer and dealer
hosts used so far (Honda, Yamaha, Triumph, Kawasaki UK, Suzuki UK, Marriott). Adding a
manufacturer in a cloud session needs its host allow-listed first.

## Conventions

- Commit messages end with the attribution lines given in the session's system reminder.
- Keep `PROGRESS.md` updated at the end of every session.
- Windows is the target platform: keep `.bat` files CRLF (see `.gitattributes`).
