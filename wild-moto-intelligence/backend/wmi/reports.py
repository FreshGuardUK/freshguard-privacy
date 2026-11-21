"""Findings reports: CSV, JSON and self-contained semantic HTML.

All values are escaped; the HTML report contains no scripts.
"""

from __future__ import annotations

import csv
import html
import io
import json
from datetime import datetime
from typing import Any, Iterable

from wmi.monitor.classify import CATEGORY_LABELS

REPORT_COLUMNS = [
    "id", "detected_at", "manufacturer", "model_name", "model_year", "category", "title", "field",
    "previous_value", "new_value", "confidence", "uk_relevance", "review_status", "published_at",
    "source_name", "source_url", "item_url", "evidence",
]

UK_LABELS = {
    "uk_official": "Official UK source",
    "international_unconfirmed": "International — UK availability unconfirmed",
    "unknown": "Unknown",
}


def _iso(v: Any) -> str:
    return v.isoformat() if isinstance(v, datetime) else ("" if v is None else str(v))


def finding_row(f, source_name: str, manufacturer: str) -> dict[str, Any]:
    return {
        "id": f.id,
        "detected_at": _iso(f.detected_at),
        "manufacturer": manufacturer,
        "model_name": f.model_name or "",
        "model_year": f.model_year or "",
        "category": f.category,
        "title": f.title,
        "field": f.field or "",
        "previous_value": f.previous_value or "",
        "new_value": f.new_value or "",
        "confidence": f.confidence,
        "uk_relevance": f.uk_relevance,
        "review_status": f.review_status,
        "published_at": _iso(f.published_at),
        "source_name": source_name,
        "source_url": f.source_url,
        "item_url": f.item_url or "",
        "evidence": "; ".join(f"{e.get('rule')}: {e.get('detail')}" for e in (f.evidence or [])),
    }


def to_csv(rows: Iterable[dict[str, Any]]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=REPORT_COLUMNS, extrasaction="ignore")
    w.writeheader()
    for r in rows:
        # Neutralise spreadsheet formula injection.
        w.writerow({k: ("'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@") else v) for k, v in r.items()})
    return buf.getvalue()


def to_json(rows: list[dict[str, Any]], meta: dict[str, Any]) -> str:
    return json.dumps({"meta": meta, "findings": rows}, ensure_ascii=False, indent=2)


def to_html(rows: list[dict[str, Any]], meta: dict[str, Any]) -> str:
    e = html.escape
    by_mfr: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by_mfr.setdefault(r["manufacturer"], []).append(r)
    parts = [
        "<!doctype html>",
        '<html lang="en-GB"><head><meta charset="utf-8">',
        f"<title>{e(meta.get('title', 'Findings report'))}</title>",
        "<style>body{font:15px/1.5 system-ui,sans-serif;max-width:1100px;margin:2rem auto;padding:0 1rem;color:#1b1f24}"
        "table{border-collapse:collapse;width:100%;margin:0 0 2rem}th,td{border:1px solid #d0d7de;padding:.4rem .5rem;"
        "vertical-align:top;text-align:left}th{background:#f3f4f6}td.pre{white-space:pre-wrap;font-family:ui-monospace,monospace;"
        "font-size:13px}.meta{color:#57606a}</style></head><body>",
        f"<h1>{e(meta.get('title', 'Findings report'))}</h1>",
        f"<p class=\"meta\">Generated {e(meta.get('generated_at', ''))} · {len(rows)} finding(s) · "
        f"Filters: {e(meta.get('filters', 'none'))}</p>",
        "<p class=\"meta\">Every finding was produced by deterministic monitoring of official manufacturer sources. "
        "Confidence labels are based on the listed evidence rules. A missing model is not necessarily an error.</p>",
    ]
    if not rows:
        parts.append("<p>No findings match the selected filters.</p>")
    for mfr, items in sorted(by_mfr.items()):
        parts.append(f"<h2>{e(mfr)}</h2>")
        parts.append("<table><thead><tr><th>Detected</th><th>Category</th><th>Finding</th><th>Change</th>"
                     "<th>Confidence</th><th>UK relevance</th><th>Status</th><th>Source</th></tr></thead><tbody>")
        for r in items:
            change = ""
            if r["previous_value"] or r["new_value"]:
                change = f"{e(str(r['previous_value']) or '—')} → {e(str(r['new_value']) or '—')}"
            link = r["item_url"] or r["source_url"]
            parts.append(
                "<tr>"
                f"<td>{e(r['detected_at'][:16].replace('T', ' '))}</td>"
                f"<td>{e(CATEGORY_LABELS.get(r['category'], r['category']))}</td>"
                f"<td>{e(r['title'])}</td>"
                f"<td class=\"pre\">{change}</td>"
                f"<td>{e(r['confidence'])}</td>"
                f"<td>{e(UK_LABELS.get(r['uk_relevance'], r['uk_relevance']))}</td>"
                f"<td>{e(r['review_status'])}</td>"
                f"<td><a href=\"{e(link, quote=True)}\" rel=\"noopener noreferrer\">{e(r['source_name'])}</a></td>"
                "</tr>"
            )
        parts.append("</tbody></table>")
    parts.append("</body></html>")
    return "\n".join(parts)
