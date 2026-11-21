"""robots.txt handling per RFC 9309.

Python's :mod:`urllib.robotparser` does not support ``*``/``$`` wildcards and
treats 401/403 as "disallow everything", which differs from RFC 9309. This
module implements the RFC:

* 2xx: parse the file; the most specific (longest) matching rule wins and
  ``Allow`` wins ties.
* 4xx (including 401/403/404): "unavailable" — no restrictions.
* 5xx or network failure: "unreachable" — assume complete disallow, and retry
  sooner (short cache TTL).

The non-standard ``Crawl-delay`` directive is honoured when present.
"""

from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field
from typing import Callable
from urllib.parse import urlsplit


@dataclass
class _Group:
    agents: list[str] = field(default_factory=list)
    rules: list[tuple[bool, str]] = field(default_factory=list)  # (allow?, pattern)
    crawl_delay: float | None = None


def _pattern_to_regex(pattern: str) -> re.Pattern[str]:
    anchored = pattern.endswith("$")
    if anchored:
        pattern = pattern[:-1]
    regex = "".join(".*" if ch == "*" else re.escape(ch) for ch in pattern)
    return re.compile("^" + regex + ("$" if anchored else ""))


@dataclass
class RobotsRules:
    groups: list[_Group]

    @classmethod
    def parse(cls, text: str) -> "RobotsRules":
        groups: list[_Group] = []
        current: _Group | None = None
        last_was_agent = False
        for raw in text.splitlines():
            line = raw.split("#", 1)[0].strip()
            if not line or ":" not in line:
                continue
            key, _, value = line.partition(":")
            key = key.strip().lower()
            value = value.strip()
            if key == "user-agent":
                if current is None or not last_was_agent:
                    current = _Group()
                    groups.append(current)
                current.agents.append(value.lower())
                last_was_agent = True
                continue
            last_was_agent = False
            if current is None:
                continue
            if key in ("allow", "disallow"):
                if key == "disallow" and value == "":
                    continue  # empty Disallow = allow all
                current.rules.append((key == "allow", value))
            elif key == "crawl-delay":
                try:
                    current.crawl_delay = float(value)
                except ValueError:
                    pass
        return cls(groups)

    def _matching_groups(self, user_agent: str) -> list[_Group]:
        token = user_agent.split("/", 1)[0].strip().lower()
        specific = [g for g in self.groups if any(a != "*" and token.startswith(a) for a in g.agents)]
        if specific:
            return specific
        return [g for g in self.groups if "*" in g.agents]

    def can_fetch(self, url: str, user_agent: str) -> bool:
        parts = urlsplit(url)
        target = (parts.path or "/") + (("?" + parts.query) if parts.query else "")
        if target == "/robots.txt":
            return True
        best_len = -1
        best_allow = True
        for g in self._matching_groups(user_agent):
            for allow, pattern in g.rules:
                if not pattern.startswith("/") and not pattern.startswith("*"):
                    pattern = "/" + pattern
                if _pattern_to_regex(pattern).match(target):
                    plen = len(pattern)
                    if plen > best_len or (plen == best_len and allow):
                        best_len = plen
                        best_allow = allow
        return best_allow

    def crawl_delay(self, user_agent: str) -> float | None:
        delays = [g.crawl_delay for g in self._matching_groups(user_agent) if g.crawl_delay is not None]
        return max(delays) if delays else None


@dataclass
class RobotsDecision:
    allowed: bool
    crawl_delay: float | None
    reason: str


@dataclass
class _CacheEntry:
    rules: RobotsRules | None  # None = allow-all (4xx)
    disallow_all: bool
    expires_at: float
    status: str


RobotsFetch = Callable[[str], tuple[int | None, str]]
"""Fetch robots.txt URL → (status_code or None on network error, body text)."""


class RobotsCache:
    def __init__(
        self,
        fetch: RobotsFetch,
        ttl_seconds: float = 12 * 3600,
        unreachable_ttl_seconds: float = 30 * 60,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._fetch = fetch
        self._ttl = ttl_seconds
        self._unreachable_ttl = unreachable_ttl_seconds
        self._clock = clock
        self._entries: dict[str, _CacheEntry] = {}
        self._lock = threading.Lock()
        self._host_locks: dict[str, threading.Lock] = {}

    @staticmethod
    def robots_url(url: str) -> str:
        p = urlsplit(url)
        return f"{p.scheme}://{p.netloc}/robots.txt"

    def _entry(self, url: str) -> _CacheEntry:
        key = self.robots_url(url)
        with self._lock:
            host_lock = self._host_locks.setdefault(key, threading.Lock())
        with host_lock:
            now = self._clock()
            entry = self._entries.get(key)
            if entry and entry.expires_at > now:
                return entry
            status, body = self._fetch(key)
            if status is not None and 200 <= status < 300:
                entry = _CacheEntry(RobotsRules.parse(body), False, now + self._ttl, f"parsed (HTTP {status})")
            elif status is not None and 400 <= status < 500:
                entry = _CacheEntry(None, False, now + self._ttl, f"unavailable (HTTP {status}) — no restrictions")
            else:
                label = f"HTTP {status}" if status else "network error"
                entry = _CacheEntry(None, True, now + self._unreachable_ttl, f"unreachable ({label}) — disallow")
            self._entries[key] = entry
            return entry

    def check(self, url: str, user_agent: str) -> RobotsDecision:
        entry = self._entry(url)
        if entry.disallow_all:
            return RobotsDecision(False, None, f"robots.txt {entry.status}")
        if entry.rules is None:
            return RobotsDecision(True, None, f"robots.txt {entry.status}")
        allowed = entry.rules.can_fetch(url, user_agent)
        return RobotsDecision(
            allowed,
            entry.rules.crawl_delay(user_agent),
            "allowed by robots.txt" if allowed else "disallowed by robots.txt",
        )

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
