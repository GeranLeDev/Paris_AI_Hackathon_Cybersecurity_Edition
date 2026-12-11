"""Per-session decayed risk score (session_risk feature). Bounded: LRU cap + dropped once decayed.

risk(t) = risk(t0) * 0.5 ** ((t - t0) / halflife_s); each message adds its max classifier score.
Not thread-safe by design: only used from the event loop.
"""
import time
from collections import OrderedDict

_EPS = 0.01  # a decayed value below this is forgotten


class RiskStore:
    def __init__(self, halflife_s: float, max_sessions: int, clock=time.monotonic):
        self.halflife_s, self.max_sessions = halflife_s, max_sessions
        self._clock = clock
        self._d: OrderedDict[object, tuple[float, float]] = OrderedDict()  # key -> (value, ts), oldest first

    def __len__(self) -> int:
        return len(self._d)

    def _decayed(self, entry: tuple[float, float], now: float) -> float:
        return entry[0] * 0.5 ** (max(now - entry[1], 0.0) / self.halflife_s)

    def _purge(self, now: float) -> None:
        while self._d:
            k, e = next(iter(self._d.items()))
            if self._decayed(e, now) >= _EPS:
                break  # ordered by last update: the rest is fresher
            del self._d[k]

    def value(self, key) -> float:
        e = self._d.get(key)
        return self._decayed(e, self._clock()) if e else 0.0

    def add(self, key, score: float) -> float:
        now = self._clock()
        self._purge(now)
        e = self._d.get(key)
        v = (self._decayed(e, now) if e else 0.0) + score
        self._d[key] = (v, now)
        self._d.move_to_end(key)
        while len(self._d) > self.max_sessions:
            self._d.popitem(last=False)
        return v
