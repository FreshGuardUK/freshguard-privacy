"""Live smoke tests against the real manufacturer websites (opt-in).

Run with:  pytest -m live

These make real, rate-limited requests and verify that each seeded source can
still be fetched and extracted. They are excluded from the default run so the
normal test suite is deterministic and works offline.
"""

from __future__ import annotations

import json

import pytest

from wmi.adapters import get_adapter
from wmi.adapters.base import ScanContext, SourceInfo
from wmi.net.fetcher import FetchSession, get_shared_fetcher
from wmi.seed import load_seed

SOURCES = [(m["slug"], m["allowed_domains"], s) for m in load_seed()["manufacturers"] for s in m.get("sources", [])]


@pytest.mark.live
@pytest.mark.parametrize("slug,domains,src", SOURCES, ids=[s["name"] for _, _, s in SOURCES])
def test_live_source_extracts(slug, domains, src):
    info = SourceInfo(0, src["name"], src["url"], src.get("market", "GB"), src["source_type"], src["adapter"],
                      src.get("config", {}), slug, slug.title(), domains)
    adapter = get_adapter(src["adapter"])
    result = adapter.collect(ScanContext(source=info, fetch=FetchSession(get_shared_fetcher(), domains)))
    if adapter.expects_items:
        assert result.items, f"No items extracted from {src['url']}"
    print(json.dumps({"source": src["name"], "items": len(result.items), "meta": result.meta}, default=str))
