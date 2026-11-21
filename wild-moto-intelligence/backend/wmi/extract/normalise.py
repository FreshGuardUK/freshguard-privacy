"""Content normalisation: turn noisy HTML into stable, comparable text.

Removes scripts, styles, tracking, navigation chrome and cookie/consent banners,
collapses whitespace and strips volatile tokens (clock times, copyright years)
so that cosmetic page changes do not register as content changes.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from typing import Any, Iterable
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from bs4 import BeautifulSoup, Comment

# Elements that never carry editorial content.
NOISE_TAGS = ("script", "style", "noscript", "template", "svg", "iframe", "canvas", "video", "audio", "link", "meta")
CHROME_TAGS = ("nav", "header", "footer", "form", "button")
NOISE_ATTR_RE = re.compile(
    r"(cookie|consent|onetrust|gdpr|didomi|truste|cmp-|cc-banner|newsletter-signup|"
    r"skip-link|breadcrumb|social-share|share-bar|chat-widget|advert|ad-slot|gpt-ad)",
    re.I,
)

DEFAULT_VOLATILE_PATTERNS = [
    r"\b\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?\b",  # ISO timestamps
    r"\b\d{1,2}:\d{2}:\d{2}\b",  # clock times with seconds
    r"©\s*\d{4}(\s*[-–]\s*\d{4})?",  # copyright years
]

TRACKING_PARAMS_RE = re.compile(r"^(utm_[a-z]+|gclid|fbclid|mc_cid|mc_eid|_ga|msclkid|icid|cmpid)$", re.I)


def clean_text(text: str | None) -> str:
    if not text:
        return ""
    text = unicodedata.normalize("NFKC", text)
    text = text.replace(" ", " ").replace("​", "")
    return re.sub(r"\s+", " ", text).strip()


def soup_of(html: str | bytes) -> BeautifulSoup:
    return BeautifulSoup(html, "lxml")


def strip_noise(soup: BeautifulSoup, *, keep_chrome: bool = False, extra_selectors: Iterable[str] = ()) -> BeautifulSoup:
    for c in soup.find_all(string=lambda s: isinstance(s, Comment)):
        c.extract()
    for tag in soup.find_all(NOISE_TAGS):
        tag.decompose()
    if not keep_chrome:
        for tag in soup.find_all(CHROME_TAGS):
            tag.decompose()
    for tag in list(soup.find_all(True)):
        if getattr(tag, "decomposed", False):
            continue
        attrs = getattr(tag, "attrs", None)
        if not attrs:
            continue
        ident = " ".join([str(attrs.get("id", "")), " ".join(attrs.get("class", []) or [])])
        if ident.strip() and NOISE_ATTR_RE.search(ident):
            tag.decompose()
    for sel in extra_selectors:
        for tag in soup.select(sel):
            tag.decompose()
    return soup


def remove_volatile(text: str, patterns: Iterable[str] | None = None) -> str:
    for pat in list(DEFAULT_VOLATILE_PATTERNS) + list(patterns or []):
        text = re.sub(pat, " ", text)
    return clean_text(text)


def html_to_text(
    html: str | bytes,
    *,
    scope: str | None = None,
    remove_selectors: Iterable[str] = (),
    volatile_patterns: Iterable[str] | None = None,
    keep_chrome: bool = False,
) -> str:
    """Normalised visible text of a page (or of the element matched by ``scope``)."""
    soup = soup_of(html)
    root = soup
    if scope:
        found = soup.select_one(scope)
        if found is not None:
            root = found
    strip_noise(root, keep_chrome=keep_chrome, extra_selectors=remove_selectors)
    # Join block-level text with newlines so diffs stay readable.
    lines = (remove_volatile(clean_text(s), volatile_patterns) for s in root.get_text("\n").split("\n"))
    return "\n".join(line for line in lines if line)


def canonical_url(url: str, *, strip_query: bool = False, base: str | None = None) -> str:
    """Absolute URL without fragment and tracking parameters (or without any query)."""
    from urllib.parse import urljoin

    if base:
        url = urljoin(base, url)
    p = urlsplit(url.strip())
    query = "" if strip_query else urlencode(
        [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if not TRACKING_PARAMS_RE.match(k)]
    )
    return urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path or "/", query, ""))


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def stable_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)


def slugify(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    return text or "item"


def normalise_name(text: str) -> str:
    """Name key for matching models across sources: case/punctuation/accents insensitive."""
    return slugify(text).replace("-", "")
