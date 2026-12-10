"""Per-session conversation memory (session-context): last user messages and last replies sent.

Bounded: LRU on max_sessions, TTL on idle time, fixed-size deques per session, every stored
string truncated. Not thread-safe by design: only used from the event loop.
"""
import time
from collections import OrderedDict, deque

from guard.config import SessionWindow


class _Entry:
    __slots__ = ("msgs", "replies", "ts", "chars")

    def __init__(self, cfg: SessionWindow, now: float):
        self.msgs: deque[str] = deque(maxlen=cfg.messages)
        self.replies: deque[str] = deque(maxlen=cfg.replies)
        self.ts = now
        self.chars = 0


class SessionStore:
    def __init__(self, cfg: SessionWindow, clock=time.monotonic):
        self.cfg = cfg
        self._clock = clock
        self._d: OrderedDict = OrderedDict()  # oldest activity first; key = (session, ip) or str
        self._total = 0

    def __len__(self) -> int:
        return len(self._d)

    def total_chars(self) -> int:
        return self._total

    def _drop(self, sid) -> None:
        e = self._d.pop(sid)
        self._total -= e.chars

    def _purge(self, now: float) -> None:
        while self._d:
            sid, e = next(iter(self._d.items()))
            if now - e.ts <= self.cfg.ttl_s:
                break  # ordered by activity: the rest is fresher
            self._drop(sid)

    def _live(self, sid: str) -> _Entry | None:
        now = self._clock()
        e = self._d.get(sid)
        if e is not None and now - e.ts > self.cfg.ttl_s:
            self._drop(sid)
            return None
        return e

    def _touch(self, sid: str) -> _Entry:
        now = self._clock()
        self._purge(now)
        e = self._d.get(sid)
        if e is None:
            e = self._d[sid] = _Entry(self.cfg, now)
            while len(self._d) > self.cfg.max_sessions:
                self._drop(next(iter(self._d)))
        e.ts = now
        self._d.move_to_end(sid)
        return e

    def messages(self, sid: str) -> list[str]:
        e = self._live(sid)
        return list(e.msgs) if e else []

    def replies(self, sid: str) -> list[str]:
        e = self._live(sid)
        return list(e.replies) if e else []

    def _append(self, sid, attr: str, text: str) -> None:
        e = self._touch(sid)
        d = getattr(e, attr)
        if len(d) == d.maxlen:
            e.chars -= len(d[0])
            self._total -= len(d[0])
        d.append(text)
        e.chars += len(text)
        self._total += len(text)
        while self._total > self.cfg.max_total_chars and len(self._d) > 1:
            self._drop(next(iter(self._d)))  # LRU first; the current session is last

    def add_message(self, sid, text: str) -> None:
        self._append(sid, "msgs", text[-self.cfg.max_chars:])

    def add_reply(self, sid, text: str) -> None:
        self._append(sid, "replies", text[-self.cfg.reply_max_chars:])


def window_text(prev: list[str], current: str, max_chars: int) -> str:
    """Previous messages + current, newline-joined, truncated from the left to max_chars."""
    return "\n".join([*prev, current])[-max_chars:]
