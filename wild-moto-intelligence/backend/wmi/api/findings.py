"""Findings review workflow and report exports."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from wmi import reports
from wmi.api import serializers as ser
from wmi.db import get_db, utcnow
from wmi.models import FINDING_CATEGORIES, REVIEW_STATUSES, Finding, Manufacturer, Source
from wmi.monitor.classify import CATEGORY_LABELS

router = APIRouter()

MODEL_INTELLIGENCE_CATEGORIES = ("new_model", "new_model_year", "model_revision", "special_edition", "new_colour",
                                 "colour_removed", "discontinued", "pricing", "engine_performance",
                                 "chassis_suspension", "electronics_technology", "equipment", "spec_update",
                                 "spec_conflict", "page_added")


def _filtered(db: Session, *, status: str | None, category: list[str] | None, manufacturer_id: int | None,
              confidence: str | None, source_id: int | None, q: str | None, since: datetime | None,
              group: str | None, model_id: int | None):
    query = select(Finding).options(joinedload(Finding.source), joinedload(Finding.manufacturer))
    count = select(func.count()).select_from(Finding)
    conds = []
    if status:
        conds.append(Finding.review_status.in_(status.split(",")))
    if category:
        conds.append(Finding.category.in_(category))
    if group == "model_intelligence":
        conds.append(Finding.category.in_(MODEL_INTELLIGENCE_CATEGORIES))
    elif group == "news":
        conds.append(Finding.category.in_(("press_release",)))
    if manufacturer_id:
        conds.append(Finding.manufacturer_id == manufacturer_id)
    if confidence:
        conds.append(Finding.confidence.in_(confidence.split(",")))
    if source_id:
        conds.append(Finding.source_id == source_id)
    if model_id:
        conds.append(Finding.model_id == model_id)
    if since:
        conds.append(Finding.detected_at >= since)
    if q:
        like = f"%{q}%"
        conds.append(or_(Finding.title.ilike(like), Finding.model_name.ilike(like), Finding.new_value.ilike(like)))
    for c in conds:
        query = query.where(c)
        count = count.where(c)
    return query, count


@router.get("/findings/meta")
def findings_meta(db: Session = Depends(get_db)) -> dict[str, Any]:
    by_cat = dict(db.execute(select(Finding.category, func.count()).group_by(Finding.category)).all())
    by_status = dict(db.execute(select(Finding.review_status, func.count()).group_by(Finding.review_status)).all())
    return {
        "categories": [{"key": c, "label": CATEGORY_LABELS.get(c, c), "count": by_cat.get(c, 0)}
                       for c in FINDING_CATEGORIES],
        "review_statuses": [{"key": s, "count": by_status.get(s, 0)} for s in REVIEW_STATUSES],
        "confidence_levels": ["high", "medium", "low"],
    }


@router.get("/findings")
def list_findings(status: str | None = None, category: list[str] | None = Query(None),
                  manufacturer_id: int | None = None, confidence: str | None = None, source_id: int | None = None,
                  model_id: int | None = None, q: str | None = None, since: datetime | None = None,
                  group: str | None = None, limit: int = Query(50, le=500), offset: int = 0,
                  db: Session = Depends(get_db)) -> dict[str, Any]:
    query, count = _filtered(db, status=status, category=category, manufacturer_id=manufacturer_id,
                             confidence=confidence, source_id=source_id, q=q, since=since, group=group,
                             model_id=model_id)
    rows = db.scalars(query.order_by(Finding.detected_at.desc(), Finding.id.desc()).limit(limit).offset(offset)).unique().all()
    return {"items": [ser.finding(f) for f in rows], "total": db.scalar(count) or 0}


@router.get("/findings/{finding_id}")
def get_finding(finding_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    f = db.get(Finding, finding_id)
    if f is None:
        raise HTTPException(404, "Finding not found")
    return ser.finding(f)


class ReviewIn(BaseModel):
    review_status: Literal["new", "reviewed", "actioned", "dismissed"]
    review_note: str | None = Field(None, max_length=4000)


class BulkReviewIn(ReviewIn):
    ids: list[int] = Field(min_length=1, max_length=1000)


@router.patch("/findings/{finding_id}")
def review_finding(finding_id: int, body: ReviewIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    f = db.get(Finding, finding_id)
    if f is None:
        raise HTTPException(404, "Finding not found")
    f.review_status = body.review_status
    f.reviewed_at = utcnow() if body.review_status != "new" else None
    if body.review_note is not None:
        f.review_note = body.review_note
    db.commit()
    return ser.finding(f)


@router.post("/findings/bulk-review")
def bulk_review(body: BulkReviewIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = db.scalars(select(Finding).where(Finding.id.in_(body.ids))).all()
    now = utcnow()
    for f in rows:
        f.review_status = body.review_status
        f.reviewed_at = now if body.review_status != "new" else None
        if body.review_note:
            f.review_note = body.review_note
    db.commit()
    return {"updated": len(rows)}


@router.get("/reports/findings")
def export_findings(format: Literal["csv", "json", "html"] = "html", status: str | None = None,
                    category: list[str] | None = Query(None), manufacturer_id: int | None = None,
                    confidence: str | None = None, since: datetime | None = None, group: str | None = None,
                    db: Session = Depends(get_db)) -> Response:
    query, _ = _filtered(db, status=status, category=category, manufacturer_id=manufacturer_id,
                         confidence=confidence, source_id=None, q=None, since=since, group=group, model_id=None)
    rows = db.scalars(query.order_by(Finding.manufacturer_id, Finding.detected_at.desc()).limit(20000)).unique().all()
    data = [reports.finding_row(f, f.source.name if f.source else "", f.manufacturer.name if f.manufacturer else "")
            for f in rows]
    filters = ", ".join(f"{k}={v}" for k, v in {"status": status, "category": ",".join(category or []) or None,
                                                "manufacturer_id": manufacturer_id, "confidence": confidence,
                                                "since": since, "group": group}.items() if v) or "none"
    now = datetime.now(timezone.utc)
    meta = {"title": "Wild Moto Intelligence — findings report", "generated_at": now.strftime("%d %b %Y %H:%M UTC"),
            "filters": filters, "count": len(data)}
    stamp = now.strftime("%Y%m%d-%H%M")
    if format == "csv":
        body, media = reports.to_csv(data), "text/csv; charset=utf-8"
    elif format == "json":
        body, media = reports.to_json(data, meta), "application/json"
    else:
        body, media = reports.to_html(data, meta), "text/html; charset=utf-8"
    return Response(body, media_type=media, headers={
        "Content-Disposition": f'attachment; filename="wmi-findings-{stamp}.{format}"'})
