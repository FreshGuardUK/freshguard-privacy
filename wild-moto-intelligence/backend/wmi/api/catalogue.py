"""Model catalogue, technical specifications and CMS exports."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from wmi.api import serializers as ser
from wmi.db import get_db
from wmi.dealerwebs import image_filename, images_zip_name, map_specs
from wmi.exporters import PROFILES, specs_to_html, specs_to_json, validate_export_html
from wmi.models import ColourOption, Finding, Manufacturer, ModelYear, MotorcycleModel, Source, SourceItem, SpecValue

router = APIRouter()


def _model_summary(m: MotorcycleModel, open_findings: int = 0, spec_count: int = 0) -> dict[str, Any]:
    return {"id": m.id, "manufacturer_id": m.manufacturer_id, "manufacturer_name": m.manufacturer.name,
            "name": m.name, "slug": m.slug, "category": m.category, "official_url": m.official_url,
            "uk_price_text": m.uk_price_text, "latest_model_year": m.latest_model_year, "status": m.status,
            "first_seen_at": m.first_seen_at, "last_seen_at": m.last_seen_at, "open_findings": open_findings,
            "spec_count": spec_count, "aliases": sorted({a.alias for a in m.aliases if a.alias != m.name})}


@router.get("/models")
def list_models(manufacturer_id: int | None = None, q: str | None = None, with_specs: bool = False,
                limit: int = Query(1000, le=5000), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    query = select(MotorcycleModel).join(Manufacturer).order_by(Manufacturer.name, MotorcycleModel.name)
    if manufacturer_id:
        query = query.where(MotorcycleModel.manufacturer_id == manufacturer_id)
    if q:
        query = query.where(MotorcycleModel.name.ilike(f"%{q}%"))
    open_counts = dict(db.execute(select(Finding.model_id, func.count()).where(Finding.review_status == "new",
                                                                                Finding.model_id.is_not(None))
                                  .group_by(Finding.model_id)).all())
    spec_counts = dict(db.execute(select(SpecValue.model_id, func.count()).where(SpecValue.current.is_(True))
                                  .group_by(SpecValue.model_id)).all())
    out = []
    for m in db.scalars(query.limit(limit)).unique().all():
        if with_specs and not spec_counts.get(m.id):
            continue
        out.append(_model_summary(m, open_counts.get(m.id, 0), spec_counts.get(m.id, 0)))
    return out


def _current_specs(db: Session, model_id: int, model_year: int | None = None) -> list[dict[str, Any]]:
    q = select(SpecValue, Source).join(Source, Source.id == SpecValue.source_id).where(
        SpecValue.model_id == model_id, SpecValue.current.is_(True))
    if model_year is not None:
        q = q.where(SpecValue.model_year == model_year)
    rows = db.execute(q.order_by(SpecValue.id)).all()
    return [{"id": sv.id, "group": sv.group, "field": sv.field, "field_key": sv.field_key, "value": sv.value_raw,
             "value_num": sv.value_num, "unit": sv.unit, "model_year": sv.model_year, "source_id": src.id,
             "source_name": src.name, "source_url": src.url, "source_market": src.market,
             "observed_at": sv.observed_at, "snapshot_id": sv.snapshot_id} for sv, src in rows]


@router.get("/models/{model_id}")
def get_model(model_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    m = db.get(MotorcycleModel, model_id)
    if m is None:
        raise HTTPException(404, "Model not found")
    years = db.scalars(select(ModelYear).where(ModelYear.model_id == m.id).order_by(ModelYear.year.desc())).all()
    colours = db.execute(select(ColourOption, Source.name).join(Source, Source.id == ColourOption.source_id, isouter=True)
                         .where(ColourOption.model_id == m.id).order_by(ColourOption.active.desc(), ColourOption.name)).all()
    history = db.execute(select(SpecValue, Source.name).join(Source, Source.id == SpecValue.source_id)
                         .where(SpecValue.model_id == m.id, SpecValue.current.is_(False))
                         .order_by(SpecValue.observed_at.desc()).limit(200)).all()
    listings = db.execute(select(SourceItem, Source.name).join(Source, Source.id == SourceItem.source_id)
                          .where(SourceItem.model_id == m.id).order_by(SourceItem.last_seen_at.desc())).all()
    findings = db.scalars(select(Finding).where(Finding.model_id == m.id).order_by(Finding.detected_at.desc()).limit(50)).all()
    d = _model_summary(m)
    d.update({
        "years": [{"year": y.year, "evidence": y.evidence, "source_id": y.source_id, "first_seen_at": y.first_seen_at}
                  for y in years],
        "colours": [{"name": c.name, "model_year": c.model_year, "active": c.active, "source_name": sname,
                     "first_seen_at": c.first_seen_at, "last_seen_at": c.last_seen_at} for c, sname in colours],
        "specs": _current_specs(db, m.id),
        "spec_history": [{"field": sv.field, "group": sv.group, "value": sv.value_raw, "model_year": sv.model_year,
                          "source_name": sname, "observed_at": sv.observed_at} for sv, sname in history],
        "listings": [{**ser.source_item(si), "source_name": sname} for si, sname in listings],
        "findings": [ser.finding(f) for f in findings],
    })
    return d


DEALERWEBS_PROFILE = {"key": "dealerwebs", "label": "DealerWebs CMS (house format: bold label, line break, value)"}


@router.get("/export-profiles")
def export_profiles() -> list[dict[str, Any]]:
    return [DEALERWEBS_PROFILE] + [{"key": p.key, "label": p.label} for p in PROFILES.values()]


def _single_source_specs(db: Session, model: MotorcycleModel, source_id: int | None):
    specs = _current_specs(db, model.id)
    if source_id:
        specs = [s for s in specs if s["source_id"] == source_id]
    if not specs:
        raise HTTPException(404, "No specifications recorded for this model yet")
    sources = sorted({s["source_id"] for s in specs})
    if len(sources) > 1 and not source_id:
        raise HTTPException(409, "Specifications come from more than one source; choose one with ?source_id= "
                                 "so values are never silently merged")
    years = sorted({s["model_year"] for s in specs if s["model_year"]})
    return specs, (years[-1] if years else None), sorted({s["source_url"] for s in specs})


@router.get("/models/{model_id}/dealerwebs")
def dealerwebs_specs(model_id: int, source_id: int | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Specifications mapped to the DealerWebs CMS field list, for per-field copying."""
    m = db.get(MotorcycleModel, model_id)
    if m is None:
        raise HTTPException(404, "Model not found")
    specs, year, urls = _single_source_specs(db, m, source_id)
    mapped = map_specs(specs)
    brand = m.manufacturer.name
    colours = sorted(set(db.scalars(select(ColourOption.name).where(ColourOption.model_id == m.id,
                                                                   ColourOption.active.is_(True))).all()))
    return {
        "model": m.name, "manufacturer": brand, "model_year": year, "sources": urls,
        "fields": mapped.fields, "not_confirmed": mapped.missing, "not_included": mapped.not_included,
        "text": mapped.as_text(), "html": mapped.as_html(),
        "colours": colours,
        "image_names": {
            "zip": images_zip_name(brand, m.name),
            "per_colour": {c: image_filename(brand, m.name, c) for c in colours},
        },
    }


@router.get("/models/{model_id}/export")
def export_specs(model_id: int, format: Literal["html", "json", "text"] = "html", profile: str = "generic_semantic",
                 source_id: int | None = None, download: bool = False, db: Session = Depends(get_db)) -> Response:
    m = db.get(MotorcycleModel, model_id)
    if m is None:
        raise HTTPException(404, "Model not found")
    if profile != "dealerwebs" and profile not in PROFILES:
        raise HTTPException(422, f"Unknown export profile '{profile}'")
    specs, year, urls = _single_source_specs(db, m, source_id)
    if profile == "dealerwebs":
        mapped = map_specs(specs)
        if format == "json":
            body, media = mapped.as_json(model=m.name, manufacturer=m.manufacturer.name, model_year=year,
                                         sources=urls), "application/json"
        elif format == "text":
            body, media = mapped.as_text(), "text/plain; charset=utf-8"
        else:
            body, media = mapped.as_html(), "text/html; charset=utf-8"
    else:
        prof = PROFILES[profile]
        if format == "json":
            body, media = specs_to_json(m.name, year, specs, prof, urls), "application/json"
        elif format == "text":
            body = "\n\n".join(f"{s['field']}\n{s['value']}" for s in specs)
            media = "text/plain; charset=utf-8"
        else:
            body, media = specs_to_html(m.name, year, specs, prof, urls), "text/html; charset=utf-8"
    if format == "html":
        problems = validate_export_html(body)
        if problems:
            raise HTTPException(500, f"Export failed validation: {'; '.join(problems)}")
    headers = {"X-Content-Type-Options": "nosniff"}
    ext = {"html": "html", "json": "json", "text": "txt"}[format]
    if download:
        headers["Content-Disposition"] = f'attachment; filename="{m.slug}-specifications.{ext}"'
    if format == "html" and not download:
        media = "text/plain; charset=utf-8"  # shown as source text in the dashboard, never rendered
    return Response(body, media_type=media, headers=headers)
