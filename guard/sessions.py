"""Session guard: makes session-id rotation expensive.

The client chooses its session_id, so bans, strikes and reply windows keyed by it reset when it changes.
This module, per client IP:
  - issues signed ids to clients that send none (instead of a shared "anon:<ip>"): unforgeable, IP-bound;
  - rejects a forged or foreign issued id ("g-..." whose signature does not match this IP);
  - caps how many NEW session ids an IP may open per window (rotation budget);
  - locks an IP out of opening new sessions after repeated session bans or input strikes from it.
    Existing, non-banned sessions of that IP keep working, so a NAT neighbour already chatting is not cut off.
Bounded memory (LRU caps). Not thread-safe by design: used from the event loop only.
"""
import hashlib
import hmac
import secrets
import time
from collections import OrderedDict, deque

PREFIX = "g-"


class SessionGuard:
    def __init__(self, secret: str = "", max_new_per_ip: int = 20, window_s: float = 600,
                 lock_after_bans: int = 3, lock_after_strikes: int = 10, lock_seconds: float = 900,
                 max_entries: int = 20000, clock=time.monotonic):
        self._key = (secret or secrets.token_hex(32)).encode()
        self.max_new, self.window_s = max_new_per_ip, window_s
        self.lock_after_bans, self.lock_after_strikes = lock_after_bans, lock_after_strikes
        self.lock_seconds, self.max_entries = lock_seconds, max_entries
        self._clock = clock
        self._known: OrderedDict = OrderedDict()   # (sid, ip) -> last seen
        self._new: OrderedDict = OrderedDict()     # ip -> deque of new-session times
        self._bans: OrderedDict = OrderedDict()    # ip -> deque of session-ban times
        self._strikes: OrderedDict = OrderedDict()  # ip -> deque of input-block times
        self._locked: dict = {}                    # ip -> expiry

    # --- signed ids ---
    def _mac(self, rand: str, ip: str) -> str:
        return hmac.new(self._key, f"{rand}|{ip}".encode(), hashlib.sha256).hexdigest()[:20]

    def issue(self, ip: str) -> str:
        rand = secrets.token_urlsafe(12)
        return f"{PREFIX}{rand}.{self._mac(rand, ip)}"

    def forged(self, sid: str, ip: str) -> bool:
        """True for an id that claims to be ours but was not issued to this IP."""
        if not sid.startswith(PREFIX):
            return False
        rand, _, mac = sid[len(PREFIX):].rpartition(".")
        return not (rand and hmac.compare_digest(mac, self._mac(rand, ip)))

    # --- bounded event queues ---
    def _push(self, store: OrderedDict, ip: str, now: float) -> int:
        q = store.get(ip)
        if q is None:
            q = store[ip] = deque()
            while len(store) > self.max_entries:
                store.popitem(last=False)
        store.move_to_end(ip)
        while q and now - q[0] > self.window_s:
            q.popleft()
        q.append(now)
        return len(q)

    def locked(self, ip: str) -> bool:
        exp = self._locked.get(ip)
        if exp is None:
            return False
        if self._clock() >= exp:
            del self._locked[ip]
            return False
        return True

    def _lock(self, ip: str) -> None:
        self._locked[ip] = self._clock() + self.lock_seconds
        if len(self._locked) > self.max_entries:
            now = self._clock()
            for k in [k for k, e in self._locked.items() if e <= now]:
                del self._locked[k]

    def admit(self, sid: str, ip: str) -> str | None:
        """None if the request may go on, else the refusal reason. Known sessions always pass here
        (their own bans are checked elsewhere); a new one needs an unlocked IP and rotation budget."""
        now = self._clock()
        key = (sid, ip)
        if key in self._known:
            self._known[key] = now
            self._known.move_to_end(key)
            return None
        if self.locked(ip):
            return "ip_locked"
        q = self._new.get(ip)
        recent = sum(1 for t in q if now - t <= self.window_s) if q else 0
        if self.max_new and recent >= self.max_new:
            return "session_churn"
        self._push(self._new, ip, now)
        self._known[key] = now
        while len(self._known) > self.max_entries:
            self._known.popitem(last=False)
        return None

    def record_ban(self, ip: str) -> None:
        if self.lock_after_bans and self._push(self._bans, ip, self._clock()) >= self.lock_after_bans:
            self._lock(ip)

    def record_strike(self, ip: str) -> None:
        if self.lock_after_strikes and self._push(self._strikes, ip, self._clock()) >= self.lock_after_strikes:
            self._lock(ip)
