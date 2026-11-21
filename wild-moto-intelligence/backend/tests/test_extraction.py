"""Normalisation, model-year identification, parsers and every adapter against saved real pages."""

from __future__ import annotations

import pytest

from tests.conftest import fixture_bytes, make_ctx
from wmi.adapters import get_adapter
from wmi.adapters.base import AdapterError, NotModified
from wmi.extract.modelyear import detect_model_year
from wmi.extract.normalise import canonical_url, html_to_text, normalise_name, slugify
from wmi.extract.parsers import (
    ParseError, categorise_spec_field, normalise_spec_text, parse_feed, parse_gbp, parse_sitemap, parse_spec_value,
    spec_field_key,
)

# ---------------------------------------------------------------------------
# Normalisation
# ---------------------------------------------------------------------------

NOISY = """<html><head><title>T</title><script>var t = Date.now()</script><style>.x{}</style></head><body>
<header><nav>Menu Home Bikes</nav></header>
<div id="onetrust-banner-sdk">We use cookies. Accept all</div>
<div class="cookie-consent">Cookie settings</div>
<main><h1>CBR650R</h1><p>Price   £8,799</p><p>Updated 2026-11-21T22:35:00Z</p></main>
<footer>© 2026 Honda</footer><iframe src="https://ads.example"></iframe>
</body></html>"""


def test_normalisation_strips_noise_and_volatile_tokens():
    text = html_to_text(NOISY)
    assert "CBR650R" in text and "Price £8,799" in text
    for noise in ("cookies", "Cookie settings", "Menu", "Date.now", "2026-11-21T22:35", "© 2026"):
        assert noise not in text


def test_normalisation_ignores_cosmetic_changes():
    a = html_to_text("<main><p>Price <b>£8,799</b></p><script>x=1</script></main>")
    b = html_to_text("<main>\n  <p class='new'>Price   <strong>£8,799</strong></p><script>x=2</script></main>")
    assert a.split() == b.split()


def test_canonical_url_strips_tracking():
    u = "https://hondanews.eu/gb/en/cars/media/pressreleases/592907/27ym?utm_campaign=Syndicated&utm_medium=RSS&utm_source=hondanews.eu#x"
    assert canonical_url(u) == "https://hondanews.eu/gb/en/cars/media/pressreleases/592907/27ym"
    assert canonical_url("https://a.co.uk/p?id=3&utm_source=x") == "https://a.co.uk/p?id=3"
    assert canonical_url("https://a.co.uk/p?id=3", strip_query=True) == "https://a.co.uk/p"


def test_name_normalisation_for_aliases():
    assert normalise_name("Ténéré 700 (Low)") == normalise_name("TENERE 700 LOW")
    assert slugify("CUV e:") == "cuv-e"


# ---------------------------------------------------------------------------
# Model years
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("text,kind,year", [
    ("27YM Honda SH350i", "title", 2027),
    ("MY26 Tiger 900", "title", 2026),
    ("Iconic by design the 2027 xsr900", "title", 2027),
    ("2027 Honda Motorcycles", "page heading", 2027),
    ("Yamaha 2027 motorcycles and scooters a bold new era", "title", 2027),
    ("2027 SH Scooter Range", "heading", 2027),
    ("Honda x IXON collection makes public debut at EICMA 2026", "title", None),
    ("Podium for Yamaha at BSB 2026", "title", None),
    ("2024 nora mx", "title", None),
    ("Celebrating 60 years of bond", "title", None),
    ("/content/dam/central/cbr1000rr-r_sp_2027/27YM_CBR.png", "asset", 2027),
    ("/content/dam/central/cb650r_2026/red.png", "asset", 2026),
    ("t-n-r-700-lowered-version-2026", "url", 2026),
    ("2027-XTZ700LOW-DPBMC", "sku", 2027),
    ("2099 Future", "title", None),  # implausible
])
def test_model_year_detection(text, kind, year):
    got, evidence = detect_model_year(text, kind=kind)
    assert got == year
    if year:
        assert evidence


# ---------------------------------------------------------------------------
# Parsers
# ---------------------------------------------------------------------------


def test_sitemap_urlset_and_index():
    is_index, entries = parse_sitemap(fixture_bytes("triumph_sitemap.xml"))
    assert not is_index and len(entries) == 120 and entries[0].lastmod
    idx = b'<?xml version="1.0"?><sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><sitemap><loc>https://a.co.uk/s1.xml</loc></sitemap></sitemapindex>'
    is_index, entries = parse_sitemap(idx)
    assert is_index and entries[0].loc == "https://a.co.uk/s1.xml"


def test_sitemap_rejects_non_sitemap_and_entities():
    with pytest.raises(ParseError):
        parse_sitemap(b"<html><body>not xml</body></html>")
    xxe = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]><urlset><url><loc>&e;</loc></url></urlset>'
    _, entries = parse_sitemap(xxe) if True else (None, [])
    assert all("root:" not in e.loc for e in entries)


def test_feed_parsing_real_honda_feed():
    title, entries = parse_feed(fixture_bytes("hondanews_rss.xml"))
    assert title == "All Press Releases" and len(entries) == 10
    assert entries[0].published and entries[0].published.year == 2026


def test_empty_feed_is_valid():
    title, entries = parse_feed(fixture_bytes("triumph_rss.xml"))
    assert title and entries == []


@pytest.mark.parametrize("text,value", [("£8,799", 8799.0), ("From £7,825.00", 7825.0), ("£32,999", 32999.0),
                                         ("No price", None), ("£5", None), ("£12", None)])
def test_gbp_parsing(text, value):
    assert parse_gbp(text) == value


def test_spec_value_and_keys():
    assert parse_spec_value("70kW / 12,000rpm") == (70.0, "kW")
    assert parse_spec_value("649cc") == (649.0, "cc")
    assert parse_spec_value("15.4L") == (15.4, "L")
    assert parse_spec_value("Chain") == (None, None)
    assert spec_field_key("Max. Power Output (kW @ rpm)") == "max_power_output"
    assert normalise_spec_text("2,120mm X 750mm") == normalise_spec_text("2120mm x 750mm")


@pytest.mark.parametrize("field,group,cat", [
    ("Max. Power Output (kW @ rpm)", "Engine", "engine_performance"),
    ("Seat Height (mm)", "Chassis", "chassis_suspension"),
    ("Suspension Front: Type", "Suspension", "chassis_suspension"),
    ("ABS Type", "Brakes", "electronics_technology"),
    ("Instruments", "Instruments and Electrics", "electronics_technology"),
    ("Warranty Period", "Warranty and Service", "spec_update"),
])
def test_spec_categories(field, group, cat):
    assert categorise_spec_field(field, group) == cat


# ---------------------------------------------------------------------------
# Adapters on real fixtures
# ---------------------------------------------------------------------------

RANGE = "https://www.honda.co.uk/motorcycles/range.html"


def collect(adapter, url, routes, **kw):
    return get_adapter(adapter).collect(make_ctx(url, routes, adapter=adapter, **kw))


def test_honda_range_adapter():
    r = collect("honda_uk_range", RANGE, {RANGE: fixture_bytes("honda_range.html")})
    assert len(r.items) == 60  # 62 cards, two models listed in two categories (merged)
    by = {i.title: i for i in r.items}
    assert by["CBR650R"].data["price_gbp"] == 8799.0
    assert by["CBR500R FOUR"].model_year == 2027 and "New" in by["CBR500R FOUR"].data["tags"]
    assert by["Fireblade"].data["price_gbp"] is None  # price not shown on the card
    # CB125R is shown under both "Street" and "125cc" but both cards link to the same /street/ URL:
    # it is merged into one item; its category comes from the official URL path.
    cb125r = [i for i in r.items if i.title == "CB125R"]
    assert len(cb125r) == 1 and cb125r[0].data["categories"] == ["street"]
    # Same overview URL, different models: distinct items.
    assert {"CRF450R", "CRF450RX", "CRF450 HRC Works Edition"} <= set(by)


def test_honda_range_adapter_empty_layout_raises_or_returns_nothing():
    r = collect("honda_uk_range", RANGE, {RANGE: "<html><body><p>maintenance</p></body></html>"})
    assert r.items == []  # the scanner treats this as an extraction failure (expects_items)


def test_honda_spec_adapter():
    url = "https://www.honda.co.uk/x/specifications-and-price.html"
    r = collect("honda_uk_spec_page", url, {url: fixture_bytes("honda_cbr650r_specs.html")}, config={"model_name": "CBR650R"})
    item = r.items[0]
    assert item.title == "CBR650R" and item.model_year == 2026
    assert item.data["price_text"] == "£8,799"
    assert item.data["colours"] == ["Grand Prix Red", "Matte Gunpowder Black Metallic"]
    assert item.data["specs"]["Engine › Engine Displacement (cc)"] == "649cc"
    assert len(item.data["specs"]) == 36


def test_honda_spec_adapter_rejects_non_spec_page():
    url = "https://www.honda.co.uk/x/specifications-and-price.html"
    with pytest.raises(AdapterError):
        collect("honda_uk_spec_page", url, {url: "<html><body>nope</body></html>"})


def test_html_sections_adapter_coming_soon():
    url = "https://www.honda.co.uk/motorcycles/range/coming-soon.html"
    cfg = {"start_after": "h1", "heading_tags": ["h3"], "stop_regex": "^(More From Honda|Useful Links|Find Us On)$",
           "exclude_within": [".hme-range__item", "nav", "header", "footer"], "inherit_page_year": True}
    r = collect("html_sections", url, {url: fixture_bytes("honda_coming_soon.html")}, config=cfg)
    titles = [i.title for i in r.items]
    assert titles[:4] == ["CRF1150L Africa Twin", "CBR1000RR-R Fireblade", "V3R900 E-Compressor Prototype", "RN0"]
    assert "Servicing & Warranties" not in titles and "More From Honda" not in titles
    assert all(i.model_year == 2027 for i in r.items)
    assert "1,131cc" in r.items[0].data["text"]


def test_generic_rss_adapter():
    url = "https://hondanews.eu/feed.rss"
    r = collect("generic_rss", url, {url: fixture_bytes("hondanews_rss.xml")}, source_type="press_releases",
                config={"strip_query_params": True})
    assert len(r.items) == 10 and all(i.item_type == "press_release" for i in r.items)
    assert all("utm_" not in (i.url or "") for i in r.items)
    fireblade = [i for i in r.items if i.title == "27YM Honda CBR1000RR-R Fireblade"][0]
    assert fireblade.model_year == 2027 and fireblade.published_at.year == 2026
    eicma = [i for i in r.items if "IXON" in i.title][0]
    assert eicma.model_year is None


def test_sitemap_adapter_filters_and_dates():
    url = "https://www.triumphmotorcycles.co.uk/sitemap.xml"
    r = collect("generic_sitemap", url, {url: fixture_bytes("triumph_sitemap.xml")}, config={
        "include_regex": r"^https://www\.triumphmotorcycles\.co\.uk/for-the-ride/news/.+-\d{4}-\d{2}-\d{2}$",
        "item_type": "article", "date_from_url_regex": r"(\d{4}-\d{2}-\d{2})$"})
    assert r.items and all("/for-the-ride/news/" in i.key for i in r.items)
    assert all(i.published_at is not None for i in r.items)
    assert all(not i.title[-4:].isdigit() for i in r.items)  # date suffix removed from titles


def test_sitemap_adapter_enriches_only_new_items_after_baseline():
    url = "https://www.yamaha-motor.eu/gb/en.sitemap.xml"
    article = "https://www.yamaha-motor.eu/gb/en/news/2026/iconic-by-design-the-2027-xsr900/"
    xml = f'<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>{article}</loc><lastmod>2026-10-14T09:02:12Z</lastmod></url></urlset>'
    routes = {url: xml, article.rstrip("/") + ".model.json": fixture_bytes("yamaha_article.model.json")}
    cfg = {"include_regex": r"/gb/en/news/\d{4}/", "item_type": "article", "enrich": "aem_model_json"}
    r = collect("generic_sitemap", url, routes, config=cfg, known={"https://example/other"})
    item = r.items[0]
    assert item.data["_page_title"] == "Iconic by design: The 2027 XSR900"
    assert item.model_year == 2027 and item.published_at is not None
    # Baseline (no known keys): no enrichment requests at all.
    ctx = make_ctx(url, routes, adapter="generic_sitemap", config=cfg)
    get_adapter("generic_sitemap").collect(ctx)
    assert ctx.fetch.requests == 1


def test_yamaha_product_adapter_follows_advertised_endpoint_only():
    page = "https://www.yamaha-motor.eu/gb/en/motorcycles/adventure/pdp/t-n-r-700-low/"
    endpoint = "https://hyperdrive.yamaha-motor.eu/products/yme-prod-uk/slug=t-n-r-700-low?locale=en-GB"
    routes = {page.rstrip("/") + ".model.json": fixture_bytes("yamaha_pdp.model.json"), endpoint: fixture_bytes("yamaha_hd_slug.json")}
    ctx = make_ctx(page, routes, adapter="yamaha_product", manufacturer="yamaha")
    r = get_adapter("yamaha_product").collect(ctx)
    item = r.items[0]
    assert item.title == "Ténéré 700 (Low)" and item.model_year == 2027
    assert item.model_year_evidence == "productYear field in official product data"
    assert item.data["colours"] == ["Crystal Graphite", "Icon Blue"]
    assert item.data["specs"]["Engine › Displacement"] == "689cc"
    assert item.data["licence"] == ["A"]
    assert [r_.url for r_ in ctx.fetch.results] == [page.rstrip("/") + ".model.json", endpoint]


def test_triumph_model_adapter():
    url = "https://www.triumphmotorcycles.co.uk/motorcycles/roadsters/trident/trident-660"
    r = collect("triumph_model_page", url, {url: fixture_bytes("triumph_trident660.html")}, config={"model_name": "Trident 660"})
    item = r.items[0]
    assert item.data["price_text"] == "From £7,825.00" and item.data["price_gbp"] == 7825.0
    assert item.data["colours"] == ["Cosmic Yellow", "Snowdonia White", "Stone Grey"]
    assert item.data["specs"]["Engine & Transmission › Capacity"] == "660 cc"
    assert item.data["specs"]["Dimensions and weights › Seat height"] == "810 mm"


def test_page_text_adapter_and_not_modified():
    url = "https://www.honda.co.uk/page.html"
    r = collect("page_text", url, {url: NOISY})
    assert "CBR650R" in r.text and not r.items
    ctx = make_ctx(url, {url: NOISY}, adapter="page_text")
    ctx.use_conditional = True
    ctx.validators = {url: ("fixture-etag", None)}
    with pytest.raises(NotModified):
        get_adapter("page_text").collect(ctx)
