"""Adapter contract.

An adapter turns one configured source into a list of :class:`ExtractedItem`
plus normalised page text and the raw documents it fetched (evidence). Adapters
are pure collection/extraction: they never touch the database and never call AI.

Item ``data`` keys are compared between scans to detect changes. Keys starting
with ``_`` are informational only and never trigger changes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, ClassVar

from wmi.extract.normalise import sha256_text, stable_json
from wmi.net.fetcher import FetchResult, FetchSession


class AdapterError(Exception):
    """Extraction failed (e.g. page structure changed). Message is shown to users."""


class NotModified(Exception):
    """The primary document returned 304 Not Modified."""


@dataclass
class ExtractedItem:
    key: str
    item_type: str  # model | spec_set | press_release | article | page | section
    title: str
    url: str | None = None
    model_name: str | None = None
    model_year: int | None = None
    model_year_evidence: str | None = None
    published_at: datetime | None = None
    data: dict[str, Any] = field(default_factory=dict)

    def comparable(self) -> dict[str, Any]:
        base = {k: v for k, v in self.data.items() if not k.startswith("_")}
        base["title"] = self.title
        base["model_year"] = self.model_year
        return base

    def content_hash(self) -> str:
        return sha256_text(stable_json(self.comparable()))

    def to_json(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "item_type": self.item_type,
            "title": self.title,
            "url": self.url,
            "model_name": self.model_name,
            "model_year": self.model_year,
            "model_year_evidence": self.model_year_evidence,
            "published_at": self.published_at.isoformat() if self.published_at else None,
            "data": self.data,
        }


@dataclass
class SourceInfo:
    """Read-only view of the source being scanned (decoupled from the ORM)."""

    id: int
    name: str
    url: str
    market: str
    source_type: str
    adapter: str
    config: dict[str, Any]
    manufacturer_slug: str
    manufacturer_name: str
    allowed_domains: list[str]


@dataclass
class ScanContext:
    source: SourceInfo
    fetch: FetchSession
    validators: dict[str, tuple[str | None, str | None]] = field(default_factory=dict)
    use_conditional: bool = False
    known_item_keys: set[str] = field(default_factory=set)

    @property
    def config(self) -> dict[str, Any]:
        return self.source.config or {}

    def get(self, url: str, *, conditional: bool = False, accept: str | None = None) -> FetchResult:
        kwargs: dict[str, Any] = {}
        if accept:
            kwargs["accept"] = accept
        if conditional and self.use_conditional and url in self.validators:
            etag, last_modified = self.validators[url]
            kwargs["etag"] = etag
            kwargs["last_modified"] = last_modified
        result = self.fetch.get(url, **kwargs)
        if result.not_modified:
            raise NotModified(url)
        return result


@dataclass
class AdapterResult:
    items: list[ExtractedItem]
    text: str = ""
    documents: list[FetchResult] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)


class Adapter:
    key: ClassVar[str]
    label: ClassVar[str]
    description: ClassVar[str]
    default_source_type: ClassVar[str] = "page"
    #: If True, zero extracted items is treated as an extraction failure (layout change).
    expects_items: ClassVar[bool] = True
    #: What defines a new version: "items" (structured) or "text" (page text).
    version_on: ClassVar[str] = "items"
    #: Raise content_update findings for page-text changes.
    text_findings: ClassVar[bool] = False
    #: JSON-schema-like description of accepted config keys (for the UI/docs).
    config_help: ClassVar[dict[str, str]] = {}

    def collect(self, ctx: ScanContext) -> AdapterResult:  # pragma: no cover - interface
        raise NotImplementedError
