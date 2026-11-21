# Manufacturer adapters

An **adapter** knows how to read one kind of official source. Each source in the
database names an adapter and gives it a JSON `config`. Most new sources need
**no code** — use a generic adapter with configuration.

## Available adapters

| Key | Use for | Expects items? | Versioned on |
|---|---|---|---|
| `generic_rss` | Official RSS/Atom feeds (press releases, news) | No (feeds can be empty) | items |
| `generic_sitemap` | XML sitemaps / sitemap indexes — new pages, news articles | Yes | items |
| `html_sections` | Pages structured as heading + text sections (e.g. “coming soon” teasers) | Yes | items |
| `page_text` | Any page where only “did the text change?” matters | No | text |
| `honda_uk_range` | honda.co.uk range (model cards in the site-wide “Range” panel) | Yes | items |
| `honda_uk_spec_page` | honda.co.uk `…/specifications-and-price.html` | Yes | items |
| `yamaha_product` | yamaha-motor.eu GB product page (`…/pdp/<slug>/`) | Yes | items |
| `triumph_model_page` | triumphmotorcycles.co.uk model pages | Yes | items |

“Expects items” means that an empty result is treated as a **failure** (probably a
site redesign) rather than “everything was removed”.

### `generic_sitemap` configuration

```json
{
  "include_regex": "^https://www\\.yamaha-motor\\.eu/gb/en/news/\\d{4}/",
  "exclude_regex": "/(test-ride|forms?)(/|$)",
  "item_type": "article",
  "new_item_category": "press_release",
  "model_page_regex": "/pdp/",
  "date_from_url_regex": "(\\d{4}-\\d{2}-\\d{2})$",
  "report_updates": false,
  "enrich": "aem_model_json",
  "max_enrich_per_scan": 15,
  "max_child_sitemaps": 20
}
```

### `html_sections` configuration

```json
{
  "start_after": "h1",
  "heading_tags": ["h3"],
  "stop_regex": "^(More From Honda|Useful Links)$",
  "exclude_within": [".hme-range__item", "nav", "header", "footer"],
  "inherit_page_year": true,
  "section_category": "model_announcement"
}
```

### `page_text` configuration

```json
{ "scope": "main", "remove_selectors": [".promo-carousel"], "volatile_patterns": ["Offer ends \\d+ days"] }
```

## Manufacturer notes (verified 21 Nov 2026)

**Honda.** The UK model list is rendered inside the site-wide “Range” navigation
panel present on every page; the adapter reads it from `range.html`. Model years
come from official product-image paths (`cbr1000rr-r_sp_2027`, `27YM_…`) and are
labelled *inferred* (medium confidence). Specification pages follow
`/motorcycles/range/<category>/<model>/specifications-and-price.html`. The UK news
page redirects to `justride.honda.co.uk` (not allow-listed); official press
releases come from the Honda UK Media Newsroom RSS on hondanews.eu, which sets
`Crawl-delay: 2` (honoured) and adds UTM parameters to links (stripped).

**Yamaha.** The GB site is an Adobe AEM single-page app: HTML pages are empty
shells. News is tracked through the official GB sitemap; new articles are
enriched from their AEM page model (`<url>.model.json`). Product data comes from
the `hyperdriveEndpoint` URL that each product page's model advertises — the
adapter follows only that advertised URL and never constructs API requests.
`hyperdrive.yamaha-motor.eu` answers robots.txt with 403, which under RFC 9309
means “no restrictions”.

**Triumph.** Model pages are server-rendered (Next.js) with specification
accordions (`h4` label + `p` value) and a “From £…” price. The server returns
HTTP 500 to requests carrying `If-Modified-Since`; the fetcher detects this,
re-fetches unconditionally and stops sending conditional headers for that URL.
The official RSS feed exists but was empty on 21 Nov 2026; news is also tracked
through the sitemap (article URLs end with the publication date).

## Adding a new manufacturer

1. **Manufacturer Monitor → Add manufacturer** (or open an existing one such as
   Kawasaki). Set its **allowed domains**, e.g. `kawasaki.co.uk` — requests can
   only go to these domains and their subdomains.
2. Find official sources yourself and check them in a browser: the UK model range,
   press-release pages, RSS feeds (look for `<link rel="alternate" type="application/rss+xml">`),
   and `robots.txt` → `Sitemap:` lines.
3. **Add source** with a generic adapter (RSS → `generic_rss`; sitemap →
   `generic_sitemap`; anything else → `page_text` to start).
4. Open the source and press **Test (dry run)**. It fetches and extracts without
   storing anything and shows the items found plus a request log.
5. When the result looks right, **Mark verified**, then **Scan now** to store the baseline.

## Writing a manufacturer-specific adapter

Write one when a range or spec page needs structured extraction:

1. Save a real copy of the page into `backend/tests/fixtures/` (trim scripts/styles).
2. Create `backend/wmi/adapters/<maker>.py`:

```python
from wmi.adapters.base import Adapter, AdapterError, AdapterResult, ExtractedItem, ScanContext
from wmi.extract.normalise import canonical_url, clean_text, soup_of
from wmi.extract.parsers import parse_gbp

class KawasakiUkRangeAdapter(Adapter):
    key = "kawasaki_uk_range"
    label = "Kawasaki UK range page"
    description = "Model cards from the Kawasaki UK range page."
    default_source_type = "model_range"

    def collect(self, ctx: ScanContext) -> AdapterResult:
        res = ctx.get(ctx.source.url, conditional=True)
        soup = soup_of(res.text)
        items = []
        for card in soup.select(".model-card"):           # selector from the real page
            name = clean_text(card.select_one(".name").get_text(" "))
            link = card.select_one("a[href]")
            price = clean_text(card.select_one(".price").get_text(" ")) if card.select_one(".price") else None
            items.append(ExtractedItem(
                key=name.lower(), item_type="model", title=name, model_name=name,
                url=canonical_url(link["href"], base=res.final_url) if link else None,
                data={"price_text": price, "price_gbp": parse_gbp(price)},
            ))
        return AdapterResult(items=items, text="\n".join(i.title for i in items), documents=[res])
```

3. Register it in `backend/wmi/adapters/registry.py`.
4. Add tests in `backend/tests/test_extraction.py` against the fixture, and a
   live check is automatic once the source is in `seed_data/manufacturers.json`.

Guidelines: `data` keys starting with `_` are informational and never trigger
changes; use `price_text`/`price_gbp`, `colours`, `specs`, `tags` names so the
classifier recognises them; raise `AdapterError` with a clear message when the
expected structure is missing.
