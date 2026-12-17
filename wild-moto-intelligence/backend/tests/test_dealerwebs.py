"""DealerWebs CMS specification format (field mapping, house layout, honesty rules)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from tests.conftest import FixtureFetcher, fixture_bytes, make_ctx
from wmi.adapters import get_adapter
from wmi.dealerwebs import image_filename, images_zip_name, map_specs

HONDA = "https://www.honda.co.uk/motorcycles/range/super-sport/cbr650r/specifications-and-price.html"
TRIUMPH = "https://www.triumphmotorcycles.co.uk/motorcycles/roadsters/trident/trident-660"
YAMAHA = "https://www.yamaha-motor.eu/gb/en/motorcycles/adventure/pdp/t-n-r-700-low/"
YAMAHA_DATA = "https://hyperdrive.yamaha-motor.eu/products/yme-prod-uk/slug=t-n-r-700-low?locale=en-GB"


def _rows(adapter, url, routes):
    item = get_adapter(adapter).collect(make_ctx(url, routes, adapter=adapter)).items[0]
    return [{"field": k.split(" › ", 1)[1], "group": k.split(" › ", 1)[0], "value": v} for k, v in item.data["specs"].items()]


@pytest.fixture(scope="module")
def mapped():
    return {
        "honda": map_specs(_rows("honda_uk_spec_page", HONDA, {HONDA: fixture_bytes("honda_cbr650r_specs.html")})),
        "triumph": map_specs(_rows("triumph_model_page", TRIUMPH, {TRIUMPH: fixture_bytes("triumph_trident660.html")})),
        "yamaha": map_specs(_rows("yamaha_product", YAMAHA, {
            YAMAHA.rstrip("/") + ".model.json": fixture_bytes("yamaha_pdp.model.json"),
            YAMAHA_DATA: fixture_bytes("yamaha_hd_slug.json")})),
    }


def _get(m, label):
    return next((f["value"] for f in m.fields if f["label"] == label), None)


def test_each_manufacturer_maps_to_standard_fields(mapped):
    for name, m in mapped.items():
        assert len(m.fields) == 21, name
    assert _get(mapped["honda"], "Maximum power") == "70kW / 12,000rpm"
    assert _get(mapped["triumph"], "Maximum power") == "95 PS / 95 bhp (70 kW) @ 11,250 rpm"
    assert _get(mapped["yamaha"], "Maximum power") == "54,0 kW (73,4 PS) @ 9.000 rpm"  # verbatim, not "corrected"


def test_unpublished_fields_are_not_confirmed_never_invented(mapped):
    assert mapped["honda"].missing == ["Fuel consumption"]
    assert mapped["triumph"].missing == ["Ground clearance"]
    assert mapped["yamaha"].missing == ["CO2 emissions"]  # Yamaha publishes "N/A"


def test_weight_keeps_its_qualifier_and_units_come_from_official_labels(mapped):
    assert _get(mapped["honda"], "Weight") == "211kg (kerb)"
    assert _get(mapped["triumph"], "Weight") == "195 kg (wet)"
    assert _get(mapped["honda"], "CO2 emissions") == "112 g/km"  # unit from "C02 Emissions (g/km)"


def test_combined_fields(mapped):
    assert _get(mapped["triumph"], "Bore and stroke") == "74 mm × 51.1 mm"
    assert _get(mapped["triumph"], "Overall dimensions") == "Width 815 mm × Height 1088 mm (length not published)"
    assert _get(mapped["yamaha"], "Overall dimensions") == "Length 2.350 mm × Width 935 mm × Height 1.440 mm"


def test_house_layout_text_and_html():
    m = map_specs([{"field": "Engine type", "value": "Parallel twin <DOHC> & more"},
                   {"field": "Seat height", "value": "810 mm"}])
    assert m.as_text() == "Engine type\nParallel twin <DOHC> & more\n\nSeat height\n810 mm"
    assert m.as_html() == ("<p><strong>Engine type</strong><br>Parallel twin &lt;DOHC&gt; &amp; more</p>\n"
                           "<p><strong>Seat height</strong><br>810 mm</p>")


def test_image_naming_rules():
    assert image_filename("Fantic", "Rampage 1.4 Sport", "Black") == "fantic-rampage-1-4-sport-black.jpg"
    assert images_zip_name("Fantic", "Rampage 1.4 Sport") == "fantic-rampage-1-4-sport-images.zip"


def test_dealerwebs_api(temp_db, tmp_path, monkeypatch):
    from sqlalchemy import select

    from wmi import db
    from wmi.config import reset_settings_cache
    from wmi.main import create_app
    from wmi.models import Source
    from wmi.monitor.scanner import scan_source

    monkeypatch.setenv("WMI_FRONTEND_DIST", str(tmp_path / "no-dist"))
    reset_settings_cache()
    with TestClient(create_app()) as client:
        with db.session_scope() as s:
            sid = s.scalar(select(Source.id).where(Source.url == HONDA))
        scan_source(sid, fetcher=FixtureFetcher({HONDA: fixture_bytes("honda_cbr650r_specs.html")}))
        model = next(m for m in client.get("/api/models?with_specs=true").json() if m["name"] == "CBR650R")
        data = client.get(f"/api/models/{model['id']}/dealerwebs").json()
        assert len(data["fields"]) == 21 and data["not_confirmed"] == ["Fuel consumption"]
        assert data["image_names"]["per_colour"]["Grand Prix Red"] == "honda-cbr650r-grand-prix-red.jpg"
        text = client.get(f"/api/models/{model['id']}/export?profile=dealerwebs&format=text")
        assert text.status_code == 200 and text.text.startswith("Engine type\nLiquid-cooled")
        html = client.get(f"/api/models/{model['id']}/export?profile=dealerwebs&format=html&download=true")
        assert "<strong>Seat height</strong><br>810mm" in html.text
        assert "attachment" in html.headers["content-disposition"]
        assert client.get("/api/export-profiles").json()[0]["key"] == "dealerwebs"
