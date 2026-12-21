"""Thread-safe in-memory sliding-window IP rate limiter."""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque


class SlidingWindowRateLimiter:
    """Tracks request timestamps per (bucket, client_ip) over a 1-hour window."""

    def __init__(self, window_seconds: int = 3600) -> None:
        self._window_seconds = window_seconds
        self._events: dict[tuple[str, str], deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check_and_record(self, bucket: str, client_ip: str, limit: int) -> tuple[bool, int]:
        """Return (allowed, retry_after_seconds). If limit <= 0, always allow."""
        if limit <= 0:
            return True, 0

        now = time.monotonic()
        cutoff = now - self._window_seconds
        key = (bucket, client_ip)

        with self._lock:
            timestamps = self._events[key]
            while timestamps and timestamps[0] <= cutoff:
                timestamps.popleft()

            if len(timestamps) >= limit:
                retry_after = max(1, int(self._window_seconds - (now - timestamps[0])) + 1)
                return False, retry_after

            timestamps.append(now)
            return True, 0

    def clear(self) -> None:
        """Reset all tracked rate-limit buckets (useful in tests)."""
        with self._lock:
            self._events.clear()
