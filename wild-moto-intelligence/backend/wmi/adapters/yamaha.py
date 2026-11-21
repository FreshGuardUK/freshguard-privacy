"""Yamaha UK product adapter (www.yamaha-motor.eu/gb/en).

The Yamaha site is an Adobe AEM single-page application. Product pages expose
an AEM page model at ``<page>.model.json`` which advertises the product-data URL
(``hyperdriveEndpoint``) that the public page itself loads. This adapter follows
**only** that advertised URL — it never constructs or guesses API requests.
"""

from __future__ import annotations

import json
from typing import Any

from wmi.adapters.base import Adapter, AdapterError, AdapterResult, ExtractedItem, ScanContext
from wmi.extract.normalise import canonical_url, clean_text
from wmi.extract.parsers import parse_gbp, parse_iso_datetime


def _find_key(obj: Any, key: str) -> Any:
    stack = [obj]
    while stack:
        cur = stack.pop(0)
        if isinstance(cur, dict):
            if key in cur and isinstance(cur[key], str):
                return cur[key]
            stack.extend(v for v in cur.values() if isinstance(v, (dict, list)))
        elif isinstance(cur, list):
            stack.extend(cur)
    return None


def _kv(pairs: list) -> dict[str, Any]:
    """Yamaha encodes objects as lists of {name, value} pairs."""
    out: dict[str, Any] = {}
    for p in pairs or []:
        if isinstance(p, dict) and "name" in p:
            out[p["name"]] = p.get("value")
    return out


def _localised(value: Any, locale: str = "en-GB") -> Any:
    if isinstance(value, dict):
        return value.get(locale) or value.get("en") or next(iter(value.values()), None)
    return value


def parse_tech_specs(raw: Any) -> dict[str, dict[str, str]]:
    specs: dict[str, dict[str, str]] = {}
    for group in raw or []:
        g = _kv(group)
        gname = clean_text(str(_localised(g.get("name")) or "General"))
        for row in g.get("specifications") or []:
            r = _kv(row)
            field = clean_text(str(_localised(r.get("name")) or ""))
            value = _localised(r.get("localizedValue"))
            if value is None:
                value = _localised(r.get("value"))
            value = clean_text(str(value)) if value not in (None, "") else ""
            if field and value:
                specs[f"{gname} › {field}"] = {"group": gname, "field": field, "value": value}
    return specs


class YamahaProductAdapter(Adapter):
    key = "yamaha_product"
    label = "Yamaha UK product page"
    description = (
        "Reads a Yamaha GB product page's AEM page model, then the product data URL that page advertises: "
        "model year, colours, technical specifications and price (when published)."
    )
    default_source_type = "model_page"

    def collect(self, ctx: ScanContext) -> AdapterResult:
        page_url = ctx.source.url.rstrip("/")
        # The page model only tells us where the data lives; it is fetched unconditionally so a
        # 304 on it can never hide a change in the product data itself.
        model_res = ctx.get(page_url + ".model.json", accept="application/json")
        try:
            page_model = json.loads(model_res.content)
        except ValueError as exc:
            raise AdapterError("Page model is not valid JSON") from exc
        endpoint = _find_key(page_model, "hyperdriveEndpoint")
        if not endpoint:
            raise AdapterError("Page model does not advertise a product data URL (hyperdriveEndpoint)")
        data_res = ctx.get(endpoint, conditional=True, accept="application/json")
        try:
            product = json.loads(data_res.content)
        except ValueError as exc:
            raise AdapterError("Product data is not valid JSON") from exc
        if not isinstance(product, dict) or not product.get("variants"):
            raise AdapterError("Product data has no variants")

        name = clean_text(product.get("productNameEn") or product.get("name") or page_model.get("title") or "")
        colours: set[str] = set()
        prices: set[str] = set()
        skus: list[str] = []
        master_attrs: dict[str, Any] = {}
        for variant in product["variants"]:
            attrs = {a.get("name"): a.get("value") for a in variant.get("attributes", []) if isinstance(a, dict)}
            if variant.get("master") or not master_attrs:
                master_attrs = attrs
            if attrs.get("colourName"):
                colours.add(clean_text(str(attrs["colourName"])))
            skus.append(variant.get("sku") or "")
            for price in variant.get("prices") or []:
                if isinstance(price, dict):
                    val = price.get("value") or {}
                    cents = val.get("centAmount") if isinstance(val, dict) else None
                    currency = val.get("currencyCode") if isinstance(val, dict) else None
                    if cents is not None and currency == "GBP":
                        prices.add(f"£{cents / 100:,.2f}")

        year = None
        evidence = None
        if str(master_attrs.get("productYear", "")).isdigit():
            year = int(master_attrs["productYear"])
            evidence = "productYear field in official product data"
        specs = parse_tech_specs(master_attrs.get("techSpecifications"))
        if not specs:
            raise AdapterError("No technical specifications in product data — format may have changed")
        product_url = master_attrs.get("productUrlCanonical") or master_attrs.get("productUrl")
        price_text = ", ".join(sorted(prices)) or None
        embargo = parse_iso_datetime(master_attrs.get("embargoExternal"))
        licence = master_attrs.get("productDriverLicenceCategory") or []
        item = ExtractedItem(
            key="spec_set", item_type="spec_set", title=name, model_name=name,
            url=canonical_url(product_url, base=page_url) if product_url else canonical_url(ctx.source.url),
            model_year=year, model_year_evidence=evidence, published_at=embargo,
            data={
                "price_text": price_text,
                "price_gbp": parse_gbp(price_text),
                "colours": sorted(colours),
                "specs": {k: v["value"] for k, v in specs.items()},
                "licence": sorted(str(x) for x in licence) if isinstance(licence, list) else [str(licence)],
                "_spec_groups": {k: v["group"] for k, v in specs.items()},
                "_skus": sorted(s for s in skus if s),
                "_product_data_url": endpoint,
                "_fact_sheet": master_attrs.get("productFactSheetUrl"),
                "_embargo_external": master_attrs.get("embargoExternal"),
            },
        )
        lines = [f"{k}: {v['value']}" for k, v in specs.items()]
        text = "\n".join([f"Model: {name} ({year})", f"Price: {price_text}", "Colours: " + ", ".join(sorted(colours))] + lines)
        return AdapterResult(items=[item], text=text, documents=[model_res, data_res],
                             meta={"spec_rows": len(specs), "variants": len(product["variants"])})
