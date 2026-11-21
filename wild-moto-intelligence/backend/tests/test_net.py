"""Collection layer: SSRF guard, robots.txt (RFC 9309), rate limiting and the fetcher."""

from __future__ import annotations

import gzip

import httpx
import pytest
import respx

from wmi.config import Settings
from wmi.net.fetcher import Fetcher, FetchError, FetchSession
from wmi.net.ratelimit import HostRateLimiter
from wmi.net.robots import RobotsCache, RobotsRules
from wmi.net.url_guard import UrlNotAllowed, host_in_domains, validate_url

HONDA = ["honda.co.uk", "hondanews.eu"]


def public(_host, _port):
    return ["151.101.0.1"]


# ---------------------------------------------------------------------------
# URL guard / SSRF
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("url,reason", [
    ("ftp://www.honda.co.uk/", "http/https"),
    ("file:///etc/passwd", "http/https"),
    ("https://user:pw@www.honda.co.uk/", "credentials"),
    ("https://www.honda.co.uk:8443/", "port"),
    ("http://127.0.0.1/", "IP-address"),
    ("http://[::1]/", "IP-address"),
    ("https://evil.example.com/", "outside the allowed domains"),
    ("https://honda.co.uk.evil.com/", "outside the allowed domains"),
    ("https://nothonda.co.uk/", "outside the allowed domains"),
    ("", "empty"),
])
def test_guard_rejects(url, reason):
    with pytest.raises(UrlNotAllowed, match=reason):
        validate_url(url, HONDA, resolver=public)


def test_guard_accepts_and_normalises():
    assert validate_url("HTTPS://WWW.Honda.co.uk/motorcycles.html#top", HONDA, resolver=public) == \
        "https://www.honda.co.uk/motorcycles.html"
    assert validate_url("https://hondanews.eu", HONDA, resolver=public) == "https://hondanews.eu/"


@pytest.mark.parametrize("addr", ["127.0.0.1", "10.1.2.3", "192.168.0.10", "169.254.169.254", "::1", "fd00::1", "0.0.0.0"])
def test_guard_blocks_names_resolving_to_private_addresses(addr):
    with pytest.raises(UrlNotAllowed, match="non-public"):
        validate_url("https://www.honda.co.uk/", HONDA, resolver=lambda h, p: [addr])


def test_guard_unresolvable_name_still_enforces_allow_list():
    def fail(h, p):
        raise OSError("no dns")
    assert validate_url("https://www.honda.co.uk/", HONDA, resolver=fail)
    with pytest.raises(UrlNotAllowed):
        validate_url("https://evil.example.com/", HONDA, resolver=fail)


def test_guard_requires_allow_list():
    with pytest.raises(UrlNotAllowed, match="No allowed domains"):
        validate_url("https://www.honda.co.uk/", [], resolver=public)


def test_host_in_domains_subdomains():
    assert host_in_domains("hyperdrive.yamaha-motor.eu", ["yamaha-motor.eu"])
    assert not host_in_domains("yamaha-motor.eu.attacker.net", ["yamaha-motor.eu"])


# ---------------------------------------------------------------------------
# robots.txt
# ---------------------------------------------------------------------------

HONDANEWS_ROBOTS = """User-agent: AhrefsBot
User-agent: MJ12bot
Disallow: /

User-agent: CCBot
User-agent: ClaudeBot
Disallow: /

User-agent: *
Disallow: /*/*/account/*
Disallow: /*/*/search/
Disallow: /Scripts/
Crawl-delay: 2
"""

UA = "WildMotoIntelligence/0.1 (manufacturer content monitor)"


def test_robots_real_hondanews_rules():
    r = RobotsRules.parse(HONDANEWS_ROBOTS)
    assert r.can_fetch("https://hondanews.eu/gb/en/motorcycles/rss/pressreleases/feed.rss", UA)
    assert not r.can_fetch("https://hondanews.eu/Scripts/app.js", UA)
    assert not r.can_fetch("https://hondanews.eu/gb/en/search/?q=x", UA)
    assert r.crawl_delay(UA) == 2.0
    assert not r.can_fetch("https://hondanews.eu/gb/en/motorcycles", "ClaudeBot/1.0")


def test_robots_wildcards_and_longest_match():
    r = RobotsRules.parse("User-agent: *\nDisallow: */search.html?*\nDisallow: /private\nAllow: /private/ok$\n")
    assert not r.can_fetch("https://x.co.uk/a/search.html?q=1", UA)
    assert r.can_fetch("https://x.co.uk/a/search.html", UA)
    assert not r.can_fetch("https://x.co.uk/private/secret", UA)
    assert r.can_fetch("https://x.co.uk/private/ok", UA)
    assert not r.can_fetch("https://x.co.uk/private/ok/more", UA)


@pytest.mark.parametrize("status,allowed", [(200, True), (404, True), (403, True), (401, True), (500, False), (None, False)])
def test_robots_status_semantics_rfc9309(status, allowed):
    body = "User-agent: *\nDisallow:\n" if status == 200 else ""
    cache = RobotsCache(lambda url: (status, body))
    assert cache.check("https://example.co.uk/page", UA).allowed is allowed


def test_robots_cached_and_unreachable_retried_sooner():
    calls = []
    now = [0.0]
    cache = RobotsCache(lambda url: (calls.append(url) or (503, "")), ttl_seconds=3600,
                        unreachable_ttl_seconds=60, clock=lambda: now[0])
    cache.check("https://a.co.uk/x", UA)
    cache.check("https://a.co.uk/y", UA)
    assert len(calls) == 1
    now[0] = 61
    cache.check("https://a.co.uk/z", UA)
    assert len(calls) == 2


# ---------------------------------------------------------------------------
# Rate limiting
# ---------------------------------------------------------------------------


class FakeClock:
    def __init__(self):
        self.t = 100.0
        self.sleeps: list[float] = []

    def now(self):
        return self.t

    def sleep(self, s):
        self.sleeps.append(s)
        self.t += s


def test_rate_limiter_spaces_same_host_requests():
    c = FakeClock()
    rl = HostRateLimiter(3.0, clock=c.now, sleep=c.sleep)
    assert rl.acquire("www.honda.co.uk") == 0
    assert rl.acquire("www.honda.co.uk") == pytest.approx(3.0)
    assert rl.acquire("www.honda.co.uk", min_interval=5.0) == pytest.approx(3.0)
    assert rl.acquire("www.honda.co.uk") == pytest.approx(5.0)  # previous slot reserved 5 s


def test_rate_limiter_hosts_independent():
    c = FakeClock()
    rl = HostRateLimiter(3.0, clock=c.now, sleep=c.sleep)
    rl.acquire("a.co.uk")
    assert rl.acquire("b.co.uk") == 0


# ---------------------------------------------------------------------------
# Fetcher (respx-mocked transport; no real network)
# ---------------------------------------------------------------------------


@pytest.fixture()
def fetcher():
    settings = Settings(max_retries=2, retry_backoff_base_seconds=0.01, default_min_interval_seconds=0)
    sleeps: list[float] = []
    f = Fetcher(settings, client=httpx.Client(follow_redirects=False), resolver=public, sleep=sleeps.append,
                limiter=HostRateLimiter(0, sleep=lambda s: None))
    f.sleeps = sleeps  # type: ignore[attr-defined]
    yield f
    f.close()


ROBOTS_OK = httpx.Response(404)


@respx.mock
def test_fetch_gzip_body_decoded_once(fetcher):
    """Regression: a gzip response used to be decompressed twice (DecodingError on real sites)."""
    html = "<html><body>£8,799</body></html>".encode()
    respx.get("https://www.honda.co.uk/robots.txt").mock(return_value=ROBOTS_OK)
    respx.get("https://www.honda.co.uk/range.html").mock(return_value=httpx.Response(
        200, content=gzip.compress(html), headers={"Content-Encoding": "gzip", "Content-Type": "text/html; charset=utf-8"}))
    res = fetcher.get("https://www.honda.co.uk/range.html", allowed_domains=HONDA)
    assert res.content == html
    assert "£8,799" in res.text


@respx.mock
def test_fetch_retries_503_then_succeeds(fetcher):
    respx.get("https://www.honda.co.uk/robots.txt").mock(return_value=ROBOTS_OK)
    route = respx.get("https://www.honda.co.uk/x").mock(side_effect=[
        httpx.Response(503, headers={"Retry-After": "1"}), httpx.Response(200, text="ok")])
    res = fetcher.get("https://www.honda.co.uk/x", allowed_domains=HONDA)
    assert res.text == "ok" and res.attempts == 2 and route.call_count == 2
    assert fetcher.sleeps and fetcher.sleeps[0] >= 1.0  # honoured Retry-After


@respx.mock
def test_fetch_gives_up_after_retry_limit(fetcher):
    respx.get("https://www.honda.co.uk/robots.txt").mock(return_value=ROBOTS_OK)
    route = respx.get("https://www.honda.co.uk/x").mock(return_value=httpx.Response(502))
    with pytest.raises(FetchError) as ei:
        fetcher.get("https://www.honda.co.uk/x", allowed_domains=HONDA)
    assert ei.value.status_code == 502 and route.call_count == 3  # 1 + max_retries(2)


@respx.mock
def test_fetch_does_not_retry_404(fetcher):
    respx.get("https://www.honda.co.uk/robots.txt").mock(return_value=ROBOTS_OK)
    route = respx.get("https://www.honda.co.uk/gone").mock(return_value=httpx.Response(404))
    with pytest.raises(FetchError):
        fetcher.get("https://www.honda.co.uk/gone", allowed_domains=HONDA)
    assert route.call_count == 1


@respx.mock
def test_fetch_network_error_retried_then_reported(fetcher):
    respx.get("https://www.honda.co.uk/robots.txt").mock(return_value=ROBOTS_OK)
    respx.get("https://www.honda.co.uk/x").mock(side_effect=httpx.ConnectError("boom"))
    with pytest.raises(FetchError) as ei:
        fetcher.get("https://www.honda.co.uk/x", allowed_domains=HONDA)
    assert ei.value.kind == "network"


@respx.mock
def test_fetch_redirect_to_foreign_host_blocked(fetcher):
    respx.get("https://www.honda.co.uk/robots.txt").mock(return_value=ROBOTS_OK)
    respx.get("https://www.honda.co.uk/r").mock(return_value=httpx.Response(302, headers={"Location": "https://evil.example.com/"}))
    with pytest.raises(FetchError) as ei:
        fetcher.get("https://www.honda.co.uk/r", allowed_domains=HONDA)
    assert ei.value.kind == "guard"


@respx.mock
def test_fetch_follows_allowed_redirect(fetcher):
    respx.get("https://www.honda.co.uk/robots.txt").mock(return_value=ROBOTS_OK)
    respx.get("https://www.honda.co.uk/old").mock(return_value=httpx.Response(301, headers={"Location": "/new"}))
    respx.get("https://www.honda.co.uk/new").mock(return_value=httpx.Response(200, text="new"))
    res = fetcher.get("https://www.honda.co.uk/old", allowed_domains=HONDA)
    assert res.final_url == "https://www.honda.co.uk/new" and res.redirects == ["https://www.honda.co.uk/new"]


@respx.mock
def test_fetch_respects_robots_disallow(fetcher):
    respx.get("https://hondanews.eu/robots.txt").mock(return_value=httpx.Response(200, text=HONDANEWS_ROBOTS))
    page = respx.get("https://hondanews.eu/Scripts/x.js").mock(return_value=httpx.Response(200))
    with pytest.raises(FetchError) as ei:
        fetcher.get("https://hondanews.eu/Scripts/x.js", allowed_domains=HONDA)
    assert ei.value.kind == "robots" and not page.called


@respx.mock
def test_fetch_conditional_304(fetcher):
    respx.get("https://www.honda.co.uk/robots.txt").mock(return_value=ROBOTS_OK)
    route = respx.get("https://www.honda.co.uk/x").mock(return_value=httpx.Response(304))
    res = fetcher.get("https://www.honda.co.uk/x", allowed_domains=HONDA, etag='"abc"')
    assert res.not_modified
    assert route.calls[0].request.headers["If-None-Match"] == '"abc"'


@respx.mock
def test_fetch_falls_back_when_server_rejects_conditional(fetcher):
    """Verified behaviour of triumphmotorcycles.co.uk: HTTP 500 on If-Modified-Since."""
    respx.get("https://www.honda.co.uk/robots.txt").mock(return_value=ROBOTS_OK)

    def handler(request):
        if "If-Modified-Since" in request.headers:
            return httpx.Response(500)
        return httpx.Response(200, text="full page")

    route = respx.get("https://www.honda.co.uk/x").mock(side_effect=handler)
    res = fetcher.get("https://www.honda.co.uk/x", allowed_domains=HONDA, last_modified="Sat, 21 Nov 2026 22:38:06 GMT")
    assert res.text == "full page" and res.conditional_rejected
    assert route.call_count == 2  # one failed conditional attempt (no retries), one plain request


@respx.mock
def test_fetch_size_limit(fetcher):
    fetcher.settings.max_response_bytes = 100
    respx.get("https://www.honda.co.uk/robots.txt").mock(return_value=ROBOTS_OK)
    respx.get("https://www.honda.co.uk/big").mock(return_value=httpx.Response(200, content=b"x" * 500))
    with pytest.raises(FetchError) as ei:
        fetcher.get("https://www.honda.co.uk/big", allowed_domains=HONDA)
    assert ei.value.kind == "too_large"


@respx.mock
def test_fetch_session_counts_and_logs(fetcher):
    respx.get("https://www.honda.co.uk/robots.txt").mock(return_value=ROBOTS_OK)
    respx.get("https://www.honda.co.uk/x").mock(return_value=httpx.Response(200, content=b"12345"))
    s = FetchSession(fetcher, HONDA)
    s.get("https://www.honda.co.uk/x")
    assert s.requests == 1 and s.bytes == 5 and "200, 5 bytes" in s.log[0]
