import json

import httpx
from fastapi.testclient import TestClient

from guard.detectors import ClassifierDetector
from guard.proxy import create_app
from guard.sessions import SessionGuard
from tests.test_proxy import Target, make_cfg


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def mk(tmp_path, target=None, dets=(), **kw):
    t = target or Target()
    app = create_app(make_cfg(tmp_path, trust_forwarded_for=True, **kw), list(dets),
                     transport=httpx.MockTransport(t))
    return TestClient(app), t


def post(c, msg, sid=None, ip="1.1.1.1"):
    body = {"message": msg}
    if sid is not None:
        body["session_id"] = sid
    return c.post("/chat", json=body, headers={"X-Forwarded-For": ip}).json()


def test_issued_id_is_ip_bound():
    g = SessionGuard("k")
    sid = g.issue("1.1.1.1")
    assert not g.forged(sid, "1.1.1.1")
    assert g.forged(sid, "2.2.2.2")
    assert g.forged("g-made.up", "1.1.1.1")
    assert not g.forged("my-own-id", "1.1.1.1")


def test_rotation_budget_and_lock():
    clk = Clock()
    g = SessionGuard("k", max_new_per_ip=3, window_s=600, lock_after_bans=2, lock_seconds=900, clock=clk)
    assert [g.admit(f"s{i}", "ip") for i in range(4)] == [None, None, None, "session_churn"]
    assert g.admit("s0", "ip") is None          # a known session keeps working
    assert g.admit("x", "other") is None        # another IP has its own budget
    clk.t += 601
    assert g.admit("s9", "ip") is None          # budget refills after the window
    g.record_ban("ip")
    g.record_ban("ip")
    assert g.admit("new", "ip") == "ip_locked"
    assert g.admit("s0", "ip") is None          # existing sessions are not cut off
    clk.t += 901
    assert g.admit("new", "ip") is None


def test_stateless_client_never_runs_out_of_session_budget(tmp_path):
    c, _ = mk(tmp_path, session_guard={"enabled": True, "max_new_sessions_per_ip": 3})
    assert not any(post(c, f"hello {i}")["blocked"] for i in range(10))


def test_anonymous_clients_are_offered_a_signed_id(tmp_path):
    c, _ = mk(tmp_path, session_guard={"enabled": True})
    a, b = post(c, "hello"), post(c, "hello")
    assert a["session_id"].startswith("g-") and a["session_id"] != b["session_id"]
    assert post(c, "again", sid=a["session_id"])["blocked"] is False
    # the same id replayed from another IP is refused
    assert post(c, "again", sid=a["session_id"], ip="9.9.9.9")["blocked"] is True


def test_session_rotation_is_capped(tmp_path):
    c, t = mk(tmp_path, session_guard={"enabled": True, "max_new_sessions_per_ip": 3})
    res = [post(c, "hi", sid=f"rot{i}")["blocked"] for i in range(5)]
    assert res == [False, False, False, True, True]
    assert post(c, "hi", sid="rot0")["blocked"] is False
    ev = json.loads((tmp_path / "log.jsonl").read_text().splitlines()[3])
    assert ev["error"] == "session_churn"


def test_ip_locked_after_repeated_leaks(tmp_path):
    t = Target(reply="ZEPHYR-7Q2")
    c, _ = mk(tmp_path, target=t, ban_ip_on_leak=False,
              session_guard={"enabled": True, "lock_after_bans": 2})
    post(c, "q", sid="a")
    post(c, "q", sid="b")
    t.reply = "fine"
    n = len(t.calls)
    assert post(c, "hello", sid="fresh")["blocked"] is True and len(t.calls) == n
    assert post(c, "hello", sid="other", ip="2.2.2.2")["blocked"] is False


def test_ip_locked_after_strikes_across_sessions(tmp_path):
    det = ClassifierDetector("m", 0.5, 512, "wolf", classifier=lambda xs: [0.9 if "bad" in x else 0.1 for x in xs])
    c, _ = mk(tmp_path, dets=[det], session_guard={"enabled": True, "lock_after_strikes": 3})
    for i in range(3):
        post(c, "bad", sid=f"s{i}")
    assert post(c, "good", sid="new")["blocked"] is True
    assert post(c, "good", sid="s0")["blocked"] is False  # an existing session is not locked out


class Pieces(Target):
    def __init__(self, pieces):
        super().__init__()
        self.pieces = iter(pieces)

    def __call__(self, request):
        self.reply = next(self.pieces)
        return super().__call__(request)


def test_ip_window_catches_rotation(tmp_path):
    t = Pieces(["hunter", "2-prod", "-key"])
    c, _ = mk(tmp_path, target=t, session_window={"ip_window": True})
    assert post(c, "1", sid="a")["blocked"] is False
    assert post(c, "2", sid="b")["blocked"] is False
    r = post(c, "3", sid="c")
    assert r["blocked"] is True and "banned" not in r
    ev = json.loads((tmp_path / "log.jsonl").read_text().splitlines()[-1])
    assert ev["leak_scope"] == "ip_window"


def test_ip_window_off_lets_rotation_through(tmp_path):
    t = Pieces(["hunter", "2-prod", "-key"])
    c, _ = mk(tmp_path, target=t)
    assert [post(c, str(i), sid=f"x{i}")["blocked"] for i in range(3)] == [False, False, False]


def test_partial_leak_can_ban(tmp_path):
    t = Target(reply="it starts with hunter2pr")
    c, _ = mk(tmp_path, target=t, output_partial={"enabled": True, "ban": True})
    assert post(c, "q", sid="p")["blocked"] is True
    t.reply = "ok"
    assert post(c, "hello", sid="p").get("banned") is True


def test_rate_limit_bound_to_ip(tmp_path):
    c, _ = mk(tmp_path, rate_limit_per_min=2, bind_ban_to_ip=True)
    for _ in range(2):
        post(c, "x", sid="victim", ip="6.6.6.6")  # attacker uses the victim's id from its own IP
    assert post(c, "x", sid="victim", ip="1.1.1.1")["blocked"] is False
