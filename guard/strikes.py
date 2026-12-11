"""Per-session counter of input-side blocks (strikes). Bounded: LRU cap + per-entry expiry.

Not thread-safe by design: only used from the event loop.
"""
import time
from collections import OrderedDict, deque


class StrikeCounter:
    def __init__(self, threshold: int, window_s: float, max_sessions: int, clock=time.monotonic):
        self.threshold, self.window_s, self.max_sessions = threshold, window_s, max_sessions
        self._clock = clock
        self._d: OrderedDict[object, deque] = OrderedDict()  # least recently hit first

    def __len__(self) -> int:
        return len(self._d)

    def _purge(self, now: float) -> None:
        while self._d:
            k, q = next(iter(self._d.items()))
            if q and now - q[-1] <= self.window_s:
                break  # ordered by last hit: the rest is fresher
            del self._d[k]

    def hit(self, key) -> int:
        """Record one input block; return the number of blocks inside the window (incl. this one)."""
        now = self._clock()
        self._purge(now)
        q = self._d.get(key)
        if q is None:
            q = self._d[key] = deque(maxlen=max(self.threshold, 1))  # older hits can never matter
            while len(self._d) > self.max_sessions:
                self._d.popitem(last=False)
        self._d.move_to_end(key)
        while q and now - q[0] > self.window_s:
            q.popleft()
        q.append(now)
        return len(q)

    def reset(self, key) -> None:
        self._d.pop(key, None)
