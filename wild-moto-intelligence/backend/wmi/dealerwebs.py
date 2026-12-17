"""DealerWebs CMS specification format.

Maps each manufacturer's own specification labels (Honda "Max. Power Output (kW @ rpm)",
Triumph "Max power", Yamaha "Maximum power" …) onto one standard DealerWebs field list,
and renders it in the DealerWebs house layout taken from the user's
"DealerWebs Fantic Bike Workflow Prompt":

    **Label**  (bold)
    value
    (blank line between specifications)

Rules: values are copied exactly as the manufacturer publishes them (no unit
conversion, no rewording); "N/A"/empty values count as not published; weights keep
their qualifier (kerb / wet / dry) because those are different measurements;
fields a source does not publish are reported as "not confirmed", never filled in.
"""

from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass, field
from typing import Any

# (standard DealerWebs label, label regexes tried in order, regexes that must NOT match)
FIELDS: list[tuple[str, list[str], list[str]]] = [
    ("Engine type", [r"^engine type$", r"^type$"], []),
    ("Displacement", [r"displacement", r"^capacity$"], [r"fuel|tank|oil|battery"]),
    ("Bore and stroke", [r"bore\s*[x×]\s*stroke", r"bore and stroke"], []),
    ("Compression ratio", [r"^compression"], []),
    ("Maximum power", [r"^max(imum|\.)?\s*power"], [r"version|limited"]),
    ("Maximum torque", [r"^max(imum|\.)?\s*torque"], []),
    ("Fuel system", [r"fuel system", r"carburation", r"^system$", r"fuel injection"], []),
    ("Transmission", [r"^gearbox$", r"^transmission( system)?$"], [r"final"]),
    ("Front suspension", [r"front suspension", r"suspension front"], [r"travel"]),
    ("Rear suspension", [r"rear suspension", r"suspension rear"], [r"travel"]),
    ("Front brakes", [r"^front brakes?$", r"^brakes? front$"], []),
    ("Rear brakes", [r"^rear brakes?$", r"^brakes? rear$"], []),
    ("Front tyre", [r"^front tyre", r"tyre size front"], []),
    ("Rear tyre", [r"^rear tyre", r"tyre size rear"], []),
    ("Overall dimensions", [r"^dimensions"], []),
    ("Wheelbase", [r"^wheel\s?base"], []),
    ("Seat height", [r"^seat height"], []),
    ("Ground clearance", [r"ground clearance"], []),
    ("Weight", [r"^(kerb|wet|dry|curb)?\s*weight"], []),
    ("Fuel capacity", [r"fuel (tank )?capacity"], []),
    ("Fuel consumption", [r"fuel consumption"], []),
    ("CO2 emissions", [r"^c[o0]2 (emissions?|figures)"], [r"standard"]),
]

UNPUBLISHED = {"", "n/a", "na", "-", "–", "tbc", "tba", "not available"}


_LABEL_UNIT = re.compile(r"\((g/km|mm|kg|cc|kw|nm|l|litres|ps|bhp|mpg|km/h|mph)\)\s*$", re.I)


def _with_label_unit(value: str, source_label: str) -> str:
    """'112' + label 'C02 Emissions (g/km)' → '112 g/km'. Only for bare numbers with a stated unit."""
    m = _LABEL_UNIT.search(source_label)
    if m and re.fullmatch(r"[\d.,]+", value):
        return f"{value} {m.group(1)}"
    return value


def _clean_label(label: str) -> str:
    label = re.sub(r"\([^)]*\)", " ", label)  # drop unit hints such as "(kW @ rpm)"
    return re.sub(r"\s+", " ", label).strip().lower()


def _published(value: Any) -> bool:
    return value is not None and str(value).strip().lower() not in UNPUBLISHED


@dataclass
class DealerWebsSpecs:
    fields: list[dict[str, Any]] = field(default_factory=list)  # label, value, source_fields
    missing: list[str] = field(default_factory=list)  # standard labels not published by the source
    not_included: list[str] = field(default_factory=list)  # source labels with no DealerWebs field

    def as_text(self) -> str:
        return "\n\n".join(f"{f['label']}\n{f['value']}" for f in self.fields)

    def as_html(self) -> str:
        e = html.escape
        return "\n".join(f"<p><strong>{e(f['label'])}</strong><br>{e(str(f['value']))}</p>" for f in self.fields)

    def as_json(self, **meta: Any) -> str:
        return json.dumps({**meta, "fields": self.fields, "not_confirmed": self.missing,
                           "not_included": self.not_included}, ensure_ascii=False, indent=2)


def map_specs(specs: list[dict[str, Any]]) -> DealerWebsSpecs:
    """``specs``: rows with ``field``, ``value`` and optional ``group`` (source order preserved)."""
    rows = [r for r in specs if _published(r.get("value"))]
    labels = [_clean_label(r["field"]) for r in rows]
    used: set[int] = set()
    out = DealerWebsSpecs()

    def find(patterns: list[str], excludes: list[str]) -> int | None:
        for pat in patterns:
            for i, lab in enumerate(labels):
                if i in used or not re.search(pat, lab):
                    continue
                if any(re.search(x, lab) for x in excludes):
                    continue
                return i
        return None

    for label, patterns, excludes in FIELDS:
        i = find(patterns, excludes)
        if i is not None:
            used.add(i)
            value = _with_label_unit(str(rows[i]["value"]).strip(), rows[i]["field"])
            if label == "Weight":
                q = labels[i].replace("weight", "").strip()
                if q:
                    value = f"{value} ({q})"
            out.fields.append({"label": label, "value": value, "source_fields": [rows[i]["field"]]})
            continue
        combined = _combine(label, rows, labels, used)
        if combined:
            out.fields.append(combined)
        else:
            out.missing.append(label)

    leftovers = [rows[i]["field"] for i in range(len(rows)) if i not in used]
    out.not_included = list(dict.fromkeys(leftovers))  # same label in two groups → listed once
    return out


def _combine(label: str, rows: list[dict[str, Any]], labels: list[str], used: set[int]) -> dict[str, Any] | None:
    """Build a field from several published values (e.g. separate Bore and Stroke rows)."""
    def idx(rx: str) -> int | None:
        return next((i for i, lab in enumerate(labels) if i not in used and re.fullmatch(rx, lab)), None)

    if label == "Bore and stroke":
        b, s = idx(r"bore"), idx(r"stroke")
        if b is not None and s is not None:
            used.update({b, s})
            return {"label": label, "value": f"{rows[b]['value']} × {rows[s]['value']}",
                    "source_fields": [rows[b]["field"], rows[s]["field"]]}
    if label == "Overall dimensions":
        parts = [(name, idx(rx)) for name, rx in (("Length", r"(overall )?length"), ("Width", r"(overall )?width"),
                                                  ("Height", r"(overall )?height"))]
        found = [(name, i) for name, i in parts if i is not None]
        if len(found) >= 2:
            used.update(i for _, i in found)
            value = " × ".join(f"{name} {rows[i]['value']}" for name, i in found)
            if len(found) < 3:
                value += " (length not published)" if not any(n == "Length" for n, _ in found) else ""
            return {"label": label, "value": value, "source_fields": [rows[i]["field"] for _, i in found]}
    return None


def image_filename(brand: str, model: str, colour: str | None = None, ext: str = "jpg") -> str:
    """DealerWebs image naming: lowercase, hyphen-separated, colour included, no branding."""
    from wmi.extract.normalise import slugify

    parts = [brand, model] + ([colour] if colour else [])
    return slugify(" ".join(parts)) + f".{ext}"


def images_zip_name(brand: str, model: str) -> str:
    from wmi.extract.normalise import slugify

    return slugify(f"{brand} {model}") + "-images.zip"
