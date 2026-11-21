"""Overview, manufacturers, sources, scans and snapshot (version) endpoints."""

from __future__ import annotations

import gzip
import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from wmi.adapters import ADAPTERS, get_adapter, list_adapters
from wmi.adapters.base import AdapterError, NotModified, ScanContext
from wmi.api import serializers as ser
from wmi.db import get_db, utcnow
from wmi.extract.normalise import slugify
from wmi.models import (
    MARKETS, SOURCE_TYPES, Dealership, Finding, Manufacturer, MotorcycleModel, Scan, Snapshot, SnapshotDocument,
    Source, SourceItem,
)
from wmi.monitor.diff import diff_fields, text_diff
from wmi.monitor.scanner import is_running, source_info
from wmi.net.fetcher import FetchError, FetchSession, get_shared_fetcher
from wmi.net.url_guard import UrlNotAllowed, normalise_domain, validate_url

router = APIRouter()


# ---------------------------------------------------------------------------
# Overview
# ---------------------------------------------------------------------------


@router.get("/overview")
def overview(request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    health = dict(db.execute(select(Source.health, func.count()).where(Source.enabled.is_(True))
                             .group_by(Source.health)).all())
    open_by_cat = dict(db.execute(select(Finding.category, func.count()).where(Finding.review_status == "new")
                                  .group_by(Finding.category)).all())
    open_by_conf = dict(db.execute(select(Finding.confidence, func.count()).where(Finding.review_status == "new")
                                   .group_by(Finding.confidence)).all())
    manufacturers_total = db.scalar(select(func.count()).select_from(Manufacturer)) or 0
    manufacturers_monitored = db.scalar(select(func.count(func.distinct(Source.manufacturer_id)))
                                        .where(Source.enabled.is_(True))) or 0
    recent_scans = db.scalars(select(Scan).order_by(Scan.id.desc()).limit(10)).all()
    recent_findings = db.scalars(select(Finding).order_by(Finding.detected_at.desc(), Finding.id.desc()).limit(8)).all()
    last_scan = db.scalar(select(func.max(Scan.finished_at)))
    scheduler = getattr(request.app.state, "scheduler", None)
    executor = getattr(request.app.state, "executor", None)
    from wmi.ai.guard import usage_summary

    return {
        "manufacturers": {"total": manufacturers_total, "monitored": manufacturers_monitored},
        "sources": {
            "total": db.scalar(select(func.count()).select_from(Source)) or 0,
            "enabled": db.scalar(select(func.count()).where(Source.enabled.is_(True))) or 0,
            "by_health": health,
        },
        "findings": {
            "open": sum(open_by_cat.values()),
            "open_by_category": open_by_cat,
            "open_by_confidence": open_by_conf,
            "total": db.scalar(select(func.count()).select_from(Finding)) or 0,
        },
        "models": db.scalar(select(func.count()).select_from(MotorcycleModel)) or 0,
        "dealerships": db.scalar(select(func.count()).select_from(Dealership)) or 0,
        "scans": {
            "total": db.scalar(select(func.count()).select_from(Scan)) or 0,
            "last_finished_at": last_scan,
            "errors_last_24h": db.scalar(select(func.count()).where(
                Scan.status.in_(["error", "blocked"]), Scan.started_at >= utcnow().replace(microsecond=0) - _day())) or 0,
            "running": executor.queued() if executor else [],
        },
        "recent_scans": [ser.scan(s) for s in recent_scans],
        "recent_findings": [ser.finding(f) for f in recent_findings],
        "scheduler": {"running": bool(scheduler and scheduler.running), "jobs": scheduler.jobs() if scheduler else []},
        "ai": usage_summary(db),
    }


def _day():
    from datetime import timedelta

    return timedelta(days=1)


# ---------------------------------------------------------------------------
# Manufacturers
# ---------------------------------------------------------------------------


class ManufacturerIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    slug: str | None = Field(None, max_length=64)
    country: str | None = Field(None, max_length=64)
    website_url: str | None = Field(None, max_length=500)
    allowed_domains: list[str] = Field(default_factory=list, max_length=20)
    notes: str | None = None

    @field_validator("allowed_domains")
    @classmethod
    def _domains(cls, v: list[str]) -> list[str]:
        from wmi.config import get_settings

        out = []
        for d in v:
            nd = normalise_domain(d)
            if nd == "localhost" and get_settings().allow_private_hosts:
                out.append(nd)  # test fixtures only (WMI_ALLOW_PRIVATE_HOSTS=true)
                continue
            if not re.fullmatch(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+", nd):
                raise ValueError(f"'{d}' is not a valid domain name")
            out.append(nd)
        return sorted(set(out))


class ManufacturerPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=120)
    country: str | None = None
    website_url: str | None = None
    allowed_domains: list[str] | None = None
    active: bool | None = None
    notes: str | None = None

    @field_validator("allowed_domains")
    @classmethod
    def _domains(cls, v: list[str] | None) -> list[str] | None:
        return ManufacturerIn._domains(v) if v is not None else None


@router.get("/manufacturers")
def list_manufacturers(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    src_counts = dict(db.execute(select(Source.manufacturer_id, func.count()).group_by(Source.manufacturer_id)).all())
    err_counts = dict(db.execute(select(Source.manufacturer_id, func.count())
                                 .where(Source.health.in_(["error", "blocked"]), Source.enabled.is_(True))
                                 .group_by(Source.manufacturer_id)).all())
    model_counts = dict(db.execute(select(MotorcycleModel.manufacturer_id, func.count())
                                   .group_by(MotorcycleModel.manufacturer_id)).all())
    open_counts = dict(db.execute(select(Finding.manufacturer_id, func.count()).where(Finding.review_status == "new")
                                  .group_by(Finding.manufacturer_id)).all())
    last_scan = dict(db.execute(select(Source.manufacturer_id, func.max(Source.last_scan_at))
                                .group_by(Source.manufacturer_id)).all())
    out = []
    for m in db.scalars(select(Manufacturer).order_by(Manufacturer.name)).all():
        out.append(ser.manufacturer(
            m, source_count=src_counts.get(m.id, 0), sources_with_errors=err_counts.get(m.id, 0),
            model_count=model_counts.get(m.id, 0), open_findings=open_counts.get(m.id, 0),
            last_scan_at=last_scan.get(m.id)))
    return out


@router.post("/manufacturers", status_code=201)
def create_manufacturer(body: ManufacturerIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    slug = slugify(body.slug or body.name)
    if db.scalar(select(Manufacturer.id).where(Manufacturer.slug == slug)):
        raise HTTPException(409, f"A manufacturer with slug '{slug}' already exists")
    m = Manufacturer(slug=slug, name=body.name, country=body.country, website_url=body.website_url,
                     allowed_domains=body.allowed_domains, notes=body.notes)
    db.add(m)
    db.commit()
    return ser.manufacturer(m)


@router.get("/manufacturers/{manufacturer_id}")
def get_manufacturer(manufacturer_id: int, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    m = db.get(Manufacturer, manufacturer_id) or _404("Manufacturer")
    sources = db.scalars(select(Source).where(Source.manufacturer_id == m.id).order_by(Source.name)).all()
    return ser.manufacturer(m, sources=[ser.source(s, running=_busy(request, s.id)) for s in sources])


@router.patch("/manufacturers/{manufacturer_id}")
def patch_manufacturer(manufacturer_id: int, body: ManufacturerPatch, db: Session = Depends(get_db)) -> dict[str, Any]:
    m = db.get(Manufacturer, manufacturer_id) or _404("Manufacturer")
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(m, k, v)
    db.commit()
    return ser.manufacturer(m)


# ---------------------------------------------------------------------------
# Sources
# ---------------------------------------------------------------------------


class SourceIn(BaseModel):
    manufacturer_id: int
    name: str = Field(min_length=1, max_length=200)
    url: str = Field(min_length=8, max_length=1000)
    market: str = "GB"
    source_type: str
    adapter: str
    config: dict[str, Any] = Field(default_factory=dict)
    schedule_hours: int = Field(24, ge=1, le=24 * 31)
    enabled: bool = True
    extraction_method: str | None = Field(None, max_length=200)
    verification_note: str | None = None

    @field_validator("market")
    @classmethod
    def _market(cls, v: str) -> str:
        if v not in MARKETS:
            raise ValueError(f"market must be one of {MARKETS}")
        return v

    @field_validator("source_type")
    @classmethod
    def _stype(cls, v: str) -> str:
        if v not in SOURCE_TYPES:
            raise ValueError(f"source_type must be one of {SOURCE_TYPES}")
        return v

    @field_validator("adapter")
    @classmethod
    def _adapter(cls, v: str) -> str:
        if v not in ADAPTERS:
            raise ValueError(f"Unknown adapter '{v}'")
        return v


class SourcePatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    url: str | None = Field(None, min_length=8, max_length=1000)
    market: str | None = None
    config: dict[str, Any] | None = None
    schedule_hours: int | None = Field(None, ge=1, le=24 * 31)
    enabled: bool | None = None
    verification_note: str | None = None
    extraction_method: str | None = None


def _check_url(db: Session, manufacturer_id: int, url: str) -> str:
    m = db.get(Manufacturer, manufacturer_id) or _404("Manufacturer")
    try:
        from wmi.config import get_settings

        return validate_url(url, m.allowed_domains or [], allow_private=get_settings().allow_private_hosts)
    except UrlNotAllowed as exc:
        raise HTTPException(422, f"URL rejected: {exc}") from exc


@router.get("/adapters")
def adapters() -> list[dict[str, Any]]:
    return list_adapters()


def _busy(request: Request, source_id: int) -> bool:
    executor = getattr(request.app.state, "executor", None)
    return is_running(source_id) or bool(executor and source_id in executor.queued())


@router.get("/sources")
def list_sources(request: Request, manufacturer_id: int | None = None, health: str | None = None,
                 db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    q = select(Source).join(Manufacturer).order_by(Manufacturer.name, Source.name)
    if manufacturer_id:
        q = q.where(Source.manufacturer_id == manufacturer_id)
    if health:
        q = q.where(Source.health == health)
    return [ser.source(s, running=_busy(request, s.id)) for s in db.scalars(q).all()]


@router.post("/sources", status_code=201)
def create_source(body: SourceIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    url = _check_url(db, body.manufacturer_id, body.url)
    s = Source(manufacturer_id=body.manufacturer_id, name=body.name, url=url, market=body.market,
               source_type=body.source_type, adapter=body.adapter, config=body.config,
               schedule_hours=body.schedule_hours, enabled=body.enabled,
               extraction_method=body.extraction_method or ADAPTERS[body.adapter].label,
               verification_note=body.verification_note, verified=False)
    db.add(s)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "A source with this name already exists for the manufacturer") from exc
    return ser.source(s)


@router.get("/sources/{source_id}")
def get_source(source_id: int, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    s = db.get(Source, source_id) or _404("Source")
    d = ser.source(s, running=_busy(request, s.id))
    d["item_counts"] = dict(db.execute(select(SourceItem.status, func.count()).where(SourceItem.source_id == s.id)
                                       .group_by(SourceItem.status)).all())
    d["snapshot_count"] = db.scalar(select(func.count()).where(Snapshot.source_id == s.id)) or 0
    d["open_findings"] = db.scalar(select(func.count()).where(Finding.source_id == s.id,
                                                               Finding.review_status == "new")) or 0
    return d


@router.patch("/sources/{source_id}")
def patch_source(source_id: int, body: SourcePatch, db: Session = Depends(get_db)) -> dict[str, Any]:
    s = db.get(Source, source_id) or _404("Source")
    data = body.model_dump(exclude_unset=True)
    if "url" in data:
        data["url"] = _check_url(db, s.manufacturer_id, data["url"])
        if data["url"] != s.url:
            s.verified = False  # a changed URL must be re-verified
    if "market" in data and data["market"] not in MARKETS:
        raise HTTPException(422, f"market must be one of {MARKETS}")
    for k, v in data.items():
        setattr(s, k, v)
    if data.get("enabled") is False:
        s.health = "disabled"
    elif data.get("enabled") is True and s.health == "disabled":
        s.health = "never" if not s.last_scan_at else "healthy"
    db.commit()
    return ser.source(s)


@router.delete("/sources/{source_id}", status_code=204)
def delete_source(source_id: int, db: Session = Depends(get_db)) -> Response:
    s = db.get(Source, source_id) or _404("Source")
    if is_running(s.id):
        raise HTTPException(409, "Source is being scanned; try again shortly")
    db.delete(s)
    db.commit()
    return Response(status_code=204)


@router.post("/sources/{source_id}/scan", status_code=202)
def trigger_scan(source_id: int, request: Request, force_full: bool = False,
                 db: Session = Depends(get_db)) -> dict[str, Any]:
    s = db.get(Source, source_id) or _404("Source")
    queued = request.app.state.executor.submit(s.id, trigger="manual", force_full=force_full)
    return {"source_id": s.id, "queued": queued,
            "message": "Scan queued" if queued else "A scan of this source is already queued or running"}


@router.post("/scan-all", status_code=202)
def scan_all(request: Request, manufacturer_id: int | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    q = select(Source.id).where(Source.enabled.is_(True))
    if manufacturer_id:
        q = q.where(Source.manufacturer_id == manufacturer_id)
    ids = db.scalars(q).all()
    queued = [sid for sid in ids if request.app.state.executor.submit(sid, trigger="manual")]
    return {"queued": queued, "skipped": [i for i in ids if i not in queued]}


@router.post("/sources/{source_id}/test")
def test_source(source_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Dry run: fetch and extract without storing anything. Makes real requests."""
    s = db.get(Source, source_id) or _404("Source")
    info = source_info(s)
    fetch = FetchSession(get_shared_fetcher(), info.allowed_domains)
    ctx = ScanContext(source=info, fetch=fetch)
    try:
        adapter = get_adapter(info.adapter)
        result = adapter.collect(ctx)
    except (FetchError, AdapterError, NotModified, KeyError) as exc:
        return {"ok": False, "error": str(exc), "log": fetch.log}
    return {
        "ok": bool(result.items) or not adapter.expects_items,
        "items_found": len(result.items),
        "sample": [i.to_json() for i in result.items[:10]],
        "meta": result.meta,
        "text_preview": (result.text or "")[:2000],
        "log": fetch.log,
        "warning": None if (result.items or not adapter.expects_items) else "No items extracted",
    }


@router.post("/sources/{source_id}/verify")
def mark_verified(source_id: int, note: str | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    s = db.get(Source, source_id) or _404("Source")
    s.verified = True
    s.verified_at = utcnow()
    if note:
        s.verification_note = note[:2000]
    db.commit()
    return ser.source(s)


@router.get("/sources/{source_id}/items")
def source_items(source_id: int, status: str | None = None, q: str | None = None, limit: int = Query(500, le=5000),
                 db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    query = select(SourceItem).where(SourceItem.source_id == source_id)
    if status:
        query = query.where(SourceItem.status == status)
    if q:
        query = query.where(SourceItem.title.ilike(f"%{q}%"))
    query = query.order_by(SourceItem.published_at.desc().nullslast(), SourceItem.title).limit(limit)
    return [ser.source_item(si) for si in db.scalars(query).all()]


@router.get("/sources/{source_id}/snapshots")
def source_snapshots(source_id: int, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rows = db.scalars(select(Snapshot).where(Snapshot.source_id == source_id).order_by(Snapshot.version.desc())).all()
    return [ser.snapshot(sn) for sn in rows]


# ---------------------------------------------------------------------------
# Scans & snapshots
# ---------------------------------------------------------------------------


@router.get("/scans")
def list_scans(source_id: int | None = None, status: str | None = None, limit: int = Query(50, le=500),
               offset: int = 0, db: Session = Depends(get_db)) -> dict[str, Any]:
    q = select(Scan)
    cq = select(func.count()).select_from(Scan)
    if source_id:
        q = q.where(Scan.source_id == source_id)
        cq = cq.where(Scan.source_id == source_id)
    if status:
        q = q.where(Scan.status == status)
        cq = cq.where(Scan.status == status)
    rows = db.scalars(q.order_by(Scan.id.desc()).limit(limit).offset(offset)).all()
    return {"items": [ser.scan(s) for s in rows], "total": db.scalar(cq) or 0}


@router.get("/scans/{scan_id}")
def get_scan(scan_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    sc = db.get(Scan, scan_id) or _404("Scan")
    d = ser.scan(sc, include_log=True)
    d["findings"] = [ser.finding(f) for f in db.scalars(select(Finding).where(Finding.scan_id == sc.id)).all()]
    return d


@router.get("/snapshots/{snapshot_id}")
def get_snapshot(snapshot_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    sn = db.get(Snapshot, snapshot_id) or _404("Snapshot")
    return ser.snapshot(sn, full=True)


@router.get("/snapshots/{snapshot_id}/diff")
def snapshot_diff(snapshot_id: int, against: int | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Compare a version with another (default: the previous version of the same source)."""
    sn = db.get(Snapshot, snapshot_id) or _404("Snapshot")
    if against is None:
        other = db.scalar(select(Snapshot).where(Snapshot.source_id == sn.source_id, Snapshot.version < sn.version)
                          .order_by(Snapshot.version.desc()).limit(1))
    else:
        other = db.get(Snapshot, against)
        if other is None or other.source_id != sn.source_id:
            raise HTTPException(422, "Can only compare versions of the same source")
    if other is None:
        return {"snapshot": ser.snapshot(sn), "against": None, "text_diff": "", "items": {"added": [], "removed": [],
                                                                                           "modified": []}}
    diff_txt, changed = text_diff(other.normalised_text, sn.normalised_text, context=2, max_lines=400)
    old_items = {i["key"]: i for i in other.items_json or []}
    new_items = {i["key"]: i for i in sn.items_json or []}

    def cmp(i: dict) -> dict:
        d = {k: v for k, v in (i.get("data") or {}).items() if not k.startswith("_")}
        d["title"] = i.get("title")
        d["model_year"] = i.get("model_year")
        return d

    modified = []
    for k in sorted(set(old_items) & set(new_items)):
        changes = diff_fields(cmp(old_items[k]), cmp(new_items[k]))
        if changes:
            modified.append({"key": k, "title": new_items[k]["title"], "url": new_items[k].get("url"), "changes": [
                {"field": c.field, "old": c.old, "new": c.new, "added": c.added, "removed": c.removed,
                 "changed": {kk: list(vv) for kk, vv in c.changed.items()}} for c in changes]})
    return {
        "snapshot": ser.snapshot(sn), "against": ser.snapshot(other), "text_changed_chars": changed,
        "text_diff": diff_txt,
        "items": {"added": [new_items[k] for k in sorted(set(new_items) - set(old_items))],
                  "removed": [old_items[k] for k in sorted(set(old_items) - set(new_items))],
                  "modified": modified},
    }


@router.get("/snapshots/{snapshot_id}/documents/{document_id}/raw")
def raw_document(snapshot_id: int, document_id: int, db: Session = Depends(get_db)) -> Response:
    """Raw evidence download. Always served as an attachment with text/plain to prevent rendering."""
    doc = db.get(SnapshotDocument, document_id)
    if doc is None or doc.snapshot_id != snapshot_id:
        _404("Document")
    body = gzip.decompress(doc.raw_gz)
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", f"snapshot-{snapshot_id}-doc-{document_id}.txt")
    return Response(body, media_type="text/plain; charset=utf-8", headers={
        "Content-Disposition": f'attachment; filename="{name}"', "X-Content-Type-Options": "nosniff"})


@router.get("/scheduler")
def scheduler_status(request: Request) -> dict[str, Any]:
    sched = request.app.state.scheduler
    from wmi.monitor.scheduler import scheduling_enabled

    return {"running": sched.running, "jobs": sched.jobs(), "queued": request.app.state.executor.queued(),
            "scheduled_scans_enabled": scheduling_enabled()}


def _404(what: str):
    raise HTTPException(404, f"{what} not found")
