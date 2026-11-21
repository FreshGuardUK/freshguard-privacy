"""Database backup and restore (SQLite).

Backups use SQLite's online backup API, which produces a consistent copy even
while the application is running. Restores verify the backup's integrity first
and keep a safety copy of the current database.
"""

from __future__ import annotations

import logging
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from wmi.config import get_settings

log = logging.getLogger(__name__)

BACKUP_NAME_RE = re.compile(r"^wmi-(backup|pre-restore)-\d{8}-\d{6}\.db$")


class BackupError(RuntimeError):
    pass


def _db_path() -> Path:
    url = get_settings().resolved_database_url
    if not url.startswith("sqlite:///"):
        raise BackupError("Built-in backup supports SQLite only; use your database server's tools for PostgreSQL.")
    return Path(url.removeprefix("sqlite:///"))


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")


def _copy(src: Path, dst: Path) -> None:
    with sqlite3.connect(src) as s, sqlite3.connect(dst) as d:
        s.backup(d)


def create_backup(kind: str = "backup") -> Path:
    settings = get_settings()
    settings.backups_dir.mkdir(parents=True, exist_ok=True)
    src = _db_path()
    if not src.exists():
        raise BackupError("Database file does not exist yet")
    dst = settings.backups_dir / f"wmi-{kind}-{_stamp()}.db"
    _copy(src, dst)
    log.info("Database backup written to %s", dst)
    return dst


def list_backups() -> list[dict]:
    d = get_settings().backups_dir
    if not d.exists():
        return []
    out = []
    for p in sorted(d.glob("wmi-*.db"), reverse=True):
        if BACKUP_NAME_RE.match(p.name):
            st = p.stat()
            out.append({"name": p.name, "size_bytes": st.st_size,
                        "created_at": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat()})
    return out


def backup_path(name: str) -> Path:
    if not BACKUP_NAME_RE.match(name):
        raise BackupError("Invalid backup name")
    p = get_settings().backups_dir / name
    if not p.is_file():
        raise BackupError("Backup not found")
    return p


def verify_backup(path: Path) -> None:
    try:
        with sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True) as c:
            res = c.execute("PRAGMA integrity_check").fetchone()
            tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    except sqlite3.DatabaseError as exc:
        raise BackupError(f"Not a valid SQLite database: {exc}") from exc
    if not res or res[0] != "ok":
        raise BackupError(f"Backup failed integrity check: {res}")
    missing = {"manufacturers", "sources", "findings", "alembic_version"} - tables
    if missing:
        raise BackupError(f"Backup is not a Wild Moto Intelligence database (missing tables: {', '.join(sorted(missing))})")


def restore_backup(name: str) -> Path:
    """Restore the named backup over the live database. Returns the safety-copy path."""
    from wmi import db as dbmod

    src = backup_path(name)
    verify_backup(src)
    safety = create_backup(kind="pre-restore")
    dbmod.get_engine().dispose()
    _copy(src, _db_path())
    dbmod.init_engine()
    dbmod.run_migrations()
    log.info("Restored database from %s (safety copy %s)", src.name, safety.name)
    return safety
