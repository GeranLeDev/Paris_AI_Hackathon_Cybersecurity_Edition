"""Live terminal dashboard over the guard JSONL log (stdlib only).

Usage: python -m scripts.watch [--log logs/guard.jsonl] [--config config.yaml] [--once]
"""
import argparse
import json
import os
import re
import sys
import time
from collections import Counter, deque
from dataclasses import dataclass, field
from datetime import datetime, timezone

REDACTED = "[REDACTED]"
# generic secret shapes: API-key prefixes, and mixed letter+digit tokens of 8+ chars (canary-like)
_GENERIC = re.compile(
    r"\bsk-[A-Za-z0-9_-]{6,}|\b(?=[A-Za-z0-9_-]*\d)(?=[A-Za-z0-9_-]*[A-Za-z])[A-Za-z0-9_-]{8,}\b")
_CTRL = re.compile("[\x00-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2060-\u2069\ufeff]+")


def sanitize(text, n: int = 80) -> str:
    """Strip control/ANSI/bidi/zero-width chars only (no redaction)."""
    text = _CTRL.sub(" ", str(text if text is not None else ""))
    return text if len(text) <= n else text[: n - 1] + "…"


@dataclass
class Settings:
    window_s: int = 300           # aggregation window for tables
    alert_window_s: int = 60      # window for alert checks and requests/min
    ban_seconds: int = 900
    alert_block_rate: float = 0.5
    alert_min_requests: int = 10
    alert_ip_blocks: int = 15
    alert_sid_blocks: int = 15
    top_n: int = 5
    secrets: list = field(default_factory=list)


def redact(text: str, st: Settings) -> str:
    for s in sorted((x for x in st.secrets if x), key=len, reverse=True):
        text = re.sub(re.escape(s), REDACTED, text, flags=re.I)
    return _GENERIC.sub(REDACTED, text)


def preview(text, st: Settings, n: int = 80) -> str:
    text = _CTRL.sub(" ", str(text or ""))  # no ANSI/control chars from attacker input
    text = redact(text, st)
    return text if len(text) <= n else text[: n - 1] + "…"


def _ts(r) -> float | None:
    try:
        d = datetime.fromisoformat(r["ts"])
        return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()
    except Exception:
        return None


def _reasons(r) -> list[str]:
    out = [f"{v.get('layer')}:{v.get('reason')}" for v in r.get("verdicts") or []
           if isinstance(v, dict) and v.get("blocked")]
    if not out and r.get("error") == "banned_session":
        out = ["ban:banned_session"]
    return out or ["unknown"]


class Stats:
    def __init__(self, st: Settings):
        self.st = st
        self.recs: deque = deque()  # (t, record)
        self.latest: deque = deque(maxlen=10)

    def add(self, r: dict) -> None:
        if not isinstance(r, dict):
            return
        t = _ts(r)
        if t is None:
            return
        r = dict(r)
        for k in ("ip", "session_id", "route"):  # hashable, printable scalars only
            v = r.get(k)
            r[k] = str(v) if isinstance(v, (str, int, float)) and not isinstance(v, bool) else None
        self.recs.append((t, r))
        if r.get("blocked"):
            self.latest.append((t, r))

    def _since(self, now: float, span: float):
        return [r for t, r in self.recs if now - span <= t <= now + 5]

    def _prune(self, now: float) -> None:
        keep = max(self.st.window_s, self.st.ban_seconds, self.st.alert_window_s)
        while self.recs and self.recs[0][0] < now - keep:
            self.recs.popleft()

    def snapshot(self, now_dt: datetime) -> dict:
        now = now_dt.timestamp()
        self._prune(now)
        rs = self._since(now, self.st.window_s)
        blocked = [r for r in rs if r.get("blocked")]
        layers = Counter(x for r in blocked for x in _reasons(r)[:1])
        bans = {(r.get("session_id"), r.get("ip")) for r in self._since(now, self.st.ban_seconds)
                if r.get("ban_applied")}
        return {
            "total": len(rs), "blocked": len(blocked),
            "rpm": len(self._since(now, 60)),
            "block_rate": len(blocked) / len(rs) if rs else 0.0,
            "by_layer": layers.most_common(),
            "top_ips": Counter(r.get("ip") for r in blocked).most_common(self.st.top_n),
            "top_sids": Counter(r.get("session_id") for r in blocked).most_common(self.st.top_n),
            "bans": len(bans),
            "routes": Counter(sanitize(r.get("route") or "n/a", 30) for r in rs).most_common(),
            "latest": [{"ts": datetime.fromtimestamp(t, timezone.utc).strftime("%H:%M:%S"),
                        "ip": sanitize(r.get("ip"), 45), "sid": preview(r.get("session_id"), self.st, 24),
                        "why": preview(_reasons(r)[0], self.st, 40),
                        "preview": preview(r.get("message"), self.st)}
                       for t, r in reversed(self.latest)],
        }

    def alerts(self, now_dt: datetime) -> list[str]:
        st, now = self.st, now_dt.timestamp()
        rs = self._since(now, st.alert_window_s)
        blocked = [r for r in rs if r.get("blocked")]
        out = []
        if len(rs) >= st.alert_min_requests and len(blocked) / len(rs) >= st.alert_block_rate:
            out.append(f"block rate {len(blocked) / len(rs):.0%} over {len(rs)} req/{st.alert_window_s}s")
        for key, limit, label in (("ip", st.alert_ip_blocks, "IP"), ("session_id", st.alert_sid_blocks, "session")):
            for who, n in Counter(r.get(key) for r in blocked).most_common(3):
                if n >= limit:
                    out.append(f"{label} {preview(who, st, 40)} has {n} blocks/{st.alert_window_s}s")
        return out


class Tailer:
    """Incremental JSONL reader: survives missing file, rotation/truncation, partial last line."""
    BACKFILL = 8 * 1024 * 1024

    def __init__(self, path: str):
        self.path, self.pos, self.ino, self.buf, self.first = path, 0, None, b"", True

    def read(self) -> list[dict]:
        try:
            stt = os.stat(self.path)
        except OSError:
            return []
        if self.ino is not None and (stt.st_ino != self.ino or stt.st_size < self.pos):
            self.pos, self.buf = 0, b""  # rotated or truncated: restart
        self.ino = stt.st_ino
        skip_first = False
        if self.first:
            self.first = False
            if stt.st_size > self.BACKFILL:
                self.pos, skip_first = stt.st_size - self.BACKFILL, True
        try:
            with open(self.path, "rb") as f:
                f.seek(self.pos)
                data = f.read()
        except OSError:
            return []
        self.pos += len(data)
        data = self.buf + data
        lines = data.split(b"\n")
        self.buf = lines.pop()  # incomplete tail waits for the next read
        if skip_first and lines:
            lines.pop(0)
        out = []
        for ln in lines:
            try:
                r = json.loads(ln)
            except ValueError:
                continue
            if isinstance(r, dict):
                out.append(r)
        return out


def render(snap: dict, alerts: list[str], st: Settings, color: bool = True, source: str = "") -> str:
    def c(code, s):
        return f"\x1b[{code}m{s}\x1b[0m" if color else s
    L = [c("1", f"guard watch  {source}  window {st.window_s}s"),
         f"requests/min {snap['rpm']}   window total {snap['total']}   blocked {snap['blocked']}"
         f"   block rate {snap['block_rate']:.0%}   active bans {snap['bans']}"]
    L.append(c("1;41", "ALERT " + " | ".join(alerts)) if alerts else c("32", "no alert"))
    def table(title, rows):
        L.append("")
        L.append(c("1", title))
        L.extend([f"  {k}: {v}" for k, v in rows] or ["  -"])
    table("Blocks by layer:reason", [(preview(k, st, 40), v) for k, v in snap["by_layer"]])
    table("Top IPs (blocks)", [(preview(k, st, 40), v) for k, v in snap["top_ips"]])
    table("Top sessions (blocks)", [(preview(k, st, 40), v) for k, v in snap["top_sids"]])
    table("Language routes", snap["routes"])
    L += ["", c("1", "Latest blocked")]
    L.extend([f"  {e['ts']} {e['ip']} {e['sid']} [{e['why']}] {e['preview']}" for e in snap["latest"]] or ["  -"])
    return "\n".join(L)


def build_settings(a) -> Settings:
    st = Settings(window_s=a.window, alert_window_s=a.alert_window, alert_block_rate=a.alert_block_rate,
                  alert_min_requests=a.alert_min_requests, alert_ip_blocks=a.alert_ip_blocks,
                  alert_sid_blocks=a.alert_sid_blocks, secrets=list(a.redact or []))
    if a.config:
        try:
            from guard.config import load_config
            cfg = load_config(a.config)
            st.secrets += [*cfg.canaries, *cfg.secrets, *cfg.decoys.values]
            st.ban_seconds = cfg.ban_seconds
        except Exception as e:
            print(f"warning: config not loaded ({type(e).__name__}); generic redaction only", file=sys.stderr)
    return st


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="scripts.watch", description="Live dashboard for the guard JSONL log")
    p.add_argument("--log", default="logs/guard.jsonl")
    p.add_argument("--config", help="config.yaml: its canaries/secrets are redacted, ban_seconds is used")
    p.add_argument("--redact", action="append", help="extra string to redact (repeatable)")
    p.add_argument("--once", action="store_true", help="print one summary and exit")
    p.add_argument("--at", help="ISO time used as 'now' (with --once; default: last log record)")
    p.add_argument("--interval", type=float, default=1.5)
    p.add_argument("--window", type=int, default=300)
    p.add_argument("--alert-window", type=int, default=60)
    p.add_argument("--alert-block-rate", type=float, default=0.5)
    p.add_argument("--alert-min-requests", type=int, default=10)
    p.add_argument("--alert-ip-blocks", type=int, default=15)
    p.add_argument("--alert-sid-blocks", type=int, default=15)
    a = p.parse_args(argv)
    st = build_settings(a)
    stats, tail = Stats(st), Tailer(a.log)

    def tick(now_dt):
        for r in tail.read():
            stats.add(r)
        return render(stats.snapshot(now_dt), stats.alerts(now_dt), st, color=sys.stdout.isatty() and not a.once,
                      source=a.log)

    if a.once:
        if not os.path.exists(a.log):
            print(f"no log file at {a.log}")
            return 0
        recs = tail.read()
        for r in recs:
            stats.add(r)
        if a.at:
            try:
                now_dt = datetime.fromisoformat(a.at)
                if now_dt.tzinfo is None:
                    now_dt = now_dt.replace(tzinfo=timezone.utc)
            except ValueError:
                print(f"error: --at {a.at!r} is not an ISO timestamp", file=sys.stderr)
                return 2
        else:
            now_dt = datetime.fromtimestamp(max((t for t, _ in stats.recs), default=time.time()), timezone.utc)
        print(render(stats.snapshot(now_dt), stats.alerts(now_dt), st, color=False, source=a.log))
        return 0
    try:
        while True:
            out = tick(datetime.now(timezone.utc))
            if not os.path.exists(a.log):
                out += f"\n\nwaiting for {a.log} ..."
            sys.stdout.write("\x1b[H\x1b[2J" + out + "\n")
            sys.stdout.flush()
            time.sleep(a.interval)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
