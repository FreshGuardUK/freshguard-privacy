"""Deterministic model-year detection with explicit evidence.

Recognised forms:

* ``27YM`` / ``MY27`` / ``MY2027`` — manufacturer model-year codes (any text);
* ``2027-XTZ700`` style SKU prefixes;
* asset paths and URLs (``kind`` = url/asset/sku): ``_2027``, ``-2027``, ``/2027/``;
* headlines/titles/headings: a year counts as a *model year* only when it
  directly qualifies a model, range or manufacturer — "The 2027 XSR900",
  "2027 Honda Motorcycles", "2027 SH Scooter Range". A year elsewhere in a
  headline ("debut at EICMA 2026", "2024 BSB season") is an event date, not a
  model year, and is ignored.

Only years within a plausible window (2000 … current year + 3) are accepted.
Returns ``(year, evidence)`` or ``(None, None)``.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone

_YM = re.compile(r"\b(\d{2})\s?YM\b", re.I)
_MY = re.compile(r"\bMY\s?(\d{4}|\d{2})\b", re.I)
_SKU = re.compile(r"\b(20\d{2})-[A-Z0-9]{3,}")
_PATH = re.compile(r"(?:^|[_/\-.])(20\d{2})(?=[_/\-.]|$)")

MANUFACTURER_WORDS = (
    r"honda|yamaha|kawasaki|suzuki|bmw|triumph|ducati|aprilia|moto\s?guzzi|royal\s?enfield|ktm|husqvarna|"
    r"vespa|piaggio|indian|harley(?:-davidson)?|bsa|cfmoto|voge|benelli|zero|mv\s?agusta|montesa"
)
_EVENT_BEFORE = re.compile(
    r"(eicma|intermot|show|season|championship|bsb|wsbk|superbike|motogp|mxgp|tt|festival|conference|"
    r"awards?|winners?|round|race|rally|calendar|summer|winter|spring|autumn|since|in|at|of|from|until|by)\s*$",
    re.I,
)
_HEADLINE_RULES: list[tuple[re.Pattern[str], str]] = [
    # "2027 XSR900", "2027 MT-09", "2027 CRF450R"
    (re.compile(r"\b(20\d{2})\s+(?=[A-Za-z]*\d)[A-Za-z][\w-]*", re.I), "year qualifying model name"),
    # "2027 Honda Motorcycles"
    (re.compile(rf"\b(20\d{{2}})\s+(?:{MANUFACTURER_WORDS})\b", re.I), "year qualifying manufacturer"),
    # "2027 range", "2027 SH Scooter Range", "2027 Touring Models", "Yamaha 2027 motorcycles"
    (re.compile(r"\b(20\d{2})\s+(?:[\w&-]+\s+){0,3}?(?:range|line-?up|models?|motorcycles?|bikes?|scooters?|collection)\b", re.I),
     "year qualifying range"),
    # "the new 2027 Ténéré" — year preceded by 'new'/'all-new'
    (re.compile(r"\b(?:all-new|new)\s+(20\d{2})\b", re.I), "year after 'new'"),
]


def _plausible(year: int, now: datetime | None = None) -> bool:
    now = now or datetime.now(timezone.utc)
    return 2000 <= year <= now.year + 3


def _expand(two_or_four: str) -> int:
    v = int(two_or_four)
    return v + 2000 if v < 100 else v


def detect_model_year(text: str | None, *, kind: str = "text", now: datetime | None = None) -> tuple[int | None, str | None]:
    """Detect a model year in ``text``. ``kind`` labels the evidence (title/url/asset/sku/...)."""
    if not text:
        return None, None
    for regex in (_YM, _MY):
        m = regex.search(text)
        if m:
            y = _expand(m.group(1))
            if _plausible(y, now):
                return y, f"model-year code '{m.group(0).strip()}' in {kind}"
    m = _SKU.search(text)
    if m and _plausible(int(m.group(1)), now):
        return int(m.group(1)), f"SKU prefix '{m.group(0)}' in {kind}"
    if kind in ("url", "asset", "sku"):
        years = [int(y) for y in _PATH.findall(text) if _plausible(int(y), now)]
        if years:
            y = max(years)
            return y, f"year '{y}' in {kind} path"
        return None, None
    for regex, label in _HEADLINE_RULES:
        for m in regex.finditer(text):
            year = int(m.group(1))
            if not _plausible(year, now):
                continue
            if _EVENT_BEFORE.search(text[: m.start(1)].rstrip()) and label != "year after 'new'":
                continue
            return year, f"{label}: '{m.group(0).strip()}' in {kind}"
    return None, None
