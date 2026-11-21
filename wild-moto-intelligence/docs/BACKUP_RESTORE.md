# Backup and restore

All state lives in one SQLite database: `data\wmi.db` (with `wmi.db-wal` /
`wmi.db-shm` working files while the app runs). Backups are written to
`data\backups\`.

## Creating a backup

* Dashboard: **Settings → Back up now**, or
* Command line: `wmi.bat backup`

Backups use SQLite's online backup API, so they are consistent even while scans
are running. File names look like `wmi-backup-20261121-223500.db`. Download a
copy from the Settings page to keep it somewhere else (e.g. a network drive).

Recommended: back up before updating the program, and weekly. Old backups can
be deleted by hand from `data\backups\`.

## Restoring

* Dashboard: **Settings → Backups → Restore** next to the backup, or
* Command line: `wmi.bat restore wmi-backup-20261121-223500.db --yes`

What happens:

1. The backup is checked (`PRAGMA integrity_check` and the expected tables).
2. The current database is saved as `wmi-pre-restore-<timestamp>.db` (safety copy).
3. The backup replaces the live database and migrations run, so an older backup
   is upgraded to the current schema.

Restores are refused while scans are running. To restore a backup file that came
from elsewhere, copy it into `data\backups\` first and keep its `wmi-backup-…` name.

## Manual backup (app stopped)

With the app closed you can simply copy `data\wmi.db`. Do not copy it while the
app is running — use the built-in backup instead.

## What is not in the database

* API keys (Windows Credential Manager, entry “WildMotoIntelligence”).
* Your `.env` settings file.
* Logs (`data\logs\`).
