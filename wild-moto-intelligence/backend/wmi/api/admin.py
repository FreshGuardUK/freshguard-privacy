"""Dealerships, settings, AI controls, backups and system information."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from wmi import __version__, backup, secrets
from wmi.ai import guard as ai_guard
from wmi.api import serializers as ser
from wmi.config import get_settings
from wmi.db import get_db
from wmi.models import AiUsage, AppSetting, Dealership, Manufacturer
from wmi.net.url_guard import UrlNotAllowed, validate_url

router = APIRouter()


@router.get("/health")
def health(request: Request) -> dict[str, Any]:
    sched = getattr(request.app.state, "scheduler", None)
    return {"status": "ok", "version": __version__, "scheduler_running": bool(sched and sched.running)}


# ---------------------------------------------------------------------------
# Dealerships
# ---------------------------------------------------------------------------


class DealershipIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    website_url: str = Field(min_length=8, max_length=500)
    brands: list[str] = Field(default_factory=list, max_length=40)
    categories: list[str] = Field(default_factory=list, max_length=40)
    crawl_paths: list[str] = Field(default_factory=list, max_length=50)
    max_pages: int = Field(200, ge=1, le=5000)
    monitoring_enabled: bool = False
    notes: str | None = Field(None, max_length=4000)

    @field_validator("crawl_paths")
    @classmethod
    def _paths(cls, v: list[str]) -> list[str]:
        for p in v:
            if not p.startswith("/") or ".." in p or len(p) > 300:
                raise ValueError(f"Crawl path '{p}' must be a site-relative path starting with '/'")
        return v


class DealershipPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    website_url: str | None = Field(None, min_length=8, max_length=500)
    brands: list[str] | None = None
    categories: list[str] | None = None
    crawl_paths: list[str] | None = None
    max_pages: int | None = Field(None, ge=1, le=5000)
    monitoring_enabled: bool | None = None
    notes: str | None = None

    @field_validator("crawl_paths")
    @classmethod
    def _paths(cls, v: list[str] | None) -> list[str] | None:
        return DealershipIn._paths(v) if v else v


def _dealer_url(url: str) -> tuple[str, str]:
    from urllib.parse import urlsplit

    host = (urlsplit(url.strip()).hostname or "").lower()
    if not host:
        raise HTTPException(422, "Website URL must include a domain, e.g. https://www.example-motorcycles.co.uk/")
    try:
        normalised = validate_url(url, [host])
    except UrlNotAllowed as exc:
        raise HTTPException(422, f"Website URL rejected: {exc}") from exc
    domain = host[4:] if host.startswith("www.") else host
    return normalised, domain


def _check_brands(db: Session, brands: list[str]) -> list[str]:
    known = set(db.scalars(select(Manufacturer.slug)).all())
    unknown = [b for b in brands if b not in known]
    if unknown:
        raise HTTPException(422, f"Unknown manufacturer slug(s): {', '.join(unknown)}")
    return sorted(set(brands))


@router.get("/dealerships")
def list_dealerships(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    return [ser.dealership(d) for d in db.scalars(select(Dealership).order_by(Dealership.name)).all()]


@router.post("/dealerships", status_code=201)
def create_dealership(body: DealershipIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    url, domain = _dealer_url(body.website_url)
    d = Dealership(name=body.name, website_url=url, domain=domain, brands=_check_brands(db, body.brands),
                   categories=body.categories, crawl_paths=body.crawl_paths, max_pages=body.max_pages,
                   monitoring_enabled=body.monitoring_enabled, notes=body.notes)
    db.add(d)
    db.commit()
    return ser.dealership(d)


@router.get("/dealerships/{dealership_id}")
def get_dealership(dealership_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    d = db.get(Dealership, dealership_id)
    if d is None:
        raise HTTPException(404, "Dealership not found")
    return ser.dealership(d)


@router.patch("/dealerships/{dealership_id}")
def patch_dealership(dealership_id: int, body: DealershipPatch, db: Session = Depends(get_db)) -> dict[str, Any]:
    d = db.get(Dealership, dealership_id)
    if d is None:
        raise HTTPException(404, "Dealership not found")
    data = body.model_dump(exclude_unset=True)
    if "website_url" in data:
        data["website_url"], data["domain"] = _dealer_url(data["website_url"])
    if "brands" in data and data["brands"] is not None:
        data["brands"] = _check_brands(db, data["brands"])
    for k, v in data.items():
        setattr(d, k, v)
    db.commit()
    return ser.dealership(d)


@router.delete("/dealerships/{dealership_id}", status_code=204)
def delete_dealership(dealership_id: int, db: Session = Depends(get_db)) -> Response:
    d = db.get(Dealership, dealership_id)
    if d is None:
        raise HTTPException(404, "Dealership not found")
    db.delete(d)
    db.commit()
    return Response(status_code=204)


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------


@router.get("/settings")
def get_app_settings(db: Session = Depends(get_db)) -> dict[str, Any]:
    s = get_settings()
    sched = db.get(AppSetting, "scheduling")
    ai = ai_guard.AiSettings.load(db)
    return {
        "app": {"version": __version__, "data_dir": str(s.data_dir), "database_url": s.resolved_database_url,
                "bind": f"{s.host}:{s.port}", "user_agent": s.user_agent,
                "min_interval_seconds": s.default_min_interval_seconds, "max_retries": s.max_retries,
                "request_timeout_seconds": s.request_timeout_seconds, "secret_store": secrets.backend_name(),
                "missing_scans_before_discontinued": s.missing_scans_before_discontinued},
        "scheduling": {"enabled": bool((sched.value if sched else {}).get("enabled", True)),
                       "dispatch_minutes": s.scheduler_dispatch_minutes, "scheduler_process_enabled": s.scheduler_enabled},
        "ai": {"enabled": ai.enabled, "provider": ai.provider, "model": ai.model,
               "monthly_budget_usd": ai.monthly_budget_usd, "max_output_tokens": ai.max_output_tokens,
               "pricing": ai.pricing, "keys_configured": {p: secrets.has_secret(ai_guard.key_name(p))
                                                         for p in ai_guard.PROVIDERS}},
        "notifications": {"email_enabled": False, "status": "planned",
                          "note": "Email notifications are planned (Phase 6) and not implemented yet."},
    }


class SchedulingIn(BaseModel):
    enabled: bool


@router.put("/settings/scheduling")
def put_scheduling(body: SchedulingIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(AppSetting, "scheduling") or AppSetting(key="scheduling", value={})
    row.value = {"enabled": body.enabled}
    db.add(row)
    db.commit()
    return {"enabled": body.enabled}


class AiSettingsIn(BaseModel):
    enabled: bool
    provider: str = "anthropic"
    model: str = Field("claude-opus-5-5", min_length=1, max_length=100)
    monthly_budget_usd: float = Field(10.0, ge=0, le=10_000)
    max_output_tokens: int = Field(4000, ge=100, le=64_000)

    @field_validator("provider")
    @classmethod
    def _provider(cls, v: str) -> str:
        if v not in ai_guard.PROVIDERS:
            raise ValueError(f"provider must be one of {ai_guard.PROVIDERS}")
        return v


@router.put("/settings/ai")
def put_ai_settings(body: AiSettingsIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    st = ai_guard.AiSettings.load(db)
    for k, v in body.model_dump().items():
        setattr(st, k, v)
    st.save(db)
    db.commit()
    return ai_guard.usage_summary(db)


class AiKeyIn(BaseModel):
    provider: str
    api_key: str = Field(min_length=10, max_length=500)


@router.post("/settings/ai/key", status_code=204)
def set_ai_key(body: AiKeyIn) -> Response:
    if body.provider not in ai_guard.PROVIDERS:
        raise HTTPException(422, "Unknown provider")
    try:
        secrets.set_secret(ai_guard.key_name(body.provider), body.api_key.strip())
    except secrets.SecretStoreUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    return Response(status_code=204)


@router.delete("/settings/ai/key/{provider}", status_code=204)
def delete_ai_key(provider: str) -> Response:
    if provider not in ai_guard.PROVIDERS:
        raise HTTPException(422, "Unknown provider")
    secrets.delete_secret(ai_guard.key_name(provider))
    return Response(status_code=204)


@router.get("/ai/usage")
def ai_usage(db: Session = Depends(get_db)) -> dict[str, Any]:
    summary = ai_guard.usage_summary(db)
    recent = db.scalars(select(AiUsage).order_by(AiUsage.id.desc()).limit(100)).all()
    summary["recent"] = [{"id": r.id, "created_at": r.created_at, "provider": r.provider, "model": r.model,
                          "operation": r.operation, "input_tokens": r.input_tokens, "output_tokens": r.output_tokens,
                          "cost_usd": r.cost_usd, "usage_exact": r.usage_exact, "cost_estimated": r.cost_estimated,
                          "status": r.status} for r in recent]
    return summary


# ---------------------------------------------------------------------------
# Backups
# ---------------------------------------------------------------------------


@router.get("/system/backups")
def get_backups() -> list[dict[str, Any]]:
    return backup.list_backups()


@router.post("/system/backups", status_code=201)
def make_backup() -> dict[str, Any]:
    try:
        p = backup.create_backup()
    except backup.BackupError as exc:
        raise HTTPException(500, str(exc)) from exc
    return {"name": p.name, "size_bytes": p.stat().st_size}


@router.get("/system/backups/{name}")
def download_backup(name: str) -> FileResponse:
    try:
        p = backup.backup_path(name)
    except backup.BackupError as exc:
        raise HTTPException(404, str(exc)) from exc
    return FileResponse(p, media_type="application/octet-stream", filename=p.name)


class RestoreIn(BaseModel):
    name: str
    confirm: bool = False


@router.post("/system/restore")
def restore(body: RestoreIn, request: Request) -> dict[str, Any]:
    if not body.confirm:
        raise HTTPException(422, "Set confirm=true to restore; the current database will be replaced "
                                 "(a safety copy is taken first)")
    if request.app.state.executor.queued():
        raise HTTPException(409, "Scans are running; wait for them to finish before restoring")
    try:
        safety = backup.restore_backup(body.name)
    except backup.BackupError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"restored": body.name, "safety_copy": safety.name}
