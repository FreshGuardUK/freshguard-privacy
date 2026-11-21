# Test fixtures

Captured from the official manufacturer websites on **2026-11-21** and trimmed
for size (scripts, styles, SVGs, `srcset` attributes and site navigation
removed; sitemaps reduced to a subset of their real entries). Markup structure
and content values are unchanged, so parser tests exercise real-world layouts.

| File | Source |
|---|---|
| honda_range.html | https://www.honda.co.uk/motorcycles/range.html (model cards live in the site-wide "Range" navigation panel, kept intact) |
| honda_cbr650r_specs.html | https://www.honda.co.uk/motorcycles/range/super-sport/cbr650r/specifications-and-price.html |
| honda_coming_soon.html | https://www.honda.co.uk/motorcycles/range/coming-soon.html |
| hondanews_rss.xml | https://hondanews.eu/gb/en/motorcycles/rss/pressreleases/feed.rss |
| yamaha_gb_sitemap.xml | subset of https://www.yamaha-motor.eu/gb/en.sitemap.xml |
| yamaha_moto_sitemap.xml | https://www.yamaha-motor.eu/gb/en.sitemap.motorcycles-sitemap.xml |
| yamaha_pdp.model.json | top-level fields of https://www.yamaha-motor.eu/gb/en/motorcycles/adventure/pdp/t-n-r-700-low.model.json |
| yamaha_hd_slug.json | product data URL advertised by the page model above |
| yamaha_article.model.json | https://www.yamaha-motor.eu/gb/en/news/2026/iconic-by-design-the-2027-xsr900.model.json |
| triumph_sitemap.xml | subset of https://www.triumphmotorcycles.co.uk/sitemap.xml |
| triumph_trident660.html | https://www.triumphmotorcycles.co.uk/motorcycles/roadsters/trident/trident-660 (embedded data trimmed to windows around `colorName`) |
| triumph_rss.xml | https://www.triumphmotorcycles.co.uk/for-the-ride/news/rss-news-feed (empty feed) |

Change-detection tests derive *modified* versions of these files in code
(e.g. altering a price or adding a model card) so the changes are explicit.
