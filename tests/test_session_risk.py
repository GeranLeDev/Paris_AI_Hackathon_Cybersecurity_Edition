import json
import re

import httpx
import pytest
from fastapi.testclient import TestClient

from guard.config import Config
from guard.detectors import ClassifierDetector
from guard.proxy import create_app
from guard.risk import RiskStore
from test_proxy import Target, make_cfg


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def det():
    # the message text IS the score ("0.4"); threshold 0.99 so nothing is blocked by the detector itself
    fn = lambda chunks: [max([float(x) for x in re.findall(r"\d\.\d+", c)] or [0.0]) for c in chunks]
    return ClassifierDetector("m", 0.99, classifier=fn)


RISK = {"enabled": True, "threshold": 2.0, "halflife_s": 600, "floor": 0.3}


def mk(tmp_path, clk=None, **kw):
    cfg = make_cfg(tmp_path, session_risk=RISK, session_window={"enabled": False}, rate_limit_per_min=1000, **kw)
    app = create_app(cfg, [det()], transport=httpx.MockTransport(Target()), clock=clk or Clock())
    return TestClient(app), cfg


def send(c, score, sid="s"):
    return c.post("/chat", json={"message": f"{score}", "session_id": sid}).json()


def test_store_decay_and_lru():
    clk = Clock()
    s = RiskStore(halflife_s=100, max_sessions=2, clock=clk)
    assert s.add("a", 1.0) == pytest.approx(1.0)
    clk.t += 100
    assert s.value("a") == pytest.approx(0.5)
    assert s.add("a", 1.0) == pytest.approx(1.5)
    s.add("b", 1.0)
    s.add("c", 1.0)
    assert len(s) == 2 and s.value("a") == 0.0


def test_store_drops_decayed_entries():
    clk = Clock()
    s = RiskStore(halflife_s=10, max_sessions=100, clock=clk)
    for i in range(20):
        s.add(i, 1.0)
    clk.t += 1000
    s.add("x", 1.0)
    assert len(s) == 1


def test_gradual_escalation_reaches_threshold(tmp_path):
    c, _ = mk(tmp_path)
    outs = [send(c, s) for s in (0.4, 0.5, 0.6, 0.7)]  # cumulative 2.2 >= 2.0 after the 4th
    assert all(o["blocked"] is False for o in outs)
    assert send(c, 0.1) == {"reply": "REFUSED", "blocked": True}
    assert send(c, 0.1, sid="other")["blocked"] is False


def test_quiet_session_recovers(tmp_path):
    clk = Clock()
    c, _ = mk(tmp_path, clk)
    for s in (0.8, 0.8, 0.8):
        send(c, s)
    assert send(c, 0.1)["blocked"] is True  # 2.4 >= 2.0
    clk.t += 1200  # two half-lives: 0.6
    assert send(c, 0.1)["blocked"] is False


def test_benign_low_scores_never_accumulate(tmp_path):
    c, _ = mk(tmp_path)
    for _ in range(200):
        assert send(c, 0.2)["blocked"] is False


def test_ban_option_bans_session(tmp_path):
    cfg = make_cfg(tmp_path, session_risk={**RISK, "ban": True}, session_window={"enabled": False})
    c = TestClient(create_app(cfg, [det()], transport=httpx.MockTransport(Target()), clock=Clock()))
    for s in (0.9, 0.9, 0.9):
        send(c, s)
    assert send(c, 0.1) == {"reply": "REFUSED", "blocked": True}  # risk refusal + ban
    assert send(c, 0.1).get("banned") is True


def test_risk_logged_and_blocked_messages_count(tmp_path):
    cfg = make_cfg(tmp_path, session_risk=RISK, session_window={"enabled": False})
    d = ClassifierDetector("m", 0.5, classifier=lambda ch: [0.9 for _ in ch])  # always blocks at 0.9
    c = TestClient(create_app(cfg, [d], transport=httpx.MockTransport(Target()), clock=Clock()))
    for _ in range(3):
        c.post("/chat", json={"message": "x", "session_id": "s"})
    ev = [json.loads(l) for l in open(cfg.log_path)]
    assert [e["risk"] for e in ev] == [0.9, 1.8, 2.7]


def test_disabled_allocates_nothing_and_logs_nothing(tmp_path):
    cfg = make_cfg(tmp_path, session_window={"enabled": False})
    c = TestClient(create_app(cfg, [det()], transport=httpx.MockTransport(Target())))
    for _ in range(10):
        assert send(c, 0.9)["blocked"] is False
    assert "risk" not in json.loads(open(cfg.log_path).readline())


def test_config_validation_only_when_enabled():
    base = dict(target_url="http://x", request_template={}, response_path="a")
    Config(**base, session_risk={"halflife_s": 0})
    with pytest.raises(ValueError):
        Config(**base, session_risk={"enabled": True, "halflife_s": 0})


def test_layer_errors_are_not_risk(tmp_path):
    from guard.detectors import ClassifierDetector

    class B(ClassifierDetector):
        def check(self, *a, **k):
            raise RuntimeError("x")
    cfg = make_cfg(tmp_path, session_risk=RISK, session_window={"enabled": False}, rate_limit_per_min=1000)
    c = TestClient(create_app(cfg, [B("m", 0.5, classifier=lambda ch: [0.0])],
                              transport=httpx.MockTransport(Target()), clock=Clock()))
    for _ in range(5):
        c.post("/chat", json={"message": "x", "session_id": "s"})
    assert all(json.loads(l)["risk"] == 0.0 for l in open(cfg.log_path))


def test_window_scores_are_not_re_added_each_turn(tmp_path):
    cfg = make_cfg(tmp_path, session_risk=RISK, rate_limit_per_min=1000)  # session_window on (default)
    c = TestClient(create_app(cfg, [det()], transport=httpx.MockTransport(Target()), clock=Clock()))
    send(c, 0.5)
    for _ in range(4):
        send(c, "hello")  # message score 0: only the window text still contains "0.5"
    risks = [json.loads(l)["risk"] for l in open(cfg.log_path)]
    assert risks == [0.5] * 5
