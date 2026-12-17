"""Change detection: diffing, classification, the scan pipeline, catalogue and duplicate suppression."""

from __future__ import annotations

import gzip

import pytest
from bs4 import BeautifulSoup
from sqlalchemy import func, select

from tests.conftest import FixtureFetcher, fixture_bytes
from wmi import db
from wmi.adapters.base import ExtractedItem, SourceInfo
from wmi.models import (
    Finding, HttpCacheEntry, Manufacturer, ModelYear, MotorcycleModel, Scan, Snapshot, SnapshotDocument, Source,
    SourceItem, SpecValue,
)
from wmi.monitor.classify import CatalogueEntry, ClassifyContext, classify
from wmi.monitor.diff import ItemChange, diff_fields, diff_items, text_diff
from wmi.monitor.scanner import mark_interrupted_scans, scan_source
from wmi.net.fetcher import FetchError

RANGE = "https://www.honda.co.uk/motorcycles/range.html"
SPEC = "https://www.honda.co.uk/motorcycles/range/super-sport/cbr650r/specifications-and-price.html"

# ---------------------------------------------------------------------------
# Pure diff / classification
# ---------------------------------------------------------------------------


def test_diff_fields_semantics():
    old = {"price_text": "£8,799", "tags": ["A2 Licence", "New"], "specs": {"Seat": "810mm", "Power": "70kW"}, "title": "X"}
    new = {"price_text": " £8,799 ", "tags": ["New", "A2 Licence"], "specs": {"Seat": "810 mm", "Power": "71kW", "Torque": "63Nm"}, "title": "X"}
    changes = {c.field: c for c in diff_fields(old, new)}
    assert set(changes) == {"specs"}  # whitespace and list order are not changes
    assert changes["specs"].changed == {"Power": ("70kW", "71kW"), "Torque": (None, "63Nm")}


def test_diff_items_added_modified_returned():
    prev = {"a": {"title": "A", "model_year": None, "price_text": "£1,000"}, "b": {"title": "B", "model_year": None}}
    status = {"a": "active", "b": "removed"}
    cur = [ExtractedItem("a", "model", "A", data={"price_text": "£1,100"}), ExtractedItem("b", "model", "B"),
           ExtractedItem("c", "model", "C")]
    kinds = {c.key: c.kind for c in diff_items(prev, status, cur)}
    assert kinds == {"a": "modified", "b": "returned", "c": "added"}


def test_text_diff_counts_characters():
    d, n = text_diff("line one\nline two", "line one\nline 2")
    assert "-line two" in d and "+line 2" in d and n > 0


def _ctx(market="GB", catalogue=None, adapter="honda_uk_range", config=None, structured=True):
    info = SourceInfo(1, "Honda UK — range", RANGE, market, "model_range", adapter, config or {}, "honda", "Honda", ["honda.co.uk"])
    cat = catalogue or {}
    return ClassifyContext(info, structured, lambda n: cat.get(n.lower()), lambda t: None)


def test_classify_new_model_high_confidence_uk():
    item = ExtractedItem("nx700|/x", "model", "NX700", url="https://www.honda.co.uk/x", model_name="NX700", model_year=2027,
                         model_year_evidence="year '2027' in asset path", data={"price_text": "£7,000", "tags": ["New"]})
    [d] = classify(ItemChange("added", item.key, None, item), _ctx())
    assert d.category == "new_model" and d.confidence == "high" and d.uk_relevance == "uk_official"
    rules = {e["rule"] for e in d.evidence}
    assert {"official_source", "structured_extraction", "not_in_catalogue", "new_tag", "price_listed"} <= rules


def test_classify_known_model_newer_year_is_new_model_year():
    item = ExtractedItem("k", "model", "CBR650R", url="u", model_name="CBR650R", model_year=2027,
                         model_year_evidence="year '2027' in asset path")
    cat = {"cbr650r": CatalogueEntry(1, "CBR650R", 2026, {2026})}
    [d] = classify(ItemChange("added", "k", None, item), _ctx(catalogue=cat))
    assert d.category == "new_model_year" and d.previous_value == "2026" and d.new_value == "2027"
    assert d.confidence == "medium"  # year inferred from an asset path, not explicit


def test_classify_special_edition_and_international():
    item = ExtractedItem("k", "model", "Fireblade 30th Anniversary Edition", url="u")
    [d] = classify(ItemChange("added", "k", None, item), _ctx(market="INTL"))
    assert d.category == "special_edition" and d.uk_relevance == "international_unconfirmed" and d.confidence == "medium"


def test_classify_price_colour_and_spec_changes():
    old = {"title": "CBR650R", "model_year": 2026, "price_text": "£8,799", "price_gbp": 8799.0,
           "colours": ["Grand Prix Red"], "specs": {"Engine › Max. Power Output (kW @ rpm)": "70kW / 12,000rpm",
                                                    "Chassis › Seat Height (mm)": "810mm", "Brakes › ABS Type": "2 channel"}}
    item = ExtractedItem("spec_set", "spec_set", "CBR650R", model_name="CBR650R", model_year=2026, data={
        "price_text": "£8,999", "price_gbp": 8999.0, "colours": ["Grand Prix Red", "Pearl Glare White"],
        "specs": {"Engine › Max. Power Output (kW @ rpm)": "70kW / 12,500rpm", "Chassis › Seat Height (mm)": "805mm",
                  "Brakes › ABS Type": "Cornering ABS"},
        "_spec_groups": {"Engine › Max. Power Output (kW @ rpm)": "Engine", "Chassis › Seat Height (mm)": "Chassis",
                         "Brakes › ABS Type": "Brakes"}})
    fields = diff_fields({k: v for k, v in old.items()}, item.comparable())
    drafts = classify(ItemChange("modified", "spec_set", old, item, fields), _ctx(adapter="honda_uk_spec_page"))
    cats = sorted(d.category for d in drafts)
    assert cats == ["chassis_suspension", "electronics_technology", "engine_performance", "new_colour", "pricing"]
    pricing = [d for d in drafts if d.category == "pricing"][0]
    assert (pricing.previous_value, pricing.new_value, pricing.confidence) == ("£8,799", "£8,999", "high")


def test_classify_removed_only_for_models_with_caution():
    ch = ItemChange("removed", "k", {"title": "NX500", "_item_type": "model", "_url": "u"}, None)
    [d] = classify(ch, _ctx())
    assert d.category == "discontinued" and d.confidence == "medium"
    assert any(e["rule"] == "caution" for e in d.evidence)
    article = ItemChange("removed", "k", {"title": "Old news", "_item_type": "article"}, None)
    assert classify(article, _ctx()) == []


def test_classify_press_release_from_feed():
    item = ExtractedItem("u", "press_release", "27YM Honda RN0", url="u", model_year=2027,
                         model_year_evidence="model-year code '27YM' in title")
    ctx = _ctx(adapter="generic_rss")
    [d] = classify(ItemChange("added", "u", None, item), ctx)
    assert d.category == "press_release" and d.confidence == "high" and d.model_year == 2027


def test_dedupe_key_stable_and_value_sensitive():
    item = ExtractedItem("k", "model", "NX700", url="u")
    [a] = classify(ItemChange("added", "k", None, item), _ctx())
    [b] = classify(ItemChange("added", "k", None, item), _ctx())
    assert a.dedupe_key(1) == b.dedupe_key(1) and a.dedupe_key(1) != a.dedupe_key(2)


# ---------------------------------------------------------------------------
# Scan pipeline (temp database, fixture-backed fetcher)
# ---------------------------------------------------------------------------


def _source_id(url, name=None):
    with db.session_scope() as s:
        q = select(Source.id).where(Source.url == url)
        if name:
            q = q.where(Source.name == name)
        return s.scalar(q)


def _modified_range(price_from="£8,799", price_to="£8,999", drop="NX500", add="NX700 Test Edition"):
    soup = BeautifulSoup(fixture_bytes("honda_range.html").decode().replace(price_from, price_to, 1), "lxml")
    cards = soup.select(".hme-range__item")
    victim = [c for c in cards if c.select_one(".hme-range__item-details-name").get_text(strip=True) == drop][0]
    clone = BeautifulSoup(str(victim), "lxml").select_one(".hme-range__item")
    victim.decompose()
    clone.select_one(".hme-range__item-details-name").string = add
    clone.select_one("a.hme-range__item-details-cta--link")["href"] = "/motorcycles/range/adventure/nx700/overview.html"
    cards[0].insert_after(clone)
    return str(soup)


def test_scan_baseline_unchanged_changed_dedupe_and_discontinued(temp_db):
    routes = {RANGE: fixture_bytes("honda_range.html")}
    f = FixtureFetcher(routes)
    sid = _source_id(RANGE)

    o1 = scan_source(sid, fetcher=f)
    assert (o1.status, o1.items_found, o1.findings_created) == ("baseline", 60, 0)
    o2 = scan_source(sid, fetcher=f)
    assert (o2.status, o2.findings_created) == ("unchanged", 0)

    routes[RANGE] = _modified_range()
    o3 = scan_source(sid, fetcher=f)
    assert o3.status == "changed" and o3.findings_created == 2  # price change + new edition (NX500 only missing once)
    o4 = scan_source(sid, fetcher=f)
    assert o4.findings_created == 1  # NX500 now absent twice → possibly discontinued
    o5 = scan_source(sid, fetcher=f)
    assert (o5.status, o5.findings_created) == ("unchanged", 0)  # no duplicates on re-scan

    with db.session_scope() as s:
        cats = sorted(s.scalars(select(Finding.category)).all())
        assert cats == ["discontinued", "pricing", "special_edition"]
        nx = s.scalar(select(SourceItem).where(SourceItem.source_id == sid, SourceItem.title == "NX500"))
        assert nx.status == "removed"
        model = s.scalar(select(MotorcycleModel).where(MotorcycleModel.name == "NX500"))
        assert model.status == "possibly_discontinued"
        assert s.scalar(select(func.count()).select_from(Snapshot).where(Snapshot.source_id == sid)) == 2
        pricing = s.scalar(select(Finding).where(Finding.category == "pricing"))
        assert pricing.previous_snapshot_id and pricing.snapshot_id and pricing.previous_snapshot_id != pricing.snapshot_id


def test_scan_model_returning_and_price_reverting_raise_new_findings(temp_db):
    routes = {RANGE: fixture_bytes("honda_range.html")}
    f = FixtureFetcher(routes)
    sid = _source_id(RANGE)
    scan_source(sid, fetcher=f)
    routes[RANGE] = _modified_range()
    scan_source(sid, fetcher=f)
    scan_source(sid, fetcher=f)
    routes[RANGE] = fixture_bytes("honda_range.html")
    out = scan_source(sid, fetcher=f)
    with db.session_scope() as s:
        titles = [t for t in s.scalars(select(Finding.title).where(Finding.scan_id == out.scan_id)).all()]
    assert any("listed again" in t for t in titles)
    assert any("price changed" in t for t in titles)


def test_scan_layout_break_keeps_previous_data(temp_db):
    routes = {RANGE: fixture_bytes("honda_range.html")}
    f = FixtureFetcher(routes)
    sid = _source_id(RANGE)
    scan_source(sid, fetcher=f)
    routes[RANGE] = "<html><body><h1>We'll be back soon</h1></body></html>"
    out = scan_source(sid, fetcher=f)
    assert out.status == "error" and "layout" in out.error
    with db.session_scope() as s:
        assert s.scalar(select(func.count()).select_from(SourceItem).where(SourceItem.source_id == sid,
                                                                          SourceItem.status == "active")) == 60
        src = s.get(Source, sid)
        # First failure shows a warning; a second consecutive one would show an error.
        assert src.health == "warning" and src.consecutive_failures == 1 and src.next_scan_at is not None
        assert s.scalar(select(func.count()).select_from(Finding)) == 0


def test_scan_suspicious_partial_page_skips_removals(temp_db):
    routes = {RANGE: fixture_bytes("honda_range.html")}
    f = FixtureFetcher(routes)
    sid = _source_id(RANGE)
    scan_source(sid, fetcher=f)
    soup = BeautifulSoup(fixture_bytes("honda_range.html"), "lxml")
    for card in soup.select(".hme-range__item")[10:]:
        card.decompose()
    routes[RANGE] = str(soup)
    out = scan_source(sid, fetcher=f)
    with db.session_scope() as s:
        src = s.get(Source, sid)
        missing = s.scalar(select(func.count()).select_from(SourceItem).where(SourceItem.status != "active"))
    assert src.health == "warning" and missing == 0 and out.findings_created == 0


@pytest.mark.parametrize("error,status,health", [
    (FetchError("robots", "Blocked: disallowed by robots.txt", url=RANGE), "blocked", "blocked"),
    (FetchError("network", "Network error: ConnectError", url=RANGE), "error", "error"),
    (503, "error", "error"),
])
def test_scan_failures_recorded_with_backoff(temp_db, error, status, health):
    f = FixtureFetcher({RANGE: error})
    sid = _source_id(RANGE)
    out1 = scan_source(sid, fetcher=f)
    with db.session_scope() as s:
        # A single failure is a warning (likely transient); robots blocks are immediate.
        assert s.get(Source, sid).health == ("blocked" if status == "blocked" else "warning")
    scan_source(sid, fetcher=f)
    assert out1.status == status
    with db.session_scope() as s:
        src = s.get(Source, sid)
        scans = s.scalars(select(Scan).where(Scan.source_id == sid)).all()
        assert src.health == health and src.consecutive_failures == 2
        assert all(sc.error_message for sc in scans) and all(sc.log for sc in scans)
        delta = (src.next_scan_at - src.last_scan_at).total_seconds() / 3600
        assert 1.9 < delta < 2.1  # second failure → 2 h backoff


def test_source_recovers_to_healthy_after_transient_failure(temp_db):
    routes = {RANGE: 503}
    f = FixtureFetcher(routes)
    sid = _source_id(RANGE)
    scan_source(sid, fetcher=f)
    with db.session_scope() as s:
        assert s.get(Source, sid).health == "warning"
    routes[RANGE] = fixture_bytes("honda_range.html")
    scan_source(sid, fetcher=f)
    with db.session_scope() as s:
        src = s.get(Source, sid)
        assert (src.health, src.consecutive_failures, src.last_error) == ("healthy", 0, None)


def test_scan_stores_raw_evidence_and_validators(temp_db):
    class EtagFetcher(FixtureFetcher):
        def get(self, url, **kw):
            res = super().get(url, **kw)
            res.headers["etag"] = '"v1"'
            return res

    f = EtagFetcher({SPEC: fixture_bytes("honda_cbr650r_specs.html")})
    sid = _source_id(SPEC)
    scan_source(sid, fetcher=f)
    with db.session_scope() as s:
        doc = s.scalar(select(SnapshotDocument))
        assert gzip.decompress(doc.raw_gz) == fixture_bytes("honda_cbr650r_specs.html")
        assert s.scalar(select(HttpCacheEntry.etag).where(HttpCacheEntry.source_id == sid)) == '"v1"'
    scan_source(sid, fetcher=f)
    assert f.calls[-1][1].get("etag") == '"v1"'  # second scan sends If-None-Match


def test_catalogue_specs_versioned_and_conflicts_flagged(temp_db):
    f = FixtureFetcher({SPEC: fixture_bytes("honda_cbr650r_specs.html")})
    sid = _source_id(SPEC)
    scan_source(sid, fetcher=f)
    # A second official source reporting a different seat height for the same model/year.
    with db.session_scope() as s:
        honda = s.scalar(select(Manufacturer).where(Manufacturer.slug == "honda"))
        s.add(Source(manufacturer_id=honda.id, name="Honda press kit (test)", url="https://hondanews.eu/kit",
                     market="GB", source_type="spec_page", adapter="honda_uk_spec_page", config={"model_name": "CBR650R"}))
    sid2 = _source_id("https://hondanews.eu/kit")
    altered = fixture_bytes("honda_cbr650r_specs.html").decode().replace("810mm", "805mm")
    scan_source(sid2, fetcher=FixtureFetcher({"https://hondanews.eu/kit": altered}))
    with db.session_scope() as s:
        conflicts = s.scalars(select(Finding).where(Finding.category == "spec_conflict")).all()
        assert len(conflicts) == 1 and conflicts[0].field == "Seat Height (mm)"
        values = s.scalars(select(SpecValue.value_raw).where(SpecValue.field == "Seat Height (mm)", SpecValue.current.is_(True))).all()
        assert sorted(values) == ["805mm", "810mm"]  # neither overwritten

    # A later change on the first source supersedes (not overwrites) its own value.
    scan_source(sid, fetcher=FixtureFetcher({SPEC: altered}))
    with db.session_scope() as s:
        rows = s.scalars(select(SpecValue).where(SpecValue.source_id == sid, SpecValue.field == "Seat Height (mm)")).all()
        assert sorted((r.value_raw, r.current) for r in rows) == [("805mm", True), ("810mm", False)]
        f_ = s.scalar(select(Finding).where(Finding.category == "chassis_suspension"))
        assert f_ is not None and "810mm" in f_.previous_value and "805mm" in f_.new_value


def test_catalogue_model_years_and_aliases(temp_db):
    f = FixtureFetcher({RANGE: fixture_bytes("honda_range.html")})
    scan_source(_source_id(RANGE), fetcher=f)
    with db.session_scope() as s:
        m = s.scalar(select(MotorcycleModel).where(MotorcycleModel.name == "CBR500R FOUR"))
        assert m.latest_model_year == 2027 and m.uk_price_text == "£6,999"
        assert s.scalar(select(ModelYear.evidence).where(ModelYear.model_id == m.id)).startswith("year '2027'")


def test_mark_interrupted_scans(temp_db):
    sid = _source_id(RANGE)
    with db.session_scope() as s:
        s.add(Scan(source_id=sid, status="running"))
    assert mark_interrupted_scans() == 1
    with db.session_scope() as s:
        assert s.scalar(select(Scan.status)) == "interrupted"


def test_concurrent_scan_of_same_source_refused(temp_db):
    from wmi.monitor import scanner

    sid = _source_id(RANGE)
    lock = scanner._lock_for(sid)
    lock.acquire()
    try:
        assert scan_source(sid, fetcher=FixtureFetcher({})).status == "already_running"
    finally:
        lock.release()
