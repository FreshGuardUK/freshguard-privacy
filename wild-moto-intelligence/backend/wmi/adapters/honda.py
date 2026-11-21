"""Honda UK adapters (www.honda.co.uk).

Structures verified on 2026-11-21:

* Range page: ``.hme-range__item`` cards with ``.hme-range__item-details-name``,
  ``-price``, ``-tag-text`` and a "Learn more" link to ``.../overview.html``.
  The product image asset path encodes the model year (``_2027``, ``27YM``).
* Specifications page: ``.hme-bike-specifications-compare__spec-group`` blocks
  with ``-spec-name`` / ``-spec-value`` rows; colours in the visualiser dropdown.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

from wmi.adapters.base import Adapter, AdapterError, AdapterResult, ExtractedItem, ScanContext
from wmi.extract.modelyear import detect_model_year
from wmi.extract.normalise import canonical_url, clean_text, html_to_text, slugify, soup_of
from wmi.extract.parsers import parse_gbp


def _category_from_url(url: str) -> str | None:
    m = re.search(r"/motorcycles/range/([^/]+)/", urlsplit(url).path)
    return m.group(1) if m else None


def _img_src(el) -> str:
    img = el.select_one("img") if el is not None else None
    if img is None:
        return ""
    return img.get("data-src") or img.get("src") or ""


class HondaUkRangeAdapter(Adapter):
    key = "honda_uk_range"
    label = "Honda UK range page"
    description = "Extracts every model card (name, UK price, tags, model-year hint) from the Honda UK range page."
    default_source_type = "model_range"

    def collect(self, ctx: ScanContext) -> AdapterResult:
        res = ctx.get(ctx.source.url, conditional=True)
        soup = soup_of(res.text)
        cards = soup.select(".hme-range__item")
        items: dict[str, ExtractedItem] = {}
        for card in cards:
            name_el = card.select_one(".hme-range__item-details-name")
            link_el = card.select_one("a.hme-range__item-details-cta--link") or card.select_one("a[href*='/overview']")
            if name_el is None:
                continue
            name = clean_text(name_el.get_text(" "))
            if not name:
                continue
            url = canonical_url(link_el["href"], base=res.final_url) if link_el and link_el.get("href") else None
            price_el = card.select_one(".hme-range__item-details-price")
            price_text = clean_text(price_el.get_text(" ")) if price_el else None
            tags = sorted({clean_text(t.get_text(" ")) for t in card.select(".hme-range__item-details-tag-text")} - {""})
            image = _img_src(card)
            year, evidence = detect_model_year(image, kind="asset")
            category = _category_from_url(url) if url else None
            key = f"{slugify(name)}|{urlsplit(url).path.lower() if url else ''}"
            if key in items:  # same model listed in two categories → merge
                cats = set(items[key].data.get("categories", [])) | ({category} if category else set())
                items[key].data["categories"] = sorted(cats)
                continue
            item_id_el = card.select_one("[data-item-id]")
            spec_url = re.sub(r"/[^/]+\.html$", "/specifications-and-price.html", url, flags=re.I) if url else None
            items[key] = ExtractedItem(
                key=key, item_type="model", title=name, url=url, model_name=name,
                model_year=year, model_year_evidence=evidence,
                data={
                    "price_text": price_text or None,
                    "price_gbp": parse_gbp(price_text),
                    "tags": tags,
                    "categories": [category] if category else [],
                    "_image": image,
                    "_spec_url": spec_url,
                    "_item_id": item_id_el.get("data-item-id") if item_id_el is not None else None,
                },
            )
        if not items and cards:
            raise AdapterError("Range cards found but no model names extracted — page layout may have changed")
        text = html_to_text(res.text, scope=".hme-range__items") or html_to_text(res.text)
        return AdapterResult(items=list(items.values()), text=text, documents=[res],
                             meta={"cards": len(cards), "models": len(items)})


class HondaUkSpecPageAdapter(Adapter):
    key = "honda_uk_spec_page"
    label = "Honda UK specifications page"
    description = "Extracts grouped technical specifications, colours and UK price from a Honda UK 'specifications-and-price' page."
    default_source_type = "spec_page"
    config_help = {"model_name": "Model name to record (defaults to the name shown on the page)."}

    def collect(self, ctx: ScanContext) -> AdapterResult:
        res = ctx.get(ctx.source.url, conditional=True)
        soup = soup_of(res.text)
        specs: dict[str, dict[str, Any]] = {}
        for group in soup.select(".hme-bike-specifications-compare__spec-group"):
            title_el = group.select_one(".hme-bike-specifications-compare__spec-group-title")
            gname = clean_text(title_el.get_text(" ")) if title_el else "General"
            for row in group.select(".hme-bike-specifications-compare__spec"):
                n = row.select_one(".hme-bike-specifications-compare__spec-name")
                v = row.select_one(".hme-bike-specifications-compare__spec-value")
                if not n or not v:
                    continue
                field, value = clean_text(n.get_text(" ")), clean_text(v.get_text(" "))
                if field and value:
                    specs[f"{gname} › {field}"] = {"group": gname, "field": field, "value": value}
        if not specs:
            raise AdapterError("No specification rows found — page layout may have changed or this is not a spec page")
        name_el = soup.select_one(".hme-bike-specifications-visualiser__name")
        price_el = soup.select_one(".hme-bike-specifications-visualiser__price")
        page_name = clean_text(name_el.get_text(" ")) if name_el else None
        price_text = clean_text(price_el.get_text(" ")) if price_el else None
        colours = sorted({
            clean_text(c.get_text(" "))
            for c in soup.select(".hme-bike-specifications-visualiser__colour-dropdown-list-item-button-name")
        } - {""})
        images = " ".join(_img_src(el) for el in soup.select(".hme-bike-specifications-visualiser__image"))
        year, evidence = detect_model_year(images, kind="asset")
        model_name = ctx.config.get("model_name") or page_name or "Unknown model"
        item = ExtractedItem(
            key="spec_set", item_type="spec_set", title=model_name, url=canonical_url(res.final_url),
            model_name=model_name, model_year=year, model_year_evidence=evidence,
            data={
                "price_text": price_text,
                "price_gbp": parse_gbp(price_text),
                "colours": colours,
                "specs": {k: v["value"] for k, v in specs.items()},
                "_spec_groups": {k: v["group"] for k, v in specs.items()},
                "_page_name": page_name,
            },
        )
        lines = [f"{k}: {v['value']}" for k, v in specs.items()]
        text = "\n".join([f"Model: {page_name}", f"Price: {price_text}", "Colours: " + ", ".join(colours)] + lines)
        return AdapterResult(items=[item], text=text, documents=[res], meta={"spec_rows": len(specs)})
