"""Shared test fixtures.

Network access is never used by the default test run: adapters are exercised
through :class:`FixtureFetchSession`, which serves saved fixture files by URL.
Live tests (marked ``live``) are opt-in: ``pytest -m live``.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Callable

import pytest

from wmi.adapters.base import ScanContext, SourceInfo
from wmi.net.fetcher import FetchError, FetchResult

FIXTURES = Path(__file__).parent / "fixtures"


def fixture_bytes(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


class FixtureFetchSession:
    """Stands in for FetchSession: maps URL → fixture bytes (or callable)."""

    def __init__(self, routes: dict[str, bytes | str | Callable[[], bytes] | int]):
        self.routes = routes
        self.requests = 0
        self.bytes = 0
        self.log: list[str] = []
        self.results: list[FetchResult] = []
        self.allowed_domains: list[str] = []

    def note(self, message: str) -> None:
        self.log.append(message)

    def get(self, url: str, **kwargs) -> FetchResult:
        self.requests += 1
        route = self.routes.get(url)
        if route is None:
            self.log.append(f"GET {url} → 404 (no fixture)")
            raise FetchError("http", "HTTP 404", url=url, status_code=404)
        if isinstance(route, int):
            raise FetchError("http", f"HTTP {route}", url=url, status_code=route)
        body = route() if callable(route) else route
        if isinstance(body, str):
            body = body.encode("utf-8")
        if kwargs.get("etag") == "fixture-etag":
            res = FetchResult(url, url, 304, {}, b"", None, True)
        else:
            res = FetchResult(url, url, 200, {"content-type": "text/html; charset=utf-8", "etag": "fixture-etag"},
                              body, "utf-8")
        self.bytes += len(body)
        self.results.append(res)
        self.log.append(f"GET {url} → {res.status_code}")
        return res


def make_ctx(url: str, routes: dict, *, adapter: str = "page_text", source_type: str = "page",
             config: dict | None = None, market: str = "GB", known: set[str] | None = None,
             manufacturer: str = "honda") -> ScanContext:
    info = SourceInfo(id=1, name="test", url=url, market=market, source_type=source_type, adapter=adapter,
                      config=config or {}, manufacturer_slug=manufacturer, manufacturer_name=manufacturer.title(),
                      allowed_domains=["example.com"])
    return ScanContext(source=info, fetch=FixtureFetchSession(routes), known_item_keys=known or set())


@pytest.fixture()
def temp_db(tmp_path, monkeypatch):
    """A migrated, seeded SQLite database in a temp directory."""
    from wmi import db as dbmod
    from wmi.config import reset_settings_cache

    monkeypatch.setenv("WMI_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("WMI_SCHEDULER_ENABLED", "false")
    reset_settings_cache()
    url = f"sqlite:///{(tmp_path / 'test.db').as_posix()}"
    dbmod.init_engine(url=url)
    dbmod.run_migrations(url)
    from wmi.seed import seed_database

    with dbmod.session_scope() as s:
        seed_database(s)
    yield url
    dbmod.get_engine().dispose()
    reset_settings_cache()


def pytest_collection_modifyitems(config, items):
    if config.getoption("-m"):
        return
    skip_live = pytest.mark.skip(reason="live network test; run with -m live")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip_live)


class FixtureFetcher:
    """Stands in for the shared Fetcher inside the real scanner (no network)."""

    def __init__(self, routes: dict):
        self.routes = routes
        self.calls: list[tuple[str, dict]] = []

    def get(self, url: str, *, allowed_domains=None, **kwargs) -> FetchResult:
        self.calls.append((url, kwargs))
        route = self.routes.get(url)
        if route is None:
            raise FetchError("http", "HTTP 404", url=url, status_code=404)
        if isinstance(route, FetchError):
            raise route
        if isinstance(route, int):
            raise FetchError("http", f"HTTP {route}", url=url, status_code=route)
        body = route() if callable(route) else route
        if isinstance(body, str):
            body = body.encode("utf-8")
        return FetchResult(url, url, 200, {"content-type": "text/html; charset=utf-8"}, body, "utf-8")
