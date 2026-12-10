import threading
import time
from collections import defaultdict, deque


class RateLimiter:
    """Sliding 60 s window per client id; empty windows are evicted."""

    def __init__(self, per_minute: int):
        self.per_minute = per_minute
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()
        self._calls = 0

    def _sweep(self, now: float) -> None:
        for k in list(self._hits):
            q = self._hits[k]
            while q and now - q[0] >= 60:
                q.popleft()
            if not q:
                del self._hits[k]

    def allow(self, client_id: str) -> bool:
        now = time.monotonic()
        with self._lock:
            self._calls += 1
            if self._calls % 256 == 0:
                self._sweep(now)
            q = self._hits[client_id]
            while q and now - q[0] >= 60:
                q.popleft()
            if len(q) >= self.per_minute:
                return False
            q.append(now)
            return True
