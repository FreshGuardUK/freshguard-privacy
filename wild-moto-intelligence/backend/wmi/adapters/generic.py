"""Generic, configuration-driven adapters usable for any manufacturer."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

from bs4 import NavigableString, Tag

from wmi.adapters.base import Adapter, AdapterError, AdapterResult, ExtractedItem, ScanContext
from wmi.extract.modelyear import detect_model_year
from wmi.extract.normalise import canonical_url, clean_text, html_to_text, slugify, soup_of, strip_noise
from wmi.extract.parsers import ParseError, parse_feed, parse_iso_datetime, parse_sitemap
from wmi.net.fetcher import FetchError


def _title_from_slug(url: str) -> str:
    path = urlsplit(url).path.rstrip("/")
    seg = path.rsplit("/", 1)[-1] or path
    seg = re.sub(r"\.(html?|aspx|php)$", "", seg)
    seg = re.sub(r"-\d{4}-\d{2}-\d{2}$", "", seg)  # trailing publication date
    words = re.sub(r"[-_]+", " ", seg).strip()
    return (words[:1].upper() + words[1:]) if words else url


class PageTextAdapter(Adapter):
    key = "page_text"
    label = "Page text monitor"
    description = (
        "Monitors the normalised visible text of a page (scripts, navigation, cookie banners and "
        "volatile timestamps removed). Raises a content-update finding when the text changes."
    )
    default_source_type = "page"
    expects_items = False
    version_on = "text"
    text_findings = True
    config_help = {
        "scope": "Optional CSS selector limiting monitoring to part of the page (e.g. 'main').",
        "remove_selectors": "List of CSS selectors to ignore (e.g. rotating banners).",
        "volatile_patterns": "List of regular expressions whose matches are ignored.",
    }

    def collect(self, ctx: ScanContext) -> AdapterResult:
        res = ctx.get(ctx.source.url, conditional=True)
        text = html_to_text(
            res.text,
            scope=ctx.config.get("scope"),
            remove_selectors=ctx.config.get("remove_selectors", []),
            volatile_patterns=ctx.config.get("volatile_patterns"),
        )
        if not text:
            raise AdapterError("Page contained no readable text after normalisation (JavaScript-only page?)")
        title = soup_of(res.text).title
        return AdapterResult(items=[], text=text, documents=[res],
                             meta={"page_title": clean_text(title.get_text()) if title else None})


class GenericRssAdapter(Adapter):
    key = "generic_rss"
    label = "RSS / Atom feed"
    description = "Reads an official RSS or Atom feed. Each entry becomes an item; new entries raise findings."
    default_source_type = "press_releases"
    expects_items = False  # an official feed may legitimately be empty
    config_help = {"strip_query_params": "true to drop all query parameters from entry links (tracking parameters are always removed)."}

    def collect(self, ctx: ScanContext) -> AdapterResult:
        res = ctx.get(ctx.source.url, conditional=True,
                      accept="application/rss+xml,application/atom+xml,application/xml;q=0.9,*/*;q=0.5")
        try:
            feed_title, entries = parse_feed(res.content)
        except ParseError as exc:
            raise AdapterError(str(exc)) from exc
        item_type = "press_release" if ctx.source.source_type == "press_releases" else "article"
        strip = bool(ctx.config.get("strip_query_params"))
        items: list[ExtractedItem] = []
        seen: set[str] = set()
        for e in entries:
            link = canonical_url(e.link, strip_query=strip) if e.link else None
            key = link or (e.guid or "") or slugify(e.title)
            if not key or key in seen:
                continue
            seen.add(key)
            year, evidence = detect_model_year(e.title, kind="title")
            items.append(ExtractedItem(
                key=key, item_type=item_type, title=e.title or "(untitled)", url=link,
                model_year=year, model_year_evidence=evidence, published_at=e.published,
                data={"_summary": e.summary[:600]},
            ))
        lines = [f"{i.published_at:%Y-%m-%d} {i.title}" if i.published_at else i.title for i in items]
        return AdapterResult(items=items, text="\n".join(lines), documents=[res],
                             meta={"feed_title": feed_title, "entries": len(items)})


class GenericSitemapAdapter(Adapter):
    key = "generic_sitemap"
    label = "XML sitemap"
    description = (
        "Reads an XML sitemap (following sitemap indexes) and tracks matching URLs with their lastmod dates. "
        "New URLs raise findings; optionally lastmod changes too."
    )
    default_source_type = "sitemap"
    config_help = {
        "include_regex": "Only URLs matching this regex are tracked.",
        "exclude_regex": "URLs matching this regex are ignored.",
        "item_type": "'page' (default) or 'article'.",
        "new_item_category": "Finding category for new URLs: page_added (default) or press_release.",
        "model_page_regex": "URLs matching this regex are flagged as model pages.",
        "date_from_url_regex": "Regex with one group capturing a YYYY-MM-DD publication date from the URL.",
        "report_updates": "true to raise low-priority findings when a tracked URL's lastmod changes.",
        "enrich": "'aem_model_json' to fetch title/date of NEW URLs from the AEM page model (Yamaha).",
        "max_enrich_per_scan": "Upper bound on enrichment requests per scan (default 10).",
        "max_child_sitemaps": "Upper bound on child sitemaps followed from an index (default 20).",
    }

    def _entries(self, ctx: ScanContext) -> tuple[list, list]:
        res = ctx.get(ctx.source.url, conditional=True, accept="application/xml,text/xml;q=0.9,*/*;q=0.5")
        documents = [res]
        try:
            is_index, entries = parse_sitemap(res.content)
        except ParseError as exc:
            raise AdapterError(str(exc)) from exc
        if not is_index:
            return entries, documents
        child_rx = re.compile(ctx.config["child_include_regex"]) if ctx.config.get("child_include_regex") else None
        children = [e for e in entries if child_rx is None or child_rx.search(e.loc)]
        limit = int(ctx.config.get("max_child_sitemaps", 20))
        urls: list = []
        for child in children[:limit]:
            cres = ctx.get(child.loc, accept="application/xml,text/xml;q=0.9,*/*;q=0.5")
            documents.append(cres)
            try:
                _, sub = parse_sitemap(cres.content)
            except ParseError as exc:
                ctx.fetch.note(f"Skipped invalid child sitemap {child.loc}: {exc}")
                continue
            urls.extend(sub)
        if len(children) > limit:
            ctx.fetch.note(f"Sitemap index lists {len(children)} children; only the first {limit} were read.")
        return urls, documents

    def collect(self, ctx: ScanContext) -> AdapterResult:
        cfg = ctx.config
        entries, documents = self._entries(ctx)
        inc = re.compile(cfg["include_regex"]) if cfg.get("include_regex") else None
        exc = re.compile(cfg["exclude_regex"]) if cfg.get("exclude_regex") else None
        model_rx = re.compile(cfg["model_page_regex"]) if cfg.get("model_page_regex") else None
        date_rx = re.compile(cfg["date_from_url_regex"]) if cfg.get("date_from_url_regex") else None
        item_type = cfg.get("item_type", "page")

        items: dict[str, ExtractedItem] = {}
        for e in entries:
            url = canonical_url(e.loc)
            if inc and not inc.search(url):
                continue
            if exc and exc.search(url):
                continue
            if url in items:
                continue
            title = _title_from_slug(url)
            published = None
            if date_rx and (m := date_rx.search(url)):
                published = parse_iso_datetime(m.group(1))
            last_seg = urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1]
            if item_type == "article":
                year, evidence = detect_model_year(title, kind="title")
            else:
                year, evidence = detect_model_year(last_seg, kind="url")
            data: dict[str, Any] = {"lastmod": e.lastmod}
            if model_rx:
                data["_is_model_page"] = bool(model_rx.search(url))
            items[url] = ExtractedItem(key=url, item_type=item_type, title=title, url=url, model_year=year,
                                       model_year_evidence=evidence, published_at=published, data=data)

        if cfg.get("enrich") == "aem_model_json" and ctx.known_item_keys:
            self._enrich_aem(ctx, [i for k, i in items.items() if k not in ctx.known_item_keys], documents)

        ordered = sorted(items.values(), key=lambda i: i.key)
        text = "\n".join(f"{i.key} {i.data.get('lastmod') or ''}".strip() for i in ordered)
        return AdapterResult(items=ordered, text=text, documents=documents,
                             meta={"urls_in_sitemap": len(entries), "urls_tracked": len(ordered)})

    @staticmethod
    def _enrich_aem(ctx: ScanContext, new_items: list[ExtractedItem], documents: list) -> None:
        limit = int(ctx.config.get("max_enrich_per_scan", 10))
        for item in new_items[:limit]:
            model_url = item.key.rstrip("/") + ".model.json"
            try:
                res = ctx.get(model_url, accept="application/json")
                model = json.loads(res.content)
            except (FetchError, ValueError) as exc:
                ctx.fetch.note(f"Could not enrich {item.key}: {exc}")
                continue
            title = clean_text(model.get("title") if isinstance(model, dict) else None)
            if title:
                item.data["_page_title"] = title
                if item.model_year is None:
                    year, evidence = detect_model_year(title, kind="page title")
                    item.model_year, item.model_year_evidence = year, evidence
            published = _first_epoch_date(model)
            if published:
                item.published_at = published
        if len(new_items) > limit:
            ctx.fetch.note(f"{len(new_items) - limit} new URLs were not enriched (limit {limit} per scan).")


def _first_epoch_date(obj: Any) -> datetime | None:
    """Find the first plausible epoch-milliseconds 'date' field in an AEM page model."""
    stack = [obj]
    while stack:
        cur = stack.pop(0)
        if isinstance(cur, dict):
            val = cur.get("date")
            if isinstance(val, (int, float)) and 946684800000 <= val <= 4102444800000:
                return datetime.fromtimestamp(val / 1000, tz=timezone.utc)
            stack.extend(v for v in cur.values() if isinstance(v, (dict, list)))
        elif isinstance(cur, list):
            stack.extend(cur)
    return None


HEADING_TAGS = ("h1", "h2", "h3", "h4", "h5", "h6")


class HtmlSectionsAdapter(Adapter):
    key = "html_sections"
    label = "HTML heading sections"
    description = (
        "Splits a page into sections by heading (e.g. model teasers on a 'coming soon' page). "
        "Each heading is an item; new headings and changed section text raise findings."
    )
    default_source_type = "model_range"
    config_help = {
        "start_after": "Tag name or CSS selector; only headings after the first match are used (e.g. 'h1').",
        "heading_tags": "Heading tags that start a section (default ['h2','h3']).",
        "stop_regex": "Stop at the first heading whose text matches this regex.",
        "exclude_within": "CSS selectors whose content is ignored (e.g. embedded product grids).",
        "inherit_page_year": "true to apply a model year found in the page's first heading/title to all sections.",
        "section_category": "'model_announcement' to classify new sections as new models / model years.",
    }

    def collect(self, ctx: ScanContext) -> AdapterResult:
        cfg = ctx.config
        res = ctx.get(ctx.source.url, conditional=True)
        soup = soup_of(res.text)
        page_title = clean_text(soup.title.get_text()) if soup.title else ""
        for sel in cfg.get("exclude_within", []):
            for t in soup.select(sel):
                t.decompose()
        strip_noise(soup, keep_chrome=True)
        heading_tags = set(cfg.get("heading_tags", ["h2", "h3"]))
        start_after = cfg.get("start_after")
        stop_rx = re.compile(cfg["stop_regex"], re.I) if cfg.get("stop_regex") else None
        start_el = None
        if start_after:
            start_el = soup.find(start_after) if re.fullmatch(r"h[1-6]|[a-z]+", start_after) else soup.select_one(start_after)
            if start_el is None:
                raise AdapterError(f"Start marker '{start_after}' not found — page layout may have changed")
        page_heading = clean_text(start_el.get_text(" ")) if start_el is not None else page_title
        page_year, page_year_ev = detect_model_year(page_heading, kind="page heading")
        if page_year is None:
            page_year, page_year_ev = detect_model_year(page_title, kind="page title")
        inherit = bool(cfg.get("inherit_page_year"))

        sections: list[dict[str, Any]] = []
        current: dict[str, Any] | None = None
        started = start_el is None
        root = soup.body or soup
        for node in root.descendants:
            if not started:
                if node is start_el:
                    started = True
                continue
            if isinstance(node, Tag) and node.name in heading_tags:
                heading = clean_text(node.get_text(" "))
                if not heading:
                    continue
                if stop_rx and stop_rx.search(heading):
                    break
                link = node.find("a", href=True)
                current = {"heading": heading, "text": [], "link": link["href"] if link else None}
                sections.append(current)
            elif current is not None:
                if isinstance(node, Tag) and node.name == "a" and node.get("href") and not current["link"]:
                    current["link"] = node["href"]
                if isinstance(node, NavigableString):
                    if node.find_parent(HEADING_TAGS) is not None:
                        continue  # heading text itself, already captured
                    txt = clean_text(str(node))
                    if txt:
                        current["text"].append(txt)

        items: list[ExtractedItem] = []
        seen: set[str] = set()
        for sec in sections:
            key = slugify(sec["heading"])
            if key in seen:
                continue
            seen.add(key)
            body = clean_text(" ".join(sec["text"]))[:4000]
            year, evidence = detect_model_year(sec["heading"], kind="section heading")
            if year is None and inherit and page_year:
                year, evidence = page_year, page_year_ev
            url = canonical_url(sec["link"], base=res.final_url) if sec["link"] and not sec["link"].startswith(("#", "javascript:")) else None
            items.append(ExtractedItem(key=key, item_type="section", title=sec["heading"], url=url,
                                       model_name=sec["heading"], model_year=year, model_year_evidence=evidence,
                                       data={"text": body}))
        text = "\n".join(f"## {i.title}\n{i.data['text']}" for i in items)
        return AdapterResult(items=items, text=text, documents=[res],
                             meta={"page_title": page_title, "page_heading": page_heading, "page_model_year": page_year})
