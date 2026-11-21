"""Per-host politeness rate limiting (thread-safe).

Each host gets a reserved time slot; concurrent callers for the same host are
spaced at least ``min_interval`` seconds apart, while different hosts proceed
independently.
"""

from __future__ import annotations

import threading
import time
from typing import Callable


class HostRateLimiter:
    def __init__(
        self,
        default_interval: float = 3.0,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.default_interval = default_interval
        self._clock = clock
        self._sleep = sleep
        self._next_slot: dict[str, float] = {}
        self._lock = threading.Lock()

    def acquire(self, host: str, min_interval: float | None = None) -> float:
        """Block until a request to ``host`` is permitted. Returns seconds waited."""
        interval = max(self.default_interval, min_interval or 0.0)
        with self._lock:
            now = self._clock()
            slot = max(now, self._next_slot.get(host, now))
            self._next_slot[host] = slot + interval
        wait = slot - now
        if wait > 0:
            self._sleep(wait)
        return max(wait, 0.0)
