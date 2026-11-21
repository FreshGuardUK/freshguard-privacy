"""Polite, safe HTTP fetching.

Combines the SSRF guard, robots.txt policy, per-host rate limiting, retries with
exponential backoff, conditional requests (ETag / Last-Modified), manual
redirect validation and response size limits.

A single :class:`Fetcher` is shared process-wide (so rate limits and robots
caches are shared between concurrent scans). Each scan wraps it in a
:class:`FetchSession` that counts requests/bytes and records a human-readable log.
"""

from __future__ import annotations

import logging
import random
import threading
import time
from dataclasses import dataclass, field
from email.utils import parsedate_to_datetime
from typing import Callable, Iterable
from urllib.parse import urljoin, urlsplit

import httpx

from wmi.config import Settings, get_settings
from wmi.net.ratelimit import HostRateLimiter
from wmi.net.robots import RobotsCache
from wmi.net.url_guard import Resolver, UrlNotAllowed, default_resolver, validate_url

log = logging.getLogger(__name__)

RETRYABLE_STATUS = {429, 500, 502, 503, 504}


class FetchError(Exception):
    """A fetch failed. ``kind`` is one of: guard, robots, network, timeout, http, too_large."""

    def __init__(self, kind: str, message: str, *, url: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.kind = kind
        self.url = url
        self.status_code = status_code


@dataclass
class FetchResult:
    url: str
    final_url: str
    status_code: int
    headers: dict[str, str]
    content: bytes
    encoding: str | None
    not_modified: bool = False
    elapsed_ms: int = 0
    redirects: list[str] = field(default_factory=list)
    attempts: int = 1
    conditional_rejected: bool = False  # server errored on If-None-Match/If-Modified-Since

    @property
    def content_type(self) -> str | None:
        return self.headers.get("content-type")

    @property
    def etag(self) -> str | None:
        return self.headers.get("etag")

    @property
    def last_modified(self) -> str | None:
        return self.headers.get("last-modified")

    @property
    def text(self) -> str:
        enc = self.encoding or "utf-8"
        try:
            return self.content.decode(enc, errors="replace")
        except LookupError:
            return self.content.decode("utf-8", errors="replace")


def _retry_after_seconds(value: str | None) -> float | None:
    if not value:
        return None
    value = value.strip()
    if value.isdigit():
        return float(value)
    try:
        dt = parsedate_to_datetime(value)
        return max(0.0, dt.timestamp() - time.time())
    except (TypeError, ValueError):
        return None


class Fetcher:
    def __init__(
        self,
        settings: Settings | None = None,
        *,
        client: httpx.Client | None = None,
        limiter: HostRateLimiter | None = None,
        robots: RobotsCache | None = None,
        resolver: Resolver | None = default_resolver,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.settings = settings or get_settings()
        self.client = client or httpx.Client(
            timeout=httpx.Timeout(self.settings.request_timeout_seconds, connect=15.0),
            headers={
                "User-Agent": self.settings.user_agent,
                "Accept-Language": "en-GB,en;q=0.8",
            },
            follow_redirects=False,
            trust_env=True,  # honour HTTPS_PROXY and SSL_CERT_FILE
        )
        self.limiter = limiter or HostRateLimiter(self.settings.default_min_interval_seconds, sleep=sleep)
        self.robots = robots or RobotsCache(self._fetch_robots, ttl_seconds=self.settings.robots_cache_ttl_seconds)
        self.resolver = resolver
        self._sleep = sleep

    # -- robots ---------------------------------------------------------------
    def _fetch_robots(self, robots_url: str) -> tuple[int | None, str]:
        host = urlsplit(robots_url).hostname or ""
        try:
            self.limiter.acquire(host)
            current = robots_url
            for _ in range(self.settings.max_redirects + 1):
                resp = self.client.get(current, headers={"Accept": "text/plain,*/*;q=0.5"})
                if resp.status_code in (301, 302, 303, 307, 308) and resp.headers.get("location"):
                    nxt = urljoin(current, resp.headers["location"])
                    if urlsplit(nxt).hostname != host:
                        return resp.status_code, ""  # cross-host robots redirect: treat as unavailable
                    current = nxt
                    continue
                return resp.status_code, resp.text[:500_000]
            return None, ""
        except httpx.HTTPError as exc:
            log.warning("robots.txt fetch failed for %s: %s", robots_url, type(exc).__name__)
            return None, ""

    # -- main API -------------------------------------------------------------
    def _validate(self, url: str, allowed_domains: Iterable[str]) -> str:
        try:
            return validate_url(
                url,
                allowed_domains,
                allow_private=self.settings.allow_private_hosts,
                resolver=self.resolver,
            )
        except UrlNotAllowed as exc:
            raise FetchError("guard", str(exc), url=url) from exc

    def _check_robots(self, url: str, respect_robots: bool) -> float | None:
        if not respect_robots:
            return None
        decision = self.robots.check(url, self.settings.user_agent)
        if not decision.allowed:
            raise FetchError("robots", f"Blocked: {decision.reason}", url=url)
        return decision.crawl_delay

    def get(
        self,
        url: str,
        *,
        allowed_domains: Iterable[str],
        etag: str | None = None,
        last_modified: str | None = None,
        accept: str = "text/html,application/xhtml+xml,application/xml;q=0.9,application/json;q=0.8,*/*;q=0.5",
        respect_robots: bool = True,
    ) -> FetchResult:
        allowed = list(allowed_domains)
        if etag or last_modified:
            # Some servers (verified: Triumph UK) answer conditional requests with HTTP 500.
            # Try once without retries; on an error status fall back to a plain request.
            try:
                return self._get(url, allowed, etag, last_modified, accept, respect_robots, retries=0)
            except FetchError as exc:
                if exc.kind != "http" or not exc.status_code or exc.status_code < 400:
                    raise
                log.info("Conditional request to %s failed with HTTP %s; retrying unconditionally",
                         url, exc.status_code)
            result = self._get(url, allowed, None, None, accept, respect_robots, retries=None)
            result.conditional_rejected = True
            return result
        return self._get(url, allowed, None, None, accept, respect_robots, retries=None)

    def _get(self, url: str, allowed: list[str], etag: str | None, last_modified: str | None, accept: str,
             respect_robots: bool, *, retries: int | None) -> FetchResult:
        current = self._validate(url, allowed)
        crawl_delay = self._check_robots(current, respect_robots)
        redirects: list[str] = []
        started = time.monotonic()
        headers = {"Accept": accept}
        if etag:
            headers["If-None-Match"] = etag
        if last_modified:
            headers["If-Modified-Since"] = last_modified

        total_attempts = 0
        for _hop in range(self.settings.max_redirects + 1):
            resp, attempts = self._get_with_retries(current, headers, crawl_delay, retries)
            total_attempts += attempts
            if resp.status_code in (301, 302, 303, 307, 308):
                location = resp.headers.get("location")
                if not location:
                    raise FetchError("http", f"Redirect without Location header (HTTP {resp.status_code})",
                                     url=current, status_code=resp.status_code)
                nxt = self._validate(urljoin(current, location), allowed)
                crawl_delay = self._check_robots(nxt, respect_robots)
                redirects.append(nxt)
                current = nxt
                continue
            elapsed = int((time.monotonic() - started) * 1000)
            hdrs = {k.lower(): v for k, v in resp.headers.items()}
            if resp.status_code == 304:
                return FetchResult(url, current, 304, hdrs, b"", None, True, elapsed, redirects, total_attempts)
            if not (200 <= resp.status_code < 300):
                raise FetchError("http", f"HTTP {resp.status_code}", url=current, status_code=resp.status_code)
            return FetchResult(
                url, current, resp.status_code, hdrs, resp.content, resp.encoding, False, elapsed, redirects,
                total_attempts,
            )
        raise FetchError("http", f"Too many redirects (>{self.settings.max_redirects})", url=url)

    def _get_with_retries(
        self, url: str, headers: dict[str, str], crawl_delay: float | None, retries: int | None = None
    ) -> tuple[httpx.Response, int]:
        host = urlsplit(url).hostname or ""
        max_attempts = 1 + max(0, self.settings.max_retries if retries is None else retries)
        last_exc: Exception | None = None
        for attempt in range(1, max_attempts + 1):
            self.limiter.acquire(host, crawl_delay)
            try:
                resp = self._stream_get(url, headers)
            except FetchError:
                raise
            except httpx.TimeoutException as exc:
                last_exc = FetchError("timeout", f"Timed out after {self.settings.request_timeout_seconds:.0f}s", url=url)
                last_exc.__cause__ = exc
            except httpx.DecodingError as exc:  # corrupt/unsupported encoding: retrying will not help
                raise FetchError("network", f"Could not decode response body: {exc}", url=url) from exc
            except httpx.HTTPError as exc:
                last_exc = FetchError("network", f"Network error: {type(exc).__name__}", url=url)
                last_exc.__cause__ = exc
            else:
                if resp.status_code not in RETRYABLE_STATUS or attempt == max_attempts:
                    return resp, attempt
                wait = _retry_after_seconds(resp.headers.get("retry-after"))
                last_exc = FetchError("http", f"HTTP {resp.status_code}", url=url, status_code=resp.status_code)
                self._backoff(attempt, wait)
                continue
            if attempt < max_attempts:
                self._backoff(attempt, None)
        assert last_exc is not None
        raise last_exc

    def _backoff(self, attempt: int, retry_after: float | None) -> None:
        base = self.settings.retry_backoff_base_seconds
        delay = retry_after if retry_after is not None else base * (2 ** (attempt - 1))
        delay = min(delay, 60.0) + random.uniform(0, 0.25 * base)
        self._sleep(delay)

    def _stream_get(self, url: str, headers: dict[str, str]) -> httpx.Response:
        limit = self.settings.max_response_bytes
        with self.client.stream("GET", url, headers=headers) as resp:
            declared = resp.headers.get("content-length")
            if declared and declared.isdigit() and int(declared) > limit:
                raise FetchError("too_large", f"Response exceeds {limit} bytes", url=url)
            chunks: list[bytes] = []
            size = 0
            for chunk in resp.iter_bytes():
                size += len(chunk)
                if size > limit:
                    raise FetchError("too_large", f"Response exceeds {limit} bytes", url=url)
                chunks.append(chunk)
            body = b"".join(chunks)
        # Build a detached response carrying the full (already decompressed) body. The
        # Content-Encoding/Length headers describe the wire format, so they must be dropped
        # or httpx would try to decompress the body a second time.
        headers = [(k, v) for k, v in resp.headers.multi_items()
                   if k.lower() not in ("content-encoding", "content-length", "transfer-encoding")]
        detached = httpx.Response(status_code=resp.status_code, headers=headers, content=body, request=resp.request)
        if resp.charset_encoding:
            detached.encoding = resp.charset_encoding
        return detached

    def close(self) -> None:
        self.client.close()


class FetchSession:
    """Per-scan wrapper: counts requests and bytes and keeps a readable log."""

    def __init__(self, fetcher: Fetcher, allowed_domains: Iterable[str]) -> None:
        self.fetcher = fetcher
        self.allowed_domains = list(allowed_domains)
        self.requests = 0
        self.bytes = 0
        self.log: list[str] = []
        self.results: list[FetchResult] = []

    def note(self, message: str) -> None:
        self.log.append(message)

    def get(self, url: str, **kwargs) -> FetchResult:
        try:
            result = self.fetcher.get(url, allowed_domains=self.allowed_domains, **kwargs)
        except FetchError as exc:
            self.requests += 1
            self.log.append(f"GET {url} → FAILED ({exc.kind}): {exc}")
            raise
        self.requests += result.attempts + len(result.redirects)
        self.bytes += len(result.content)
        status = "304 Not Modified" if result.not_modified else f"{result.status_code}, {len(result.content):,} bytes"
        extra = f" (redirected to {result.final_url})" if result.redirects else ""
        retries = f", {result.attempts - 1} retr{'y' if result.attempts == 2 else 'ies'}" if result.attempts > 1 else ""
        cond = " (server rejected a conditional request; fetched unconditionally)" if result.conditional_rejected else ""
        self.log.append(f"GET {url} → {status}{extra}{retries}{cond}")
        self.results.append(result)
        return result


_shared: Fetcher | None = None
_shared_lock = threading.Lock()


def get_shared_fetcher() -> Fetcher:
    global _shared
    with _shared_lock:
        if _shared is None:
            _shared = Fetcher()
        return _shared


def set_shared_fetcher(fetcher: Fetcher | None) -> None:
    """Testing hook."""
    global _shared
    with _shared_lock:
        _shared = fetcher
