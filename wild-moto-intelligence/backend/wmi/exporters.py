"""Specification exporters (CMS-ready HTML / JSON) with a configurable profile.

The real Wild CMS Toolkit format has **not** been provided yet, so the default
profile emits clean, generic semantic HTML. Once real examples are supplied, a
new profile (field mappings, heading levels, wrapper classes, group order) can
be added here or saved in the ``export_profiles`` app setting — no code changes
to callers are needed.
"""

from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass, field
from typing import Any

from lxml import html as lxml_html


@dataclass
class ExportProfile:
    key: str = "generic_semantic"
    label: str = "Generic semantic HTML (placeholder until Wild CMS Toolkit examples are supplied)"
    heading_level: int = 3
    wrapper_class: str = "spec-table"
    table_class: str = ""
    caption_template: str = "{model} technical specifications"
    include_groups: list[str] | None = None  # None = all, in source order
    field_mappings: dict[str, str] = field(default_factory=dict)  # source field label → output label
    group_mappings: dict[str, str] = field(default_factory=dict)


PROFILES: dict[str, ExportProfile] = {"generic_semantic": ExportProfile()}


def profile_from_dict(d: dict[str, Any]) -> ExportProfile:
    allowed = {k: v for k, v in d.items() if k in ExportProfile.__dataclass_fields__}
    return ExportProfile(**allowed)


def grouped_specs(specs: list[dict[str, Any]], profile: ExportProfile) -> list[tuple[str, list[tuple[str, str]]]]:
    groups: dict[str, list[tuple[str, str]]] = {}
    for s in specs:
        g = profile.group_mappings.get(s.get("group") or "General", s.get("group") or "General")
        if profile.include_groups is not None and g not in profile.include_groups:
            continue
        label = profile.field_mappings.get(s["field"], s["field"])
        groups.setdefault(g, []).append((label, s["value"]))
    return list(groups.items())


def specs_to_html(model: str, model_year: int | None, specs: list[dict[str, Any]], profile: ExportProfile,
                  source_urls: list[str] | None = None) -> str:
    e = html.escape
    h = max(2, min(6, profile.heading_level))
    title = f"{model} ({model_year})" if model_year else model
    cls = f' class="{e(profile.wrapper_class, quote=True)}"' if profile.wrapper_class else ""
    tcls = f' class="{e(profile.table_class, quote=True)}"' if profile.table_class else ""
    out = [f"<section{cls}>", f"<h{h}>{e(profile.caption_template.format(model=title))}</h{h}>"]
    for group, rows in grouped_specs(specs, profile):
        out.append(f"<h{h + 1 if h < 6 else 6}>{e(group)}</h{h + 1 if h < 6 else 6}>")
        out.append(f"<table{tcls}>")
        out.append("<tbody>")
        for label, value in rows:
            out.append(f'<tr><th scope="row">{e(label)}</th><td>{e(value)}</td></tr>')
        out.append("</tbody>")
        out.append("</table>")
    if source_urls:
        out.append("<p><small>Source: " + ", ".join(
            f'<a href="{e(u, quote=True)}">{e(u)}</a>' for u in source_urls) + "</small></p>")
    out.append("</section>")
    return "\n".join(out)


def specs_to_json(model: str, model_year: int | None, specs: list[dict[str, Any]], profile: ExportProfile,
                  source_urls: list[str] | None = None) -> str:
    return json.dumps({
        "model": model, "model_year": model_year, "profile": profile.key,
        "groups": [{"group": g, "specifications": [{"label": l, "value": v} for l, v in rows]}
                   for g, rows in grouped_specs(specs, profile)],
        "sources": source_urls or [],
    }, ensure_ascii=False, indent=2)


def validate_export_html(fragment: str) -> list[str]:
    """Return a list of problems (empty = valid) for exported HTML."""
    problems: list[str] = []
    if re.search(r"<script|javascript:|\son\w+\s*=", fragment, re.I):
        problems.append("Contains script or event-handler markup")
    if re.search(r"\sstyle\s*=", fragment, re.I):
        problems.append("Contains inline styles")
    try:
        root = lxml_html.fragment_fromstring(fragment, create_parent="div")
    except Exception as exc:  # pragma: no cover - lxml is lenient
        return problems + [f"Not parseable: {exc}"]
    for table in root.iter("table"):
        if not list(table.iter("tr")):
            problems.append("Empty table")
    headings = [int(el.tag[1]) for el in root.iter() if isinstance(el.tag, str) and re.fullmatch(r"h[1-6]", el.tag)]
    for a, b in zip(headings, headings[1:]):
        if b > a + 1:
            problems.append(f"Heading level jumps from h{a} to h{b}")
    return problems
