"""Triumph UK model page adapter (www.triumphmotorcycles.co.uk).

Verified 2026-11-21: model pages are server-rendered (Next.js). The UK price is
shown as "From £x,xxx.xx"; specifications sit in accordion groups as ``h4``
label / ``p`` value pairs; colour names are present in the embedded 360°
spritesheet data (``colorName``).
"""

from __future__ import annotations

import re

from wmi.adapters.base import Adapter, AdapterError, AdapterResult, ExtractedItem, ScanContext
from wmi.extract.modelyear import detect_model_year
from wmi.extract.normalise import canonical_url, clean_text, soup_of
from wmi.extract.parsers import parse_gbp

_FROM_PRICE = re.compile(r"From\s*£\s?[\d,]+(?:\.\d{2})?", re.I)
_COLOUR = re.compile(r'colorName\\?"\s*:\s*\{\\?"type\\?"\s*:\s*\\?"text\\?"\s*,\s*\\?"value\\?"\s*:\s*\\?"([^"\\]{2,60})')


class TriumphModelPageAdapter(Adapter):
    key = "triumph_model_page"
    label = "Triumph UK model page"
    description = "Extracts the UK 'From' price, specification groups and colour names from a Triumph UK model page."
    default_source_type = "model_page"
    config_help = {"model_name": "Model name to record (defaults to the page heading)."}

    def collect(self, ctx: ScanContext) -> AdapterResult:
        res = ctx.get(ctx.source.url, conditional=True)
        html = res.text
        soup = soup_of(html)

        specs: dict[str, str] = {}
        groups: dict[str, str] = {}
        for acc in soup.select("div.group\\/accordion"):
            trigger = acc.find(["button", "h3", "h2"])
            gname = clean_text(trigger.get_text(" ")) if trigger else "General"
            for h4 in acc.find_all("h4"):
                p = h4.find_next_sibling("p")
                if p is None:
                    continue
                field, value = clean_text(h4.get_text(" ")), clean_text(p.get_text(" "))
                if field and value:
                    key = f"{gname} › {field}"
                    specs[key] = value
                    groups[key] = gname
        if not specs:
            # Fallback: any h4+p pairs (layout variations).
            for h4 in soup.find_all("h4"):
                p = h4.find_next_sibling("p")
                if p is not None and clean_text(h4.get_text()) and clean_text(p.get_text()):
                    specs[f"General › {clean_text(h4.get_text(' '))}"] = clean_text(p.get_text(" "))
        if not specs:
            raise AdapterError("No specification rows found — page layout may have changed")

        text_all = clean_text(soup.get_text(" "))
        m = _FROM_PRICE.search(text_all)
        price_text = clean_text(m.group(0)) if m else None
        colours = sorted({clean_text(c).title() for c in _COLOUR.findall(html)})
        h1 = soup.find("h1")
        heading = clean_text(h1.get_text(" ")) if h1 else None
        title_el = soup.title
        page_title = clean_text(title_el.get_text()) if title_el else ""
        model_name = ctx.config.get("model_name") or (page_title.split("|")[-1].strip() if "|" in page_title else heading) or "Unknown model"
        year, evidence = detect_model_year(heading or "", kind="page heading")

        item = ExtractedItem(
            key="spec_set", item_type="spec_set", title=model_name, url=canonical_url(res.final_url),
            model_name=model_name, model_year=year, model_year_evidence=evidence,
            data={
                "price_text": price_text,
                "price_gbp": parse_gbp(price_text),
                "colours": colours,
                "specs": specs,
                "_spec_groups": groups,
                "_page_title": page_title,
            },
        )
        lines = [f"{k}: {v}" for k, v in specs.items()]
        text = "\n".join([f"Model: {model_name}", f"Price: {price_text}", "Colours: " + ", ".join(colours)] + lines)
        return AdapterResult(items=[item], text=text, documents=[res], meta={"spec_rows": len(specs)})
