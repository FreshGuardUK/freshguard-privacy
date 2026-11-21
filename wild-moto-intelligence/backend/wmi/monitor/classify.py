"""Change classification: diff → categorised, evidenced finding drafts.

Confidence is a label derived from named rules, never a guessed percentage:

* **high** — structured extraction from an official UK source, and the changed
  value is explicit on the page/feed (e.g. a parsed price, a ``productYear``
  field, a feed publication date);
* **medium** — official source but the value is inferred (model year from an
  image path or URL), the source is not UK-specific, or the item comes from a
  heuristic extractor (heading sections, sitemaps);
* **low** — page-text differences, lastmod changes or other weak signals.

Every draft carries the evidence list explaining its label.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from dataclasses import field as dc_field
from datetime import datetime
from typing import Any, Callable

from wmi.adapters.base import ExtractedItem, SourceInfo
from wmi.extract.normalise import slugify
from wmi.extract.parsers import categorise_spec_field
from wmi.monitor.diff import FieldChange, ItemChange

CATEGORY_LABELS = {
    "new_model": "New model",
    "new_model_year": "New model year",
    "model_revision": "Model revision",
    "new_colour": "New colour",
    "colour_removed": "Colour removed",
    "special_edition": "Special edition",
    "engine_performance": "Engine / performance",
    "chassis_suspension": "Chassis / suspension",
    "electronics_technology": "Electronics / technology",
    "equipment": "Equipment",
    "pricing": "Pricing",
    "discontinued": "Possibly discontinued",
    "press_release": "Press release",
    "spec_update": "Specification update",
    "spec_conflict": "Specification conflict",
    "page_added": "New page",
    "page_updated": "Page updated",
    "content_update": "Content update",
}

EDITION_RX = re.compile(
    r"\b(special edition|limited edition|anniversary|works edition|launch edition|final edition|"
    r"black edition|chrome edition|gold line|icon edition|edition|SE|TFC)\b",
    re.I,
)
EXPLICIT_YEAR_EVIDENCE = re.compile(r"model-year code|SKU prefix|productYear|qualifying", re.I)


@dataclass
class CatalogueEntry:
    model_id: int
    name: str
    latest_year: int | None
    years: set[int] = dc_field(default_factory=set)


@dataclass
class ClassifyContext:
    source: SourceInfo
    structured: bool
    lookup: Callable[[str], CatalogueEntry | None]
    mentions: Callable[[str], CatalogueEntry | None]
    missing_scans: int = 2


@dataclass
class FindingDraft:
    category: str
    title: str
    item_key: str | None
    model_name: str | None = None
    model_year: int | None = None
    field: str | None = None
    previous_value: str | None = None
    new_value: str | None = None
    item_url: str | None = None
    published_at: datetime | None = None
    confidence: str = "low"
    evidence: list[dict[str, str]] = dc_field(default_factory=list)
    uk_relevance: str = "unknown"
    model_id: int | None = None

    def dedupe_key(self, source_id: int) -> str:
        raw = "|".join(str(x) for x in (source_id, self.category, self.item_key, self.field,
                                        self.previous_value, self.new_value))
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _ev(rule: str, detail: str) -> dict[str, str]:
    return {"rule": rule, "detail": detail}


def _base_evidence(ctx: ClassifyContext) -> list[dict[str, str]]:
    market = "UK" if ctx.source.market == "GB" else ctx.source.market
    ev = [_ev("official_source", f"Official {market} source: {ctx.source.name} ({ctx.source.url})")]
    if ctx.structured:
        ev.append(_ev("structured_extraction", f"Structured extraction by adapter '{ctx.source.adapter}'"))
    else:
        ev.append(_ev("heuristic_extraction", f"Heuristic/text extraction by adapter '{ctx.source.adapter}'"))
    return ev


def _uk(ctx: ClassifyContext) -> str:
    return "uk_official" if ctx.source.market == "GB" else "international_unconfirmed"


def _confidence(ctx: ClassifyContext, *, explicit: bool = True) -> str:
    if ctx.source.market == "GB" and ctx.structured and explicit:
        return "high"
    if ctx.source.market != "GB" and not ctx.structured:
        return "low"
    return "medium"


def _fmt(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, list):
        return ", ".join(str(v) for v in value) or None
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _name(item: ExtractedItem | None, old: dict[str, Any] | None) -> str:
    if item is not None:
        return item.model_name or item.title
    return (old or {}).get("title") or "Unknown"


def classify(change: ItemChange, ctx: ClassifyContext) -> list[FindingDraft]:
    if change.kind == "added":
        return _classify_added(change.new, ctx)  # type: ignore[arg-type]
    if change.kind == "removed":
        return _classify_removed(change, ctx)
    if change.kind == "returned":
        return _classify_returned(change, ctx)
    return _classify_modified(change, ctx)


# ---------------------------------------------------------------------------
# Added
# ---------------------------------------------------------------------------


def _classify_added(item: ExtractedItem, ctx: ClassifyContext) -> list[FindingDraft]:
    cfg = ctx.source.config or {}
    mfr = ctx.source.manufacturer_name
    ev = _base_evidence(ctx)
    ev.append(_ev("first_seen", f"Item '{item.title}' not present in any previous scan of this source"))

    if item.item_type in ("press_release", "article"):
        category = cfg.get("new_item_category", "press_release")
        title = item.data.get("_page_title") or item.title
        mention = ctx.mentions(title)
        if item.published_at:
            ev.append(_ev("publication_date", f"Publication date {item.published_at:%d %b %Y} from the source"))
        if item.data.get("_page_title"):
            ev.append(_ev("title_from_page", "Title read from the article's own page data"))
        if item.model_year:
            ev.append(_ev("model_year", item.model_year_evidence or f"Model year {item.model_year}"))
        if mention:
            ev.append(_ev("mentions_model", f"Title mentions catalogue model '{mention.name}'"))
        explicit = ctx.source.adapter == "generic_rss"
        return [FindingDraft(
            category=category, title=f"{mfr}: {title}", item_key=item.key,
            model_name=mention.name if mention else None, model_id=mention.model_id if mention else None,
            model_year=item.model_year, new_value=title, item_url=item.url, published_at=item.published_at,
            confidence="high" if (explicit and ctx.source.market == "GB") else "medium",
            evidence=ev, uk_relevance=_uk(ctx),
        )]

    if item.item_type == "page":
        is_model = bool(item.data.get("_is_model_page"))
        if is_model:
            ev.append(_ev("model_page_pattern", "URL matches this source's model-page pattern"))
        if item.data.get("lastmod"):
            ev.append(_ev("lastmod", f"Sitemap lastmod {item.data['lastmod']}"))
        if item.model_year:
            ev.append(_ev("model_year", item.model_year_evidence or str(item.model_year)))
        return [FindingDraft(
            category="page_added",
            title=(f"{mfr}: new model page published — {item.title}" if is_model else f"{mfr}: new page — {item.title}"),
            item_key=item.key, model_year=item.model_year, new_value=item.url, item_url=item.url,
            confidence="medium" if is_model else "low", evidence=ev, uk_relevance=_uk(ctx),
        )]

    if item.item_type in ("model", "section"):
        if item.item_type == "section" and cfg.get("section_category") != "model_announcement":
            return [FindingDraft(
                category="content_update", title=f"{mfr}: new section '{item.title}' on {ctx.source.name}",
                item_key=item.key, new_value=item.data.get("text", "")[:1000], item_url=item.url,
                confidence="low", evidence=ev, uk_relevance=_uk(ctx),
            )]
        name = _name(item, None)
        existing = ctx.lookup(name)
        year_explicit = bool(item.model_year_evidence and EXPLICIT_YEAR_EVIDENCE.search(item.model_year_evidence))
        if item.model_year:
            ev.append(_ev("model_year", item.model_year_evidence or str(item.model_year)))
        if "New" in (item.data.get("tags") or []):
            ev.append(_ev("new_tag", "Listing carries the manufacturer's 'New' label"))
        if item.data.get("price_text"):
            ev.append(_ev("price_listed", f"UK price shown: {item.data['price_text']}"))
        if existing:
            ev.append(_ev("catalogue_match", f"Matches catalogue model '{existing.name}' "
                                             f"(latest known model year: {existing.latest_year or 'unknown'})"))
            if item.model_year and (existing.latest_year is None or item.model_year > existing.latest_year):
                return [FindingDraft(
                    category="new_model_year", title=f"{mfr} {name}: {item.model_year} model year listed",
                    item_key=item.key, model_name=existing.name, model_id=existing.model_id,
                    model_year=item.model_year, field="model_year", previous_value=_fmt(existing.latest_year),
                    new_value=str(item.model_year), item_url=item.url,
                    confidence=_confidence(ctx, explicit=year_explicit), evidence=ev, uk_relevance=_uk(ctx),
                )]
            return [FindingDraft(
                category="model_revision", title=f"{mfr} {name}: listing added for a known model",
                item_key=item.key, model_name=existing.name, model_id=existing.model_id, model_year=item.model_year,
                new_value=item.url or name, item_url=item.url, confidence="low", evidence=ev, uk_relevance=_uk(ctx),
            )]
        ev.append(_ev("not_in_catalogue", f"No model named '{name}' in the catalogue for {mfr}"))
        category = "special_edition" if EDITION_RX.search(name) else "new_model"
        if category == "special_edition":
            ev.append(_ev("edition_keyword", f"Name '{name}' contains an edition keyword"))
        structured_item = item.item_type == "model" and item.url is not None
        return [FindingDraft(
            category=category,
            title=f"{mfr}: {name} listed" + (f" ({item.model_year})" if item.model_year else ""),
            item_key=item.key, model_name=name, model_year=item.model_year, new_value=name, item_url=item.url,
            confidence=_confidence(ctx, explicit=structured_item), evidence=ev, uk_relevance=_uk(ctx),
        )]
    return []  # spec_set first appearance is a baseline, not a finding


# ---------------------------------------------------------------------------
# Removed / returned
# ---------------------------------------------------------------------------


def _classify_removed(change: ItemChange, ctx: ClassifyContext) -> list[FindingDraft]:
    old = change.old or {}
    if old.get("_item_type") not in ("model",):
        return []
    name = old.get("title") or change.key
    ev = _base_evidence(ctx)
    ev.append(_ev("absent", f"Not listed in {ctx.missing_scans} consecutive successful scans"))
    ev.append(_ev("caution", "Removal from a listing does not by itself confirm discontinuation "
                             "(stock, market availability or site edits can cause it)"))
    existing = ctx.lookup(name)
    return [FindingDraft(
        category="discontinued", title=f"{ctx.source.manufacturer_name} {name}: no longer listed on {ctx.source.name}",
        item_key=change.key, model_name=existing.name if existing else name,
        model_id=existing.model_id if existing else None, previous_value=name, new_value=None,
        item_url=old.get("_url"), confidence="medium" if ctx.structured and ctx.source.market == "GB" else "low",
        evidence=ev, uk_relevance=_uk(ctx),
    )]


def _classify_returned(change: ItemChange, ctx: ClassifyContext) -> list[FindingDraft]:
    item = change.new
    if item is None or item.item_type != "model":
        return []
    ev = _base_evidence(ctx)
    ev.append(_ev("returned", "Previously missing from this listing; now listed again"))
    drafts = [FindingDraft(
        category="model_revision", title=f"{ctx.source.manufacturer_name} {_name(item, None)}: listed again",
        item_key=item.key, model_name=_name(item, None), model_year=item.model_year, new_value=item.title,
        item_url=item.url, confidence="low", evidence=ev, uk_relevance=_uk(ctx),
    )]
    drafts.extend(_classify_modified(change, ctx))
    return drafts


# ---------------------------------------------------------------------------
# Modified
# ---------------------------------------------------------------------------


def _classify_modified(change: ItemChange, ctx: ClassifyContext) -> list[FindingDraft]:
    item = change.new
    assert item is not None
    old = change.old or {}
    mfr = ctx.source.manufacturer_name
    name = _name(item, old)
    entry = ctx.lookup(name)
    common = dict(item_key=item.key, model_name=entry.name if entry else name,
                  model_id=entry.model_id if entry else None, model_year=item.model_year,
                  item_url=item.url, uk_relevance=_uk(ctx))
    drafts: list[FindingDraft] = []
    fields = {fc.field: fc for fc in change.fields}

    # Pricing (price_text preferred for display; price_gbp confirms parsing).
    if "price_text" in fields or "price_gbp" in fields:
        old_p = old.get("price_text") or _fmt(old.get("price_gbp"))
        new_p = item.data.get("price_text") or _fmt(item.data.get("price_gbp"))
        if (old.get("price_gbp"), item.data.get("price_gbp")) != (None, None) or old_p != new_p:
            ev = _base_evidence(ctx) + [_ev("price_change", f"Price was '{old_p or 'not shown'}', now '{new_p or 'not shown'}'")]
            explicit = item.data.get("price_gbp") is not None and old.get("price_gbp") is not None
            verb = "price changed" if explicit else ("price published" if not old_p else "price removed")
            drafts.append(FindingDraft(category="pricing", title=f"{mfr} {name}: UK {verb}", field="price",
                                       previous_value=old_p, new_value=new_p,
                                       confidence=_confidence(ctx, explicit=explicit), evidence=ev, **common))

    if "model_year" in fields:
        fc = fields["model_year"]
        explicit = bool(item.model_year_evidence and EXPLICIT_YEAR_EVIDENCE.search(item.model_year_evidence))
        ev = _base_evidence(ctx) + [_ev("model_year", item.model_year_evidence or "model year changed")]
        if fc.new is not None:
            drafts.append(FindingDraft(category="new_model_year",
                                       title=f"{mfr} {name}: model year {_fmt(fc.old) or 'unknown'} → {fc.new}",
                                       field="model_year", previous_value=_fmt(fc.old), new_value=_fmt(fc.new),
                                       confidence=_confidence(ctx, explicit=explicit), evidence=ev, **common))

    if "colours" in fields:
        fc = fields["colours"]
        if fc.added:
            ev = _base_evidence(ctx) + [_ev("colour_added", f"Colour(s) now listed: {', '.join(fc.added)}")]
            drafts.append(FindingDraft(category="new_colour", title=f"{mfr} {name}: new colour — {', '.join(fc.added)}",
                                       field="colours", previous_value=_fmt(fc.old), new_value=_fmt(fc.new),
                                       confidence=_confidence(ctx), evidence=ev, **common))
        if fc.removed:
            ev = _base_evidence(ctx) + [_ev("colour_removed", f"Colour(s) no longer listed: {', '.join(fc.removed)}")]
            drafts.append(FindingDraft(category="colour_removed",
                                       title=f"{mfr} {name}: colour removed — {', '.join(fc.removed)}",
                                       field="colours", previous_value=_fmt(fc.old), new_value=_fmt(fc.new),
                                       confidence=_confidence(ctx), evidence=ev, **common))

    if "tags" in fields:
        fc = fields["tags"]
        if "New" in fc.added:
            ev = _base_evidence(ctx) + [_ev("new_tag", "Manufacturer added a 'New' label to this listing")]
            drafts.append(FindingDraft(category="model_revision", title=f"{mfr} {name}: now labelled 'New'",
                                       field="tags", previous_value=_fmt(fc.old), new_value=_fmt(fc.new),
                                       confidence="medium", evidence=ev, **common))
        other_added = [t for t in fc.added if t != "New"]
        if other_added or [t for t in fc.removed if t != "New"]:
            ev = _base_evidence(ctx) + [_ev("tags_changed", f"Labels changed: +{other_added} −{fc.removed}")]
            drafts.append(FindingDraft(category="spec_update", title=f"{mfr} {name}: listing labels changed",
                                       field="tags", previous_value=_fmt(fc.old), new_value=_fmt(fc.new),
                                       confidence="low", evidence=ev, **common))

    if "licence" in fields:
        fc = fields["licence"]
        drafts.append(FindingDraft(category="spec_update", title=f"{mfr} {name}: licence category changed",
                                   field="licence", previous_value=_fmt(fc.old), new_value=_fmt(fc.new),
                                   confidence=_confidence(ctx), evidence=_base_evidence(ctx), **common))

    if "specs" in fields:
        groups = item.data.get("_spec_groups") or {}
        by_cat: dict[str, list[tuple[str, Any, Any]]] = {}
        for spec_key, (ov, nv) in fields["specs"].changed.items():
            label = spec_key.split(" › ", 1)[-1]
            cat = categorise_spec_field(label, groups.get(spec_key) or spec_key.split(" › ", 1)[0])
            by_cat.setdefault(cat, []).append((spec_key, ov, nv))
        for cat, rows in sorted(by_cat.items()):
            prev = "\n".join(f"{k}: {ov if ov is not None else '(not listed)'}" for k, ov, _ in rows)
            new = "\n".join(f"{k}: {nv if nv is not None else '(removed)'}" for k, _, nv in rows)
            ev = _base_evidence(ctx) + [_ev("spec_field", f"{k}: '{ov}' → '{nv}'") for k, ov, nv in rows[:20]]
            label = CATEGORY_LABELS.get(cat, cat).lower()
            drafts.append(FindingDraft(
                category=cat, title=f"{mfr} {name}: {len(rows)} {label} specification change{'s' if len(rows) > 1 else ''}",
                field=", ".join(k.split(' › ', 1)[-1] for k, _, _ in rows)[:200],
                previous_value=prev, new_value=new, confidence=_confidence(ctx), evidence=ev, **common))

    if "text" in fields and item.item_type == "section":
        fc = fields["text"]
        ev = _base_evidence(ctx) + [_ev("section_text", f"Text under heading '{item.title}' changed")]
        drafts.append(FindingDraft(category="content_update", title=f"{mfr}: '{item.title}' section updated on {ctx.source.name}",
                                   field="text", previous_value=_fmt(fc.old), new_value=_fmt(fc.new),
                                   confidence="medium" if ctx.source.market == "GB" else "low", evidence=ev, **common))

    if "lastmod" in fields and (ctx.source.config or {}).get("report_updates"):
        fc = fields["lastmod"]
        ev = _base_evidence(ctx) + [_ev("lastmod", f"Sitemap lastmod {fc.old} → {fc.new}")]
        drafts.append(FindingDraft(category="page_updated", title=f"{mfr}: page updated — {item.title}",
                                   field="lastmod", previous_value=_fmt(fc.old), new_value=_fmt(fc.new),
                                   confidence="low", evidence=ev, **common))

    if "title" in fields and item.item_type in ("press_release", "article"):
        fc = fields["title"]
        drafts.append(FindingDraft(category="content_update", title=f"{mfr}: headline edited — {item.title}",
                                   field="title", previous_value=_fmt(fc.old), new_value=_fmt(fc.new),
                                   confidence="low", evidence=_base_evidence(ctx), **common))
    return drafts


def classify_text_change(diff_text: str, changed_chars: int, ctx: ClassifyContext, page_title: str | None) -> FindingDraft:
    ev = _base_evidence(ctx) + [_ev("text_diff", f"{changed_chars} characters of normalised page text changed")]
    return FindingDraft(
        category="content_update", title=f"{ctx.source.manufacturer_name}: content changed on {page_title or ctx.source.name}",
        item_key="page_text", field="text", new_value=diff_text[:8000], item_url=ctx.source.url,
        confidence="low", evidence=ev, uk_relevance=_uk(ctx),
    )


def token_mention_finder(entries: list[CatalogueEntry]) -> Callable[[str], CatalogueEntry | None]:
    """Return a function finding the longest catalogue model name mentioned in a headline."""
    indexed = []
    for e in entries:
        tokens = slugify(e.name).split("-")
        if tokens and (len(tokens) > 1 or len(tokens[0]) >= 3):
            indexed.append((tokens, e))
    indexed.sort(key=lambda t: -len("".join(t[0])))

    def find(text: str) -> CatalogueEntry | None:
        hay = slugify(text).split("-")
        for tokens, entry in indexed:
            n = len(tokens)
            for i in range(len(hay) - n + 1):
                if hay[i:i + n] == tokens:
                    return entry
        return None

    return find
