"""Command-line interface.

    python -m wmi.cli serve                 # start the dashboard + API (127.0.0.1:8765)
    python -m wmi.cli init                  # create/upgrade the database and seed sources
    python -m wmi.cli sources               # list sources
    python -m wmi.cli scan --source 3       # scan one source now (prints the log)
    python -m wmi.cli scan --all            # scan every enabled source now
    python -m wmi.cli backup                # write a database backup
    python -m wmi.cli restore <name> --yes  # restore a backup (safety copy taken first)
"""

from __future__ import annotations

import argparse
import sys


def _init() -> None:
    from wmi import db
    from wmi.config import get_settings
    from wmi.logging_setup import configure_logging
    from wmi.seed import seed_database

    settings = get_settings()
    settings.ensure_dirs()
    configure_logging(settings.logs_dir)
    db.init_engine(settings)
    db.run_migrations()
    with db.session_scope() as s:
        seed_database(s)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="wmi", description="Wild Moto Intelligence")
    sub = parser.add_subparsers(dest="cmd", required=True)
    serve = sub.add_parser("serve", help="Run the dashboard and API")
    serve.add_argument("--no-browser", action="store_true", help="Do not open a browser window")
    sub.add_parser("init", help="Create/upgrade the database and seed verified sources")
    sub.add_parser("sources", help="List sources")
    scan = sub.add_parser("scan", help="Scan sources now")
    g = scan.add_mutually_exclusive_group(required=True)
    g.add_argument("--source", type=int, action="append", help="Source id (repeatable)")
    g.add_argument("--all", action="store_true", help="All enabled sources")
    sub.add_parser("backup", help="Write a database backup")
    restore = sub.add_parser("restore", help="Restore a backup by file name")
    restore.add_argument("name")
    restore.add_argument("--yes", action="store_true", help="Confirm replacing the current database")
    args = parser.parse_args(argv)

    if args.cmd == "serve":
        import threading
        import webbrowser

        import uvicorn

        from wmi.config import get_settings

        s = get_settings()
        url = f"http://{'127.0.0.1' if s.host in ('0.0.0.0', '127.0.0.1') else s.host}:{s.port}/"
        if not args.no_browser:
            threading.Timer(2.5, lambda: webbrowser.open(url)).start()
        print(f"Wild Moto Intelligence starting on {url}  (Ctrl+C to stop)")
        uvicorn.run("wmi.main:app", host=s.host, port=s.port, log_level="info")
        return 0

    _init()
    if args.cmd == "init":
        print("Database ready.")
        return 0
    if args.cmd == "sources":
        from sqlalchemy import select

        from wmi.db import session_scope
        from wmi.models import Source

        with session_scope() as s:
            for src in s.scalars(select(Source).order_by(Source.id)).all():
                state = "on " if src.enabled else "off"
                print(f"{src.id:>3} [{state}] {src.health:<8} {src.manufacturer.name:<10} {src.name}")
        return 0
    if args.cmd == "scan":
        from sqlalchemy import select

        from wmi.db import session_scope
        from wmi.models import Source
        from wmi.monitor.scanner import scan_source

        if args.all:
            with session_scope() as s:
                ids = list(s.scalars(select(Source.id).where(Source.enabled.is_(True)).order_by(Source.id)).all())
        else:
            ids = args.source
        failures = 0
        for sid in ids:
            out = scan_source(sid, trigger="manual")
            print(f"\n=== Source {sid}: {out.status} — items {out.items_found}, changes {out.changes_detected}, "
                  f"findings {out.findings_created}")
            for line in out.log:
                print("   ", line)
            failures += out.status in ("error", "blocked")
        return 1 if failures else 0
    if args.cmd == "backup":
        from wmi.backup import create_backup

        print(f"Backup written: {create_backup()}")
        return 0
    if args.cmd == "restore":
        if not args.yes:
            print("Refusing to restore without --yes (the current database will be replaced).")
            return 2
        from wmi.backup import restore_backup

        safety = restore_backup(args.name)
        print(f"Restored {args.name}. Previous database saved as {safety.name}.")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
