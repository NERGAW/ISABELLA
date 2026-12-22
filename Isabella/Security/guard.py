"""Slow down whoever keeps guessing."""

from __future__ import annotations

from collections import deque
import threading
from time import monotonic


class FailureGuard:
    """After `limit` failures inside `window` seconds, refuse the key for `block` seconds."""

    MAX_KEYS = 1000

    def __init__(self, limit: int = 5, window: float = 600, block: float = 900, clock=monotonic) -> None:
        self.limit, self.window, self.block = limit, window, block
        self._clock = clock
        self._failures: dict[str, deque[float]] = {}
        self._blocked: dict[str, float] = {}
        self._lock = threading.Lock()

    def remaining(self, key: str) -> float:
        with self._lock:
            return max(0.0, self._blocked.get(key, 0.0) - self._clock())

    def fail(self, key: str) -> bool:
        """Register one failure. Returns True when it starts a block."""
        now = self._clock()
        with self._lock:
            if key not in self._failures and len(self._failures) >= self.MAX_KEYS:
                self._failures.pop(next(iter(self._failures)))
            recent = self._failures.setdefault(key, deque(maxlen=self.limit))
            recent.append(now)
            if len(recent) < self.limit or now - recent[0] > self.window:
                return False
            recent.clear()
            self._blocked[key] = now + self.block
            return True

    def succeed(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)
            self._blocked.pop(key, None)
