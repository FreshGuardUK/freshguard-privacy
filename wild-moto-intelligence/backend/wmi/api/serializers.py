"""Model → JSON dict conversion (explicit, so internal columns never leak)."""

from __future__ import annotations

from typing import Any

from wmi.models import Dealership, Finding, Manufacturer, Scan, Snapshot, Source, SourceItem
from wmi.monitor.classify import CATEGORY_LABELS


def manufacturer(m: Manufacturer, **extra: Any) -> dict[str, Any]:
    return {"id": m.id, "slug": m.slug, "name": m.name, "country": m.country, "website_url": m.website_url,
            "allowed_domains": m.allowed_domains or [], "active": m.active, "notes": m.notes, **extra}


def source(s: Source, *, running: bool = False) -> dict[str, Any]:
    return {
        "id": s.id, "manufacturer_id": s.manufacturer_id,
        "manufacturer_name": s.manufacturer.name if s.manufacturer else None,
        "name": s.name, "url": s.url, "market": s.market, "source_type": s.source_type, "adapter": s.adapter,
        "config": s.config or {}, "enabled": s.enabled, "schedule_hours": s.schedule_hours,
        "verified": s.verified, "verified_at": s.verified_at, "verification_note": s.verification_note,
        "extraction_method": s.extraction_method, "health": s.health, "last_scan_at": s.last_scan_at,
        "last_success_at": s.last_success_at, "last_change_at": s.last_change_at, "last_error": s.last_error,
        "consecutive_failures": s.consecutive_failures, "next_scan_at": s.next_scan_at,
        "baseline_established": s.baseline_established, "running": running,
        "created_at": s.created_at, "updated_at": s.updated_at,
    }


def scan(sc: Scan, *, include_log: bool = False) -> dict[str, Any]:
    d = {
        "id": sc.id, "source_id": sc.source_id, "source_name": sc.source.name if sc.source else None,
        "manufacturer_name": sc.source.manufacturer.name if sc.source and sc.source.manufacturer else None,
        "trigger": sc.trigger, "status": sc.status, "started_at": sc.started_at, "finished_at": sc.finished_at,
        "duration_ms": sc.duration_ms, "http_status": sc.http_status, "requests_made": sc.requests_made,
        "bytes_downloaded": sc.bytes_downloaded, "items_found": sc.items_found,
        "changes_detected": sc.changes_detected, "findings_created": sc.findings_created,
        "snapshot_id": sc.snapshot_id, "error_type": sc.error_type, "error_message": sc.error_message,
    }
    if include_log:
        d["log"] = sc.log or []
    return d


def snapshot(sn: Snapshot, *, full: bool = False) -> dict[str, Any]:
    d = {
        "id": sn.id, "source_id": sn.source_id, "scan_id": sn.scan_id, "version": sn.version,
        "created_at": sn.created_at, "content_hash": sn.content_hash, "item_count": sn.item_count,
        "documents": [{"id": doc.id, "url": doc.url, "final_url": doc.final_url, "http_status": doc.http_status,
                       "content_type": doc.content_type, "raw_size": doc.raw_size, "raw_sha256": doc.raw_sha256,
                       "fetched_at": doc.fetched_at} for doc in sn.documents],
    }
    if full:
        d["normalised_text"] = sn.normalised_text
        d["items"] = sn.items_json
    return d


def source_item(si: SourceItem) -> dict[str, Any]:
    return {"id": si.id, "source_id": si.source_id, "item_key": si.item_key, "item_type": si.item_type,
            "title": si.title, "url": si.url, "model_name": si.model_name, "model_year": si.model_year,
            "published_at": si.published_at, "data": si.data or {}, "status": si.status,
            "missing_count": si.missing_count, "first_seen_at": si.first_seen_at, "last_seen_at": si.last_seen_at,
            "model_id": si.model_id}


def finding(f: Finding) -> dict[str, Any]:
    return {
        "id": f.id, "source_id": f.source_id, "source_name": f.source.name if f.source else None,
        "scan_id": f.scan_id, "manufacturer_id": f.manufacturer_id,
        "manufacturer_name": f.manufacturer.name if f.manufacturer else None,
        "model_id": f.model_id, "model_name": f.model_name, "model_year": f.model_year,
        "category": f.category, "category_label": CATEGORY_LABELS.get(f.category, f.category),
        "title": f.title, "field": f.field, "previous_value": f.previous_value, "new_value": f.new_value,
        "source_url": f.source_url, "item_url": f.item_url, "detected_at": f.detected_at,
        "published_at": f.published_at, "uk_relevance": f.uk_relevance, "confidence": f.confidence,
        "evidence": f.evidence or [], "review_status": f.review_status, "reviewed_at": f.reviewed_at,
        "review_note": f.review_note, "snapshot_id": f.snapshot_id, "previous_snapshot_id": f.previous_snapshot_id,
        "source_market": f.source.market if f.source else None,
    }


def dealership(d: Dealership) -> dict[str, Any]:
    return {"id": d.id, "name": d.name, "website_url": d.website_url, "domain": d.domain, "brands": d.brands or [],
            "categories": d.categories or [], "crawl_paths": d.crawl_paths or [], "max_pages": d.max_pages,
            "monitoring_enabled": d.monitoring_enabled, "last_audit_at": d.last_audit_at, "notes": d.notes,
            "created_at": d.created_at, "updated_at": d.updated_at}
