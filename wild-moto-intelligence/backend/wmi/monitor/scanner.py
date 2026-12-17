"""Scan pipeline: fetch → extract → diff → classify → version → catalogue → findings.

Design points:

* The first successful scan of a source is a **baseline**: items, a snapshot and
  catalogue data are stored, but no findings are raised.
* Extraction that returns no items (for adapters that expect items) is treated
  as a failure — previous data is kept, nothing is marked removed. A sudden
  drop of more than half of the items is likewise treated as suspicious and
  removals are not processed for that scan.
* A model must be absent from ``missing_scans_before_discontinued``
  consecutive scans before a "possibly discontinued" finding is raised.
* Findings are de-duplicated by a content hash, so re-scans never repeat them.
* This module never imports :mod:`wmi.ai` — routine monitoring is AI-free.
"""

from __future__ import annotations

import gzip
import hashlib
import logging
import threading
import time
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from wmi.adapters import get_adapter
from wmi.adapters.base import Adapter, AdapterError, AdapterResult, ExtractedItem, NotModified, ScanContext, SourceInfo
from wmi.config import get_settings
from wmi.db import session_scope, utcnow
from wmi.extract.normalise import sha256_text, stable_json
from wmi.models import Finding, HttpCacheEntry, MotorcycleModel, Scan, Snapshot, SnapshotDocument, Source, SourceItem
from wmi.monitor.catalogue import CatalogueIndex, update_catalogue
from wmi.monitor.classify import ClassifyContext, FindingDraft, classify, classify_text_change
from wmi.monitor.diff import ItemChange, diff_items, text_diff
from wmi.net.fetcher import Fetcher, FetchError, FetchSession, get_shared_fetcher

log = logging.getLogger(__name__)

_locks: dict[int, threading.Lock] = {}
_locks_guard = threading.Lock()


def _lock_for(source_id: int) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(source_id, threading.Lock())


def is_running(source_id: int) -> bool:
    return _lock_for(source_id).locked()


@dataclass
class ScanOutcome:
    source_id: int
    status: str
    scan_id: int | None = None
    findings_created: int = 0
    changes_detected: int = 0
    items_found: int = 0
    error: str | None = None
    warning: bool = False  # this scan succeeded but raised a data-quality warning
    log: list[str] = field(default_factory=list)


def source_info(src: Source) -> SourceInfo:
    m = src.manufacturer
    return SourceInfo(
        id=src.id, name=src.name, url=src.url, market=src.market, source_type=src.source_type,
        adapter=src.adapter, config=dict(src.config or {}), manufacturer_slug=m.slug,
        manufacturer_name=m.name, allowed_domains=list(m.allowed_domains or []),
    )


def scan_source(source_id: int, *, trigger: str = "manual", fetcher: Fetcher | None = None,
                force_full: bool = False) -> ScanOutcome:
    """Scan one source. Safe to call from any thread; concurrent scans of the same source are refused."""
    lock = _lock_for(source_id)
    if not lock.acquire(blocking=False):
        return ScanOutcome(source_id, "already_running", error="A scan of this source is already running")
    try:
        return _scan(source_id, trigger, fetcher, force_full)
    finally:
        lock.release()


def _scan(source_id: int, trigger: str, fetcher: Fetcher | None, force_full: bool) -> ScanOutcome:
    settings = get_settings()
    with session_scope() as s:
        src = s.get(Source, source_id)
        if src is None:
            raise ValueError(f"Source {source_id} not found")
        info = source_info(src)
        scan = Scan(source_id=src.id, trigger=trigger, status="running", started_at=utcnow())
        s.add(scan)
        s.flush()
        scan_id = scan.id
        baseline = not src.baseline_established
        known = set(s.scalars(select(SourceItem.item_key).where(SourceItem.source_id == src.id)).all())
        validators = {
            r.url: (r.etag, r.last_modified)
            for r in s.scalars(select(HttpCacheEntry).where(HttpCacheEntry.source_id == src.id)).all()
            if r.conditional_supported
        }
        has_snapshot = s.scalar(select(Snapshot.id).where(Snapshot.source_id == src.id).limit(1)) is not None
        use_conditional = (not baseline) and has_snapshot and not force_full and trigger != "weekly"

    fetch = FetchSession(fetcher or get_shared_fetcher(), info.allowed_domains)
    ctx = ScanContext(source=info, fetch=fetch, validators=validators, use_conditional=use_conditional,
                      known_item_keys=set() if baseline else known)
    started = time.monotonic()
    result: AdapterResult | None = None
    status: str | None = None
    error: tuple[str, str, int | None] | None = None
    try:
        adapter = get_adapter(info.adapter)
        result = adapter.collect(ctx)
    except NotModified:
        status = "not_modified"
    except FetchError as exc:
        status = "blocked" if exc.kind == "robots" else "error"
        error = (exc.kind, str(exc), exc.status_code)
    except AdapterError as exc:
        status = "error"
        error = ("extraction", str(exc), None)
    except KeyError as exc:
        status = "error"
        error = ("configuration", str(exc), None)
    except Exception as exc:  # defensive: never crash the scheduler
        log.exception("Unexpected error scanning source %s", source_id)
        status = "error"
        error = ("internal", f"{type(exc).__name__}: {exc}", None)

    if result is not None and adapter.expects_items and not result.items:
        status = "error"
        error = ("extraction_empty",
                 "No items were extracted — the page layout may have changed. Previous data has been kept unchanged.",
                 None)
        result = None

    duration_ms = int((time.monotonic() - started) * 1000)
    with session_scope() as s:
        src = s.get(Source, source_id)
        scan = s.get(Scan, scan_id)
        assert src is not None and scan is not None
        scan.requests_made = fetch.requests
        scan.bytes_downloaded = fetch.bytes
        scan.duration_ms = duration_ms
        scan.finished_at = utcnow()
        if fetch.results:
            scan.http_status = fetch.results[-1].status_code
        now = utcnow()
        src.last_scan_at = now
        outcome = ScanOutcome(source_id, status or "ok", scan_id)

        if status in ("error", "blocked"):
            kind, message, code = error  # type: ignore[misc]
            scan.status = status
            scan.error_type = kind
            scan.error_message = message
            scan.http_status = code or scan.http_status
            src.consecutive_failures = (src.consecutive_failures or 0) + 1
            if status == "blocked":
                src.health = "blocked"  # robots.txt decision: not transient
            elif src.consecutive_failures >= settings.failures_before_error:
                src.health = "error"
            else:
                # One-off failures (server hiccups, timeouts) are common on real sites:
                # show a warning and retry before raising an error.
                src.health = "warning"
            src.last_error = f"{kind}: {message}"
            backoff_hours = min(src.schedule_hours, 2 ** (src.consecutive_failures - 1))
            src.next_scan_at = now + timedelta(hours=backoff_hours)
            fetch.note(f"Scan failed ({kind}): {message}. Next attempt in {backoff_hours}h.")
            outcome.error = message
        elif status == "not_modified":
            scan.status = "not_modified"
            _mark_success(src, now)
            fetch.note("Server reported the primary document unchanged (304 Not Modified).")
        else:
            assert result is not None
            _process(s, src, info, scan, adapter, result, baseline, settings, fetch, outcome)
            _mark_success(src, now, keep_warning=outcome.warning)
        scan.log = list(fetch.log)
        outcome.status = scan.status
        outcome.log = list(fetch.log)
        outcome.items_found = scan.items_found
        outcome.changes_detected = scan.changes_detected
        outcome.findings_created = scan.findings_created
    log.info("Scan %s of source %s (%s): %s, %s findings", scan_id, source_id, info.name, outcome.status,
             outcome.findings_created)
    return outcome


def _mark_success(src: Source, now, *, keep_warning: bool = False) -> None:
    """A successful scan clears earlier failures; only a warning raised by *this* scan stays."""
    src.last_success_at = now
    src.consecutive_failures = 0
    src.last_error = None
    src.health = "warning" if keep_warning else "healthy"
    src.next_scan_at = now + timedelta(hours=src.schedule_hours)


def _items_hash(items: list[ExtractedItem]) -> str:
    return sha256_text(stable_json(sorted((i.key, i.content_hash()) for i in items)))


def _stored_comparable(si: SourceItem) -> dict[str, Any]:
    data = {k: v for k, v in (si.data or {}).items() if not k.startswith("_")}
    data["title"] = si.title
    data["model_year"] = si.model_year
    data["_item_type"] = si.item_type
    data["_url"] = si.url
    return data


def _process(s: Session, src: Source, info: SourceInfo, scan: Scan, adapter: Adapter, result: AdapterResult,
             baseline: bool, settings, fetch: FetchSession, outcome: ScanOutcome) -> None:
    now = utcnow()
    items = result.items
    items_hash = _items_hash(items)
    text_hash = sha256_text(result.text or "")
    content_hash = items_hash if adapter.version_on == "items" else text_hash
    latest = s.scalar(select(Snapshot).where(Snapshot.source_id == src.id).order_by(Snapshot.version.desc()).limit(1))

    stored = {si.item_key: si for si in s.scalars(select(SourceItem).where(SourceItem.source_id == src.id)).all()}
    previous = {k: _stored_comparable(si) for k, si in stored.items()}
    previous_status = {k: si.status for k, si in stored.items()}
    index = CatalogueIndex(s, src.manufacturer_id)
    cctx = ClassifyContext(source=info, structured=adapter.version_on == "items", lookup=index.lookup,
                           mentions=index.mentions, missing_scans=settings.missing_scans_before_discontinued)

    # --- Item changes ---------------------------------------------------------
    changes: list[ItemChange] = [] if baseline else diff_items(previous, previous_status, items)
    current_keys = {i.key for i in items}
    active_before = sum(1 for st in previous_status.values() if st in ("active", "missing"))
    suspicious_drop = active_before >= 10 and len(items) < active_before * 0.5
    if suspicious_drop:
        outcome.warning = True
        fetch.note(f"Item count fell from {active_before} to {len(items)}; removals not processed this scan "
                   "(possible partial page or layout change).")
        scan.error_message = "Warning: unusually large drop in extracted items; removals skipped."
    else:
        for key, si in stored.items():
            if key in current_keys or si.status == "removed":
                continue
            si.missing_count = (si.missing_count or 0) + 1
            if si.missing_count >= settings.missing_scans_before_discontinued:
                si.status = "removed"
                if not baseline:
                    changes.append(ItemChange("removed", key, previous[key], None))
            else:
                si.status = "missing"

    drafts: list[FindingDraft] = []
    for ch in changes:
        drafts.extend(classify(ch, cctx))

    # --- Page-text change (text-versioned adapters) ----------------------------
    text_changed = latest is not None and latest.text_hash != text_hash
    if not baseline and adapter.text_findings and text_changed and latest is not None:
        diff_txt, changed_chars = text_diff(latest.normalised_text, result.text)
        if changed_chars >= settings.min_text_change_chars:
            drafts.append(classify_text_change(diff_txt, changed_chars, cctx, result.meta.get("page_title")))
        else:
            fetch.note(f"Ignored minor text change ({changed_chars} characters).")

    # --- Upsert items ----------------------------------------------------------------
    for item in items:
        si = stored.get(item.key)
        if si is None:
            si = SourceItem(source_id=src.id, item_key=item.key, first_seen_at=now, first_seen_scan_id=scan.id,
                            item_type=item.item_type, title=item.title, content_hash="")
            s.add(si)
            stored[item.key] = si
        merged = {k: v for k, v in (si.data or {}).items() if k.startswith("_") and k not in item.data}
        merged.update(item.data)
        si.item_type = item.item_type
        si.title = item.title[:500]
        si.url = item.url
        si.model_name = item.model_name
        si.model_year = item.model_year
        si.published_at = item.published_at or si.published_at
        si.data = merged
        si.content_hash = item.content_hash()
        si.status = "active"
        si.missing_count = 0
        si.last_seen_at = now
    s.flush()

    # --- Snapshot (new version only when content changed) ------------------------------
    snapshot_id = latest.id if latest else None
    new_version = latest is None or latest.content_hash != content_hash
    if new_version:
        snap = Snapshot(source_id=src.id, scan_id=scan.id, version=(latest.version + 1) if latest else 1,
                        content_hash=content_hash, items_hash=items_hash, text_hash=text_hash,
                        normalised_text=(result.text or "")[:2_000_000],
                        items_json=[i.to_json() for i in items], item_count=len(items))
        for doc in result.documents:
            snap.documents.append(SnapshotDocument(
                url=doc.url, final_url=doc.final_url, http_status=doc.status_code, content_type=doc.content_type,
                raw_sha256=hashlib.sha256(doc.content).hexdigest(), raw_size=len(doc.content),
                raw_gz=gzip.compress(doc.content, compresslevel=6)))
        s.add(snap)
        s.flush()
        snapshot_id = snap.id
    scan.snapshot_id = snapshot_id

    # --- Catalogue -----------------------------------------------------------------------
    links, conflicts = update_catalogue(s, manufacturer_id=src.manufacturer_id, source_id=src.id, market=src.market,
                                        items=items, snapshot_id=snapshot_id, index=index)
    for key, model_id in links.items():
        if key in stored:
            stored[key].model_id = model_id
    for c in conflicts:
        drafts.append(FindingDraft(
            category="spec_conflict", title=f"{info.manufacturer_name} {c.model_name}: '{c.field}' differs between sources",
            item_key=f"conflict:{c.model_id}:{c.field}", model_name=c.model_name, model_id=c.model_id,
            model_year=c.model_year, field=c.field, previous_value=c.other_value, new_value=c.this_value,
            item_url=info.url, confidence="medium",
            evidence=[{"rule": "source_disagreement",
                       "detail": f"This source says '{c.this_value}'; source #{c.other_source_id} says '{c.other_value}'. "
                                 "Neither value was overwritten."}],
            uk_relevance="uk_official" if info.market == "GB" else "international_unconfirmed"))

    # --- Findings (deduplicated) --------------------------------------------------------
    created = 0
    seen_keys: set[str] = set()
    for d in drafts:
        key = d.dedupe_key(src.id)
        if key in seen_keys or s.scalar(select(Finding.id).where(Finding.dedupe_key == key)) is not None:
            continue
        seen_keys.add(key)
        item = stored.get(d.item_key or "")
        model_id = d.model_id or (item.model_id if item else None)
        s.add(Finding(
            dedupe_key=key, source_id=src.id, scan_id=scan.id, manufacturer_id=src.manufacturer_id,
            source_item_id=item.id if item else None, model_id=model_id, model_name=d.model_name,
            model_year=d.model_year, category=d.category, title=d.title[:500], field=d.field,
            previous_value=d.previous_value, new_value=d.new_value, source_url=src.url, item_url=d.item_url,
            detected_at=now, published_at=d.published_at, uk_relevance=d.uk_relevance, confidence=d.confidence,
            evidence=d.evidence, review_status="new", snapshot_id=snapshot_id,
            previous_snapshot_id=latest.id if latest else None))
        created += 1
        if d.category == "discontinued" and model_id:
            model = s.get(MotorcycleModel, model_id)
            if model:
                model.status = "possibly_discontinued"

    # --- HTTP validators ---------------------------------------------------------------
    for doc in result.documents:
        if not (doc.etag or doc.last_modified or doc.conditional_rejected):
            continue
        row = s.scalar(select(HttpCacheEntry).where(HttpCacheEntry.source_id == src.id, HttpCacheEntry.url == doc.url))
        if row is None:
            row = HttpCacheEntry(source_id=src.id, url=doc.url)
            s.add(row)
        if doc.conditional_rejected:
            row.conditional_supported = False
            row.etag = row.last_modified = None
            fetch.note(f"Conditional requests disabled for {doc.url} (server errors on them).")
        elif row.conditional_supported is not False:
            row.etag, row.last_modified = doc.etag, doc.last_modified

    # --- Scan record ---------------------------------------------------------------------
    for note in result.notes:
        fetch.note(note)
    scan.items_found = len(items)
    scan.changes_detected = len(changes) + (1 if (text_changed and adapter.text_findings) else 0)
    scan.findings_created = created
    if baseline:
        scan.status = "baseline"
        src.baseline_established = True
        fetch.note(f"Baseline established: {len(items)} items stored; no findings raised on a first scan.")
    elif new_version or created:
        scan.status = "changed"
        src.last_change_at = now
    else:
        scan.status = "unchanged"
    if created:
        src.last_change_at = now


def mark_interrupted_scans() -> int:
    """On start-up, close scans left 'running' by a crash or shutdown."""
    with session_scope() as s:
        res = s.execute(
            update(Scan).where(Scan.status == "running").values(
                status="interrupted", finished_at=utcnow(),
                error_type="interrupted", error_message="Application stopped before the scan finished")
        )
        return res.rowcount or 0
