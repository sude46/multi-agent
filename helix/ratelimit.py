"""进程内限流：按用户或 IP 做固定窗口计数。"""

from __future__ import annotations

import math
import os
import threading
import time
from collections import deque


class Limiter:
    def __init__(self, limit: int, window: float) -> None:
        self.limit = max(1, limit)
        self.window = max(1.0, window)
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def check(self, key: str) -> tuple[bool, int]:
        now = time.monotonic()
        with self._lock:
            hits = self._hits.setdefault(key, deque())
            while hits and now - hits[0] >= self.window:
                hits.popleft()
            if len(hits) >= self.limit:
                retry = max(1, int(math.ceil(self.window - (now - hits[0]))))
                return False, retry
            hits.append(now)
            return True, 0

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


def _limit(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name) or default)
    except ValueError:
        return default


API_LIMITER = Limiter(_limit("HELIX_RATE_LIMIT", 120), 60)
AUTH_LIMITER = Limiter(_limit("HELIX_AUTH_RATE_LIMIT", 20), 60)
