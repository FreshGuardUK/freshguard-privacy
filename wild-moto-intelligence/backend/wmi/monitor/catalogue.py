"""Central model catalogue maintenance.

Builds and updates manufacturers' model records from structured items:

* ``model`` items (range listings) and ``spec_set`` items (spec/product pages)
  create or update :class:`MotorcycleModel` rows, aliases and model years;
* ``spec_set`` items record colours and specification values with provenance.
  Values are never overwritten: a changed value supersedes the old row
  (``current=False``), and a value that disagrees with another source's current
  value for the same model/year/field is reported as a conflict.
* ``section`` items only link to existing models (headings like "2027 CBR
  Range" must not become catalogue models).
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from wmi.adapters.base import ExtractedItem
from wmi.db import utcnow
from wmi.extract.normalise import normalise_name, slugify
from wmi.extract.parsers import normalise_spec_text, parse_spec_value, spec_field_key
from wmi.models import ColourOption, ModelAlias, ModelYear, MotorcycleModel, SpecValue
from wmi.monitor.classify import CatalogueEntry, token_mention_finder


@dataclass
class SpecConflict:
    model_id: int
    model_name: str
    model_year: int | None
    field: str
    this_value: str
    other_value: str
    other_source_id: int


class CatalogueIndex:
    """In-memory lookup of a manufacturer's models by normalised name/alias."""

    def __init__(self, session: Session, manufacturer_id: int) -> None:
        self.session = session
        self.manufacturer_id = manufacturer_id
        self._by_name: dict[str, CatalogueEntry] = {}
        models = session.scalars(select(MotorcycleModel).where(MotorcycleModel.manufacturer_id == manufacturer_id)).all()
        for m in models:
            years = {y.year for y in m.years}
            entry = CatalogueEntry(m.id, m.name, max(years) if years else m.latest_model_year, years)
            self._by_name[normalise_name(m.name)] = entry
            for a in m.aliases:
                self._by_name.setdefault(a.normalised, entry)
        self._mentions = token_mention_finder(list({e.model_id: e for e in self._by_name.values()}.values()))

    def lookup(self, name: str) -> CatalogueEntry | None:
        return self._by_name.get(normalise_name(name)) if name else None

    def mentions(self, text: str) -> CatalogueEntry | None:
        return self._mentions(text) if text else None


def _get_or_create_model(session: Session, manufacturer_id: int, name: str) -> MotorcycleModel:
    norm = normalise_name(name)
    alias = session.scalar(
        select(ModelAlias).join(MotorcycleModel).where(
            MotorcycleModel.manufacturer_id == manufacturer_id, ModelAlias.normalised == norm
        )
    )
    if alias is not None:
        return session.get(MotorcycleModel, alias.model_id)  # type: ignore[return-value]
    slug = slugify(name)
    model = session.scalar(
        select(MotorcycleModel).where(MotorcycleModel.manufacturer_id == manufacturer_id, MotorcycleModel.slug == slug)
    )
    if model is None:
        model = MotorcycleModel(manufacturer_id=manufacturer_id, name=name, slug=slug)
        session.add(model)
        session.flush()
    _add_alias(session, model, name)
    return model


def _add_alias(session: Session, model: MotorcycleModel, name: str | None) -> None:
    if not name:
        return
    norm = normalise_name(name)
    if not norm:
        return
    exists = session.scalar(select(ModelAlias).where(ModelAlias.model_id == model.id, ModelAlias.normalised == norm))
    if exists is None:
        session.add(ModelAlias(model_id=model.id, alias=name, normalised=norm))
        session.flush()


def _add_year(session: Session, model: MotorcycleModel, year: int | None, evidence: str | None, source_id: int) -> None:
    if not year:
        return
    exists = session.scalar(select(ModelYear).where(ModelYear.model_id == model.id, ModelYear.year == year))
    if exists is None:
        session.add(ModelYear(model_id=model.id, year=year, evidence=evidence, source_id=source_id))
    if model.latest_model_year is None or year > model.latest_model_year:
        model.latest_model_year = year


def update_catalogue(
    session: Session,
    *,
    manufacturer_id: int,
    source_id: int,
    market: str,
    items: list[ExtractedItem],
    snapshot_id: int | None,
    index: CatalogueIndex,
) -> tuple[dict[str, int], list[SpecConflict]]:
    """Apply items to the catalogue. Returns (item_key → model_id, conflicts)."""
    now = utcnow()
    links: dict[str, int] = {}
    conflicts: list[SpecConflict] = []
    for item in items:
        name = item.model_name or item.title
        if not name:
            continue
        if item.item_type == "section":
            entry = index.lookup(name)
            if entry:
                links[item.key] = entry.model_id
                model = session.get(MotorcycleModel, entry.model_id)
                if model:
                    _add_year(session, model, item.model_year, item.model_year_evidence, source_id)
            continue
        if item.item_type not in ("model", "spec_set"):
            continue
        model = _get_or_create_model(session, manufacturer_id, name)
        links[item.key] = model.id
        model.last_seen_at = now
        model.status = "active"
        for alt in (item.title, item.data.get("_page_name")):
            _add_alias(session, model, alt)
        _add_year(session, model, item.model_year, item.model_year_evidence, source_id)
        if item.url and (item.item_type == "model" or not model.official_url):
            model.official_url = item.url
        cats = item.data.get("categories") or []
        if cats and not model.category:
            model.category = cats[0]
        if market == "GB" and item.data.get("price_text"):
            model.uk_price_text = item.data["price_text"]

        if item.item_type == "spec_set":
            _apply_colours(session, model, item, source_id, now)
            conflicts.extend(_apply_specs(session, model, item, source_id, snapshot_id, now))
    session.flush()
    return links, conflicts


def _apply_colours(session: Session, model: MotorcycleModel, item: ExtractedItem, source_id: int, now) -> None:
    current = set(item.data.get("colours") or [])
    rows = session.scalars(select(ColourOption).where(
        ColourOption.model_id == model.id, ColourOption.source_id == source_id,
        ColourOption.model_year.is_(item.model_year) if item.model_year is None else ColourOption.model_year == item.model_year,
    )).all()
    by_name = {r.name: r for r in rows}
    for name in current:
        row = by_name.get(name)
        if row is None:
            session.add(ColourOption(model_id=model.id, model_year=item.model_year, name=name, source_id=source_id,
                                     first_seen_at=now, last_seen_at=now))
        else:
            row.active = True
            row.last_seen_at = now
    for name, row in by_name.items():
        if name not in current:
            row.active = False


def _apply_specs(session: Session, model: MotorcycleModel, item: ExtractedItem, source_id: int,
                 snapshot_id: int | None, now) -> list[SpecConflict]:
    conflicts: list[SpecConflict] = []
    groups = item.data.get("_spec_groups") or {}
    year_filter = SpecValue.model_year.is_(None) if item.model_year is None else SpecValue.model_year == item.model_year
    existing = session.scalars(select(SpecValue).where(
        SpecValue.model_id == model.id, SpecValue.current.is_(True), year_filter)).all()
    mine = {(r.field_key, r.group): r for r in existing if r.source_id == source_id}
    others: dict[str, list[SpecValue]] = {}
    for r in existing:
        if r.source_id != source_id:
            others.setdefault(r.field_key, []).append(r)
    seen: set[tuple[str, str | None]] = set()
    for spec_key, value in (item.data.get("specs") or {}).items():
        group, _, field = spec_key.rpartition(" › ")
        group = groups.get(spec_key) or group or None
        fkey = spec_field_key(field or spec_key)
        seen.add((fkey, group))
        row = mine.get((fkey, group))
        if row is not None and normalise_spec_text(row.value_raw) == normalise_spec_text(value):
            continue
        if row is not None:
            row.current = False
        num, unit = parse_spec_value(value)
        session.add(SpecValue(model_id=model.id, model_year=item.model_year, group=group, field=field or spec_key,
                              field_key=fkey, value_raw=value, value_num=num, unit=unit, source_id=source_id,
                              snapshot_id=snapshot_id, observed_at=now, current=True))
        for other in others.get(fkey, []):
            if normalise_spec_text(other.value_raw) != normalise_spec_text(value):
                conflicts.append(SpecConflict(model.id, model.name, item.model_year, field or spec_key, value,
                                              other.value_raw, other.source_id))
    for key, row in mine.items():
        if key not in seen:
            row.current = False
    return conflicts
