# Troubleshooting

Logs: `data\logs\wmi.log` (JSON lines, secrets redacted). Each scan's own log is
in **Source Library → source → Scan history** (click a row).

## Installation

| Symptom | Fix |
|---|---|
| “Python 3.11 or newer was not found” | Install Python from python.org with *Add python.exe to PATH*, open a **new** window, re-run `install.bat`. If `python` opens the Microsoft Store, disable the alias: Settings → Apps → Advanced app settings → App execution aliases. |
| `pip install` fails behind a company proxy | Set `HTTPS_PROXY` (and `PIP_CERT` if your proxy re-signs TLS) before running `install.bat`. |
| “Node.js was not found” | Install Node.js LTS, open a new window, re-run. |
| Dashboard shows “API is running, but the dashboard has not been built” | The `npm run build` step failed or was skipped; run `install.bat` again and read its output. |

## Starting

| Symptom | Fix |
|---|---|
| “Address already in use” / port 8765 busy | Another copy is running (check the task bar), or set `WMI_PORT=8770` in `.env`. |
| Browser does not open | Go to <http://127.0.0.1:8765/> manually. |
| “Host not allowed” (403) | Use `127.0.0.1` or `localhost` in the address bar. The app deliberately rejects other host names. |

## Scans

| Health / error | Meaning | What to do |
|---|---|---|
| **Error — extraction_empty** | The page loaded but no items were found: probably a redesign. Stored data was kept. | Use **Test (dry run)**; if it still finds nothing the adapter needs updating (see ADAPTERS.md). |
| **Warning** — “unusually large drop” | The page returned far fewer items than before (partial page?). Removals were not processed. | Usually resolves on the next scan. |
| **Error — http: HTTP 403 / 429** | The site refused or rate-limited the request. | Wait; the app backs off automatically. The app never tries to bypass bot protection — if it persists, use the site's RSS feed or sitemap instead. |
| **Error — http: HTTP 5xx** | Server-side problem at the manufacturer. | Retries automatically (1 h, 2 h, 4 h…). |
| **Blocked by robots.txt** | The site's robots.txt disallows that URL for automated clients. | Respect it: choose another official source. |
| **Error — guard** | The URL (or a redirect) points outside the manufacturer's allowed domains, or to a private address. | Check the URL; add the official domain to the manufacturer's allowed domains if it is genuinely theirs. |
| **Error — network / timeout** | No connection, DNS failure or a slow site. | Check your internet connection / proxy. |
| Lots of “page updated” findings | `report_updates` is on for a sitemap source. | Turn it off in the source's configuration. |

## Findings

* **No findings after the first scan** — expected: the first scan is a baseline.
* **A model shows “possibly discontinued”** — it was missing from two consecutive
  scans. Check the manufacturer's site; stock or market changes can cause this.
* **Specification conflict** — two official sources disagree. Neither value has
  been overwritten; check the Technical Specifications page and the sources.

## Data

* **Start fresh**: stop the app, move `data\wmi.db*` somewhere else, start the app.
  The verified sources are added again automatically.
* **Database locked** errors: make sure only one copy of the app is running and
  that the data folder is not inside a syncing folder (OneDrive/Dropbox).

## AI

AI is off by default and monitoring never needs it. “No secure credential store”
means the OS keyring is unavailable; on Windows the Credential Manager is used
automatically. Content generation is not implemented in this version.
