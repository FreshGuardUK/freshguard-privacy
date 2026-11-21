"""Parsers for sitemaps, feeds, prices and specification values."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from time import struct_time

import feedparser
from lxml import etree

from wmi.extract.normalise import clean_text

# ---------------------------------------------------------------------------
# Sitemaps
# ---------------------------------------------------------------------------


@dataclass
class SitemapEntry:
    loc: str
    lastmod: str | None = None


class ParseError(ValueError):
    pass


def parse_sitemap(content: bytes) -> tuple[bool, list[SitemapEntry]]:
    """Return ``(is_index, entries)``. Namespace-agnostic, resistant to XXE."""
    parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False, recover=False)
    try:
        root = etree.fromstring(content.lstrip(b"\xef\xbb\xbf").strip(), parser=parser)
    except etree.XMLSyntaxError as exc:
        raise ParseError(f"Invalid sitemap XML: {exc}") from exc
    tag = etree.QName(root).localname
    if tag not in ("urlset", "sitemapindex"):
        raise ParseError(f"Not a sitemap (root element <{tag}>)")
    entries: list[SitemapEntry] = []
    child_tag = "sitemap" if tag == "sitemapindex" else "url"
    for node in root:
        if not isinstance(node.tag, str) or etree.QName(node).localname != child_tag:
            continue
        loc = lastmod = None
        for sub in node:
            if not isinstance(sub.tag, str):
                continue
            name = etree.QName(sub).localname
            if name == "loc":
                loc = (sub.text or "").strip()
            elif name == "lastmod":
                lastmod = (sub.text or "").strip() or None
        if loc:
            entries.append(SitemapEntry(loc, lastmod))
    return tag == "sitemapindex", entries


def parse_iso_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    v = value.strip().replace("Z", "+00:00")
    # Tolerate '2026-09-30T16:03+00:00' (no seconds) and date-only values.
    for fmt in ("%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M%z", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(v, fmt)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    try:
        dt = datetime.fromisoformat(v)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# Feeds
# ---------------------------------------------------------------------------


@dataclass
class FeedEntry:
    title: str
    link: str
    guid: str | None
    published: datetime | None
    summary: str


def _struct_to_dt(st: struct_time | None) -> datetime | None:
    if not st:
        return None
    return datetime(*st[:6], tzinfo=timezone.utc)


def parse_feed(content: bytes) -> tuple[str | None, list[FeedEntry]]:
    d = feedparser.parse(content)
    if d.bozo and not d.entries and not d.feed:
        raise ParseError(f"Invalid feed: {type(d.bozo_exception).__name__}")
    entries = []
    for e in d.entries:
        entries.append(
            FeedEntry(
                title=clean_text(e.get("title")),
                link=(e.get("link") or "").strip(),
                guid=e.get("id"),
                published=_struct_to_dt(e.get("published_parsed") or e.get("updated_parsed")),
                summary=clean_text(re.sub(r"<[^>]+>", " ", e.get("summary") or "")),
            )
        )
    return d.feed.get("title"), entries


# ---------------------------------------------------------------------------
# Prices
# ---------------------------------------------------------------------------

_GBP = re.compile(r"£\s?(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d{2}))?")


def parse_gbp(text: str | None) -> float | None:
    """First GBP amount in ``text`` → float, validated to a plausible vehicle price."""
    if not text:
        return None
    m = _GBP.search(text)
    if not m:
        return None
    value = float(m.group(1).replace(",", "") + ("." + m.group(2) if m.group(2) else ""))
    return value if 300 <= value <= 150_000 else None


# ---------------------------------------------------------------------------
# Specification values
# ---------------------------------------------------------------------------

_UNIT_WORDS = {
    "cc": "cc", "cm3": "cc", "cm³": "cc", "mm": "mm", "kg": "kg", "kw": "kW", "ps": "PS", "bhp": "bhp",
    "hp": "hp", "nm": "Nm", "l": "L", "litres": "L", "litre": "L", "liters": "L", "rpm": "rpm",
    "km/h": "km/h", "mph": "mph", "°": "°", "deg": "°", "degrees": "°", "g/km": "g/km", "ah": "Ah",
    "v": "V", "kwh": "kWh", "mpg": "mpg", "km": "km", "miles": "miles", "in": "in", "inch": "in",
}
_NUM_UNIT = re.compile(r"(-?\d{1,3}(?:,\d{3})+|-?\d+(?:\.\d+)?)\s*(kwh|km/h|g/km|cm3|cm³|cc|mm|kg|kw|ps|bhp|hp|nm|litres?|liters|rpm|mph|°|degrees|deg|ah|mpg|miles|km|l|v)?\b", re.I)


def parse_spec_value(raw: str) -> tuple[float | None, str | None]:
    """Primary numeric value and unit of a spec string (``'70kW / 12,000rpm'`` → ``(70.0, 'kW')``)."""
    text = clean_text(raw)
    m = _NUM_UNIT.search(text)
    if not m:
        return None, None
    num = float(m.group(1).replace(",", ""))
    unit = m.group(2)
    return num, (_UNIT_WORDS.get(unit.lower(), unit) if unit else None)


def spec_field_key(field: str, group: str | None = None) -> str:
    """Stable key for a spec field, ignoring unit annotations in labels."""
    f = re.sub(r"\([^)]*\)", " ", field)  # drop '(kW @ rpm)' style unit hints
    f = re.sub(r"[^a-z0-9]+", "_", f.lower()).strip("_")
    return f


def normalise_spec_text(value: str) -> str:
    """Comparison form of a spec value: whitespace/case-insensitive, unified punctuation."""
    v = clean_text(value).lower()
    v = v.replace("×", "x").replace("–", "-").replace("—", "-")
    v = re.sub(r"\s*([/@x:,])\s*", r"\1", v)
    v = re.sub(r"(\d),(\d{3})", r"\1\2", v)
    v = re.sub(r"(\d)\s+(?=[a-z%°ºº])", r"\1", v)  # "810 mm" == "810mm"
    return v


SPEC_CATEGORY_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("engine_performance", re.compile(
        r"engine|displacement|capacity|power|torque|bore|stroke|compression|cylinder|valve|fuel ?(system|injection)|"
        r"carburation|exhaust|emission|co2|top speed|consumption|mpg|transmission|gearbox|clutch|final drive|"
        r"motor|battery capacity|range|charging|lubrication|cooling|ignition|starter", re.I)),
    ("chassis_suspension", re.compile(
        r"frame|chassis|suspension|fork|shock|swingarm|wheelbase|rake|trail|caster|seat height|ground clearance|"
        r"weight|kerb|wet|dry|dimension|length|width|height|tank|brake|wheel|tyre|tire|rim", re.I)),
    ("electronics_technology", re.compile(
        r"abs|traction|riding mode|ride mode|cornering|imu|tft|display|instrument|connectivity|bluetooth|app|"
        r"cruise|quickshift|shifter|keyless|light|led|headlight|electronic|usb|sensor|navigation|roadsync|"
        r"wheelie|launch|slide|engine brake", re.I)),
    ("equipment", re.compile(r"equipment|accessor|luggage|heated|screen|windscreen|stand|seat type|feature", re.I)),
]


def categorise_spec_field(field: str, group: str | None = None) -> str:
    """Map a spec field (and its group heading) to a finding category. Field name wins over group."""
    for category, rx in SPEC_CATEGORY_RULES:
        if rx.search(field):
            return category
    if group:
        for category, rx in SPEC_CATEGORY_RULES:
            if rx.search(group):
                return category
    return "spec_update"
