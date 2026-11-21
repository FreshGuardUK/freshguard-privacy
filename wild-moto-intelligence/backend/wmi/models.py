"""ORM models.

Naming: a *source* is one monitored official URL; a *scan* is one execution
against a source; a *snapshot* is a stored version of what a source said when its
content changed; a *source item* is one thing extracted from a source (a model
listing, a press release, a sitemap page, a spec set); a *finding* is a
categorised, reviewable change.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from wmi.db import UTCDateTime, utcnow


class Base(DeclarativeBase):
    type_annotation_map = {datetime: UTCDateTime, dict[str, Any]: JSON, list[Any]: JSON}


# ---------------------------------------------------------------------------
# Enumerations (stored as strings for portability and readable SQL)
# ---------------------------------------------------------------------------

MARKETS = ("GB", "EU", "INTL")
SOURCE_TYPES = (
    "model_range",
    "model_page",
    "spec_page",
    "press_releases",
    "news",
    "sitemap",
    "page",
)
SOURCE_HEALTH = ("never", "healthy", "warning", "error", "blocked", "disabled")
SCAN_STATUSES = (
    "running",
    "baseline",
    "changed",
    "unchanged",
    "not_modified",
    "error",
    "blocked",
    "interrupted",
)
FINDING_CATEGORIES = (
    "new_model",
    "new_model_year",
    "model_revision",
    "new_colour",
    "colour_removed",
    "special_edition",
    "engine_performance",
    "chassis_suspension",
    "electronics_technology",
    "equipment",
    "pricing",
    "discontinued",
    "press_release",
    "spec_update",
    "spec_conflict",
    "page_added",
    "page_updated",
    "content_update",
)
REVIEW_STATUSES = ("new", "reviewed", "actioned", "dismissed")
CONFIDENCE_LEVELS = ("high", "medium", "low")
UK_RELEVANCE = ("uk_official", "international_unconfirmed", "unknown")


class Manufacturer(Base):
    __tablename__ = "manufacturers"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    country: Mapped[str | None] = mapped_column(String(64))
    website_url: Mapped[str | None] = mapped_column(String(500))
    allowed_domains: Mapped[list[Any]] = mapped_column(default=list)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)

    sources: Mapped[list["Source"]] = relationship(back_populates="manufacturer")


class Source(Base):
    __tablename__ = "sources"
    __table_args__ = (UniqueConstraint("manufacturer_id", "name", name="uq_source_name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    manufacturer_id: Mapped[int] = mapped_column(ForeignKey("manufacturers.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    url: Mapped[str] = mapped_column(String(1000))
    market: Mapped[str] = mapped_column(String(8), default="GB")
    source_type: Mapped[str] = mapped_column(String(32))
    adapter: Mapped[str] = mapped_column(String(64))
    config: Mapped[dict[str, Any]] = mapped_column(default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    schedule_hours: Mapped[int] = mapped_column(Integer, default=24)

    # Provenance / verification
    verified: Mapped[bool] = mapped_column(Boolean, default=False)
    verified_at: Mapped[datetime | None]
    verification_note: Mapped[str | None] = mapped_column(Text)
    extraction_method: Mapped[str | None] = mapped_column(String(200))

    # Health
    health: Mapped[str] = mapped_column(String(16), default="never")
    last_scan_at: Mapped[datetime | None]
    last_success_at: Mapped[datetime | None]
    last_change_at: Mapped[datetime | None]
    last_error: Mapped[str | None] = mapped_column(Text)
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0)
    next_scan_at: Mapped[datetime | None] = mapped_column(index=True)
    baseline_established: Mapped[bool] = mapped_column(Boolean, default=False)

    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)

    manufacturer: Mapped[Manufacturer] = relationship(back_populates="sources")


class HttpCacheEntry(Base):
    """Conditional-request validators per URL (ETag / Last-Modified)."""

    __tablename__ = "http_cache"
    # Keyed per source: two sources may share a URL and must not share validators,
    # otherwise one source's request would make the other see "304 Not Modified".
    __table_args__ = (UniqueConstraint("source_id", "url", name="uq_http_cache_source_url"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"))
    url: Mapped[str] = mapped_column(String(1000))
    etag: Mapped[str | None] = mapped_column(String(500))
    last_modified: Mapped[str | None] = mapped_column(String(100))
    # False once the server has errored on a conditional request for this URL.
    conditional_supported: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class Scan(Base):
    __tablename__ = "scans"
    __table_args__ = (Index("ix_scans_source_started", "source_id", "started_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"))
    trigger: Mapped[str] = mapped_column(String(16), default="manual")
    status: Mapped[str] = mapped_column(String(16), default="running")
    started_at: Mapped[datetime] = mapped_column(default=utcnow)
    finished_at: Mapped[datetime | None]
    duration_ms: Mapped[int | None]
    http_status: Mapped[int | None]
    requests_made: Mapped[int] = mapped_column(Integer, default=0)
    bytes_downloaded: Mapped[int] = mapped_column(Integer, default=0)
    items_found: Mapped[int] = mapped_column(Integer, default=0)
    changes_detected: Mapped[int] = mapped_column(Integer, default=0)
    findings_created: Mapped[int] = mapped_column(Integer, default=0)
    # Plain integer (no FK) to avoid a circular scans<->snapshots dependency.
    snapshot_id: Mapped[int | None] = mapped_column(Integer, index=True)
    error_type: Mapped[str | None] = mapped_column(String(64))
    error_message: Mapped[str | None] = mapped_column(Text)
    log: Mapped[list[Any]] = mapped_column(default=list)

    source: Mapped[Source] = relationship()


class Snapshot(Base):
    __tablename__ = "snapshots"
    __table_args__ = (UniqueConstraint("source_id", "version", name="uq_snapshot_version"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"), index=True)
    scan_id: Mapped[int | None] = mapped_column(ForeignKey("scans.id", ondelete="SET NULL"))
    version: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    content_hash: Mapped[str] = mapped_column(String(64))
    items_hash: Mapped[str] = mapped_column(String(64))
    text_hash: Mapped[str] = mapped_column(String(64))
    normalised_text: Mapped[str] = mapped_column(Text, default="")
    items_json: Mapped[list[Any]] = mapped_column(default=list)
    item_count: Mapped[int] = mapped_column(Integer, default=0)

    documents: Mapped[list["SnapshotDocument"]] = relationship(
        back_populates="snapshot", cascade="all, delete-orphan"
    )


class SnapshotDocument(Base):
    """Raw evidence: the exact bytes fetched, gzip-compressed."""

    __tablename__ = "snapshot_documents"

    id: Mapped[int] = mapped_column(primary_key=True)
    snapshot_id: Mapped[int] = mapped_column(ForeignKey("snapshots.id", ondelete="CASCADE"), index=True)
    url: Mapped[str] = mapped_column(String(1000))
    final_url: Mapped[str] = mapped_column(String(1000))
    http_status: Mapped[int] = mapped_column(Integer)
    content_type: Mapped[str | None] = mapped_column(String(200))
    fetched_at: Mapped[datetime] = mapped_column(default=utcnow)
    raw_sha256: Mapped[str] = mapped_column(String(64))
    raw_size: Mapped[int] = mapped_column(Integer)
    raw_gz: Mapped[bytes] = mapped_column(LargeBinary)

    snapshot: Mapped[Snapshot] = relationship(back_populates="documents")


class SourceItem(Base):
    __tablename__ = "source_items"
    __table_args__ = (UniqueConstraint("source_id", "item_key", name="uq_source_item_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"), index=True)
    item_key: Mapped[str] = mapped_column(String(500))
    item_type: Mapped[str] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(String(500))
    url: Mapped[str | None] = mapped_column(String(1000))
    model_name: Mapped[str | None] = mapped_column(String(200))
    model_year: Mapped[int | None]
    published_at: Mapped[datetime | None]
    data: Mapped[dict[str, Any]] = mapped_column(default=dict)
    content_hash: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), default="active")  # active | missing | removed
    missing_count: Mapped[int] = mapped_column(Integer, default=0)
    first_seen_at: Mapped[datetime] = mapped_column(default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(default=utcnow)
    first_seen_scan_id: Mapped[int | None] = mapped_column(ForeignKey("scans.id", ondelete="SET NULL"))
    model_id: Mapped[int | None] = mapped_column(ForeignKey("models.id", ondelete="SET NULL"), index=True)


class Finding(Base):
    __tablename__ = "findings"
    __table_args__ = (
        Index("ix_findings_review_detected", "review_status", "detected_at"),
        Index("ix_findings_manufacturer", "manufacturer_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    dedupe_key: Mapped[str] = mapped_column(String(64), unique=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"), index=True)
    scan_id: Mapped[int | None] = mapped_column(ForeignKey("scans.id", ondelete="SET NULL"))
    manufacturer_id: Mapped[int] = mapped_column(ForeignKey("manufacturers.id", ondelete="CASCADE"))
    source_item_id: Mapped[int | None] = mapped_column(ForeignKey("source_items.id", ondelete="SET NULL"))
    model_id: Mapped[int | None] = mapped_column(ForeignKey("models.id", ondelete="SET NULL"))
    model_name: Mapped[str | None] = mapped_column(String(200))
    model_year: Mapped[int | None]
    category: Mapped[str] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(String(500))
    field: Mapped[str | None] = mapped_column(String(200))
    previous_value: Mapped[str | None] = mapped_column(Text)
    new_value: Mapped[str | None] = mapped_column(Text)
    source_url: Mapped[str] = mapped_column(String(1000))
    item_url: Mapped[str | None] = mapped_column(String(1000))
    detected_at: Mapped[datetime] = mapped_column(default=utcnow)
    published_at: Mapped[datetime | None]
    uk_relevance: Mapped[str] = mapped_column(String(32), default="unknown")
    confidence: Mapped[str] = mapped_column(String(8), default="low")
    evidence: Mapped[list[Any]] = mapped_column(default=list)
    review_status: Mapped[str] = mapped_column(String(16), default="new")
    reviewed_at: Mapped[datetime | None]
    review_note: Mapped[str | None] = mapped_column(Text)
    snapshot_id: Mapped[int | None] = mapped_column(ForeignKey("snapshots.id", ondelete="SET NULL"))
    previous_snapshot_id: Mapped[int | None] = mapped_column(ForeignKey("snapshots.id", ondelete="SET NULL"))

    source: Mapped[Source] = relationship()
    manufacturer: Mapped[Manufacturer] = relationship()


# ---------------------------------------------------------------------------
# Central model catalogue
# ---------------------------------------------------------------------------


class MotorcycleModel(Base):
    __tablename__ = "models"
    __table_args__ = (UniqueConstraint("manufacturer_id", "slug", name="uq_model_slug"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    manufacturer_id: Mapped[int] = mapped_column(ForeignKey("manufacturers.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    slug: Mapped[str] = mapped_column(String(200))
    family: Mapped[str | None] = mapped_column(String(200))
    category: Mapped[str | None] = mapped_column(String(100))
    official_url: Mapped[str | None] = mapped_column(String(1000))
    uk_price_text: Mapped[str | None] = mapped_column(String(64))
    latest_model_year: Mapped[int | None]
    status: Mapped[str] = mapped_column(String(32), default="active")  # active | possibly_discontinued
    first_seen_at: Mapped[datetime] = mapped_column(default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(default=utcnow)

    manufacturer: Mapped[Manufacturer] = relationship()
    aliases: Mapped[list["ModelAlias"]] = relationship(cascade="all, delete-orphan")
    years: Mapped[list["ModelYear"]] = relationship(cascade="all, delete-orphan")


class ModelAlias(Base):
    __tablename__ = "model_aliases"
    __table_args__ = (UniqueConstraint("model_id", "normalised", name="uq_model_alias"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    model_id: Mapped[int] = mapped_column(ForeignKey("models.id", ondelete="CASCADE"), index=True)
    alias: Mapped[str] = mapped_column(String(200))
    normalised: Mapped[str] = mapped_column(String(200), index=True)


class ModelYear(Base):
    __tablename__ = "model_years"
    __table_args__ = (UniqueConstraint("model_id", "year", name="uq_model_year"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    model_id: Mapped[int] = mapped_column(ForeignKey("models.id", ondelete="CASCADE"), index=True)
    year: Mapped[int]
    evidence: Mapped[str | None] = mapped_column(Text)
    source_id: Mapped[int | None] = mapped_column(ForeignKey("sources.id", ondelete="SET NULL"))
    first_seen_at: Mapped[datetime] = mapped_column(default=utcnow)


class ColourOption(Base):
    __tablename__ = "colour_options"
    # One row per source: each official source's colour observations keep their own provenance.
    __table_args__ = (UniqueConstraint("model_id", "model_year", "name", "source_id", name="uq_colour_source"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    model_id: Mapped[int] = mapped_column(ForeignKey("models.id", ondelete="CASCADE"), index=True)
    model_year: Mapped[int | None]
    name: Mapped[str] = mapped_column(String(200))
    code: Mapped[str | None] = mapped_column(String(64))
    source_id: Mapped[int | None] = mapped_column(ForeignKey("sources.id", ondelete="SET NULL"))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    first_seen_at: Mapped[datetime] = mapped_column(default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(default=utcnow)


class SpecValue(Base):
    """One observed specification value, with provenance. Never overwritten:
    superseded values keep ``current=False`` so history and conflicts are visible."""

    __tablename__ = "spec_values"
    __table_args__ = (Index("ix_spec_model_field", "model_id", "field_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    model_id: Mapped[int] = mapped_column(ForeignKey("models.id", ondelete="CASCADE"))
    model_year: Mapped[int | None]
    group: Mapped[str | None] = mapped_column(String(120))
    field: Mapped[str] = mapped_column(String(200))
    field_key: Mapped[str] = mapped_column(String(200))
    value_raw: Mapped[str] = mapped_column(Text)
    value_num: Mapped[float | None] = mapped_column(Float)
    unit: Mapped[str | None] = mapped_column(String(32))
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"))
    snapshot_id: Mapped[int | None] = mapped_column(ForeignKey("snapshots.id", ondelete="SET NULL"))
    observed_at: Mapped[datetime] = mapped_column(default=utcnow)
    current: Mapped[bool] = mapped_column(Boolean, default=True)


# ---------------------------------------------------------------------------
# Dealerships
# ---------------------------------------------------------------------------


class Dealership(Base):
    __tablename__ = "dealerships"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    website_url: Mapped[str] = mapped_column(String(500))
    domain: Mapped[str] = mapped_column(String(255))
    brands: Mapped[list[Any]] = mapped_column(default=list)  # manufacturer slugs
    categories: Mapped[list[Any]] = mapped_column(default=list)
    crawl_paths: Mapped[list[Any]] = mapped_column(default=list)  # in-scope path prefixes
    max_pages: Mapped[int] = mapped_column(Integer, default=200)
    monitoring_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    last_audit_at: Mapped[datetime | None]
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


# ---------------------------------------------------------------------------
# AI cost control & settings
# ---------------------------------------------------------------------------


class AiUsage(Base):
    __tablename__ = "ai_usage"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow, index=True)
    provider: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(100))
    operation: Mapped[str] = mapped_column(String(64))
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    usage_exact: Mapped[bool] = mapped_column(Boolean, default=False)
    cost_estimated: Mapped[bool] = mapped_column(Boolean, default=True)
    status: Mapped[str] = mapped_column(String(16), default="ok")
    error: Mapped[str | None] = mapped_column(Text)


class AppSetting(Base):
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[dict[str, Any]] = mapped_column(default=dict)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)
