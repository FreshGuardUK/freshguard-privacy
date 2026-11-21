"""Idempotent seeding of manufacturers and verified sources."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from wmi.models import Manufacturer, Source

log = logging.getLogger(__name__)

SEED_FILE = Path(__file__).resolve().parent / "seed_data" / "manufacturers.json"
VERIFIED_ON = datetime(2026, 11, 21, tzinfo=timezone.utc)


def load_seed() -> dict:
    return json.loads(SEED_FILE.read_text(encoding="utf-8"))


def seed_database(session: Session) -> dict[str, int]:
    """Insert missing manufacturers/sources. Never overwrites user edits."""
    data = load_seed()
    added_m = added_s = 0
    for m in data["manufacturers"]:
        manu = session.scalar(select(Manufacturer).where(Manufacturer.slug == m["slug"]))
        if manu is None:
            manu = Manufacturer(
                slug=m["slug"],
                name=m["name"],
                country=m.get("country"),
                website_url=m.get("website_url"),
                allowed_domains=m.get("allowed_domains", []),
                notes=None if m.get("sources") else "No verified sources yet — add them in the Source Library.",
            )
            session.add(manu)
            session.flush()
            added_m += 1
        for s in m.get("sources", []):
            exists = session.scalar(
                select(Source).where(Source.manufacturer_id == manu.id, Source.name == s["name"])
            )
            if exists:
                continue
            session.add(
                Source(
                    manufacturer_id=manu.id,
                    name=s["name"],
                    url=s["url"],
                    market=s.get("market", "GB"),
                    source_type=s["source_type"],
                    adapter=s["adapter"],
                    config=s.get("config", {}),
                    schedule_hours=s.get("schedule_hours", 24),
                    extraction_method=s.get("extraction_method"),
                    verified=True,
                    verified_at=VERIFIED_ON,
                    verification_note=s.get("verification_note"),
                    enabled=True,
                )
            )
            added_s += 1
    session.flush()
    if added_m or added_s:
        log.info("Seeded %s manufacturers and %s sources", added_m, added_s)
    return {"manufacturers": added_m, "sources": added_s}
