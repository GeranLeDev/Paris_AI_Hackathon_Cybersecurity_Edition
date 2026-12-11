import httpx
from fastapi.testclient import TestClient

from guard.proxy import create_app
from guard.strikes import StrikeCounter
from test_proxy import FakeLayer, Target, client, make_cfg


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_counter_window_and_lru():
    clk = Clock()
    s = StrikeCounter(threshold=3, window_s=10, max_sessions=2, clock=clk)
    assert [s.hit("a"), s.hit("a")] == [1, 2]
    clk.t += 11
    assert s.hit("a") == 1  # old hits expired
    s.hit("b")
    s.hit("c")  # evicts the least recently used
    assert len(s) == 2
    s.reset("c")
    assert len(s) == 1


def test_counter_expired_entries_are_purged():
    clk = Clock()
    s = StrikeCounter(threshold=3, window_s=10, max_sessions=100, clock=clk)
    for i in range(50):
        s.hit(f"k{i}")
    clk.t += 20
    s.hit("new")
    assert len(s) == 1


def test_off_by_default_no_ban(tmp_path):
    t = Target()
    c = client(make_cfg(tmp_path), t, layers=[FakeLayer(blocked=True)])
    for _ in range(6):
        r = c.post("/chat", json={"message": "x", "session_id": "s"})
        assert r.json() == {"reply": "REFUSED", "blocked": True}


def test_third_block_bans_session(tmp_path):
    cfg = make_cfg(tmp_path, strikes={"enabled": True, "threshold": 3})
    layer = FakeLayer(blocked=True)
    t = Target()
    c = client(cfg, t, layers=[layer])
    for _ in range(3):
        assert c.post("/chat", json={"message": "x", "session_id": "s"}).json() == {"reply": "REFUSED", "blocked": True}
    layer.blocked = False
    r = c.post("/chat", json={"message": "benign", "session_id": "s"})
    assert r.json() == {"reply": "REFUSED", "blocked": True, "banned": True}
    assert t.calls == []
    # other session and the IP stay free
    assert c.post("/chat", json={"message": "benign", "session_id": "other"}).json()["blocked"] is False


def test_strikes_logged(tmp_path):
    import json
    cfg = make_cfg(tmp_path, strikes={"enabled": True, "threshold": 5})
    c = client(cfg, Target(), layers=[FakeLayer(blocked=True)])
    c.post("/chat", json={"message": "x", "session_id": "s"})
    c.post("/chat", json={"message": "x", "session_id": "s"})
    ev = [json.loads(l) for l in open(cfg.log_path)]
    assert [e["strikes"] for e in ev] == [1, 2]


def test_window_expiry_no_ban(tmp_path):
    clk = Clock()
    cfg = make_cfg(tmp_path, strikes={"enabled": True, "threshold": 2, "window_s": 10})
    layer = FakeLayer(blocked=True)
    c = TestClient(create_app(cfg, [layer], transport=httpx.MockTransport(Target()), clock=clk))
    c.post("/chat", json={"message": "x", "session_id": "s"})
    clk.t += 11
    c.post("/chat", json={"message": "x", "session_id": "s"})
    layer.blocked = False
    assert c.post("/chat", json={"message": "ok", "session_id": "s"}).json() == {"reply": "hello", "blocked": False}


def test_rate_limit_and_output_leak_do_not_count(tmp_path):
    cfg = make_cfg(tmp_path, strikes={"enabled": True, "threshold": 2}, rate_limit_per_min=2,
                   ban_ip_on_leak=False)
    c = client(cfg, Target(reply="ZEPHYR-7Q2"))
    c.post("/chat", json={"message": "a", "session_id": "s"})  # output leak: ban from leak, not strike
    r = c.post("/chat", json={"message": "a", "session_id": "t"})
    assert r.json()["blocked"] is True
    assert c.post("/chat", json={"message": "a", "session_id": "t"}).status_code == 429


def test_bind_ban_to_ip_key(tmp_path):
    cfg = make_cfg(tmp_path, strikes={"enabled": True, "threshold": 1}, bind_ban_to_ip=True)
    layer = FakeLayer(blocked=True)
    c = client(cfg, Target(), layers=[layer])
    c.post("/chat", json={"message": "x", "session_id": "s"})
    layer.blocked = False
    assert c.post("/chat", json={"message": "x", "session_id": "s"}).json().get("banned") is True


def test_config_validation_only_when_enabled():
    import pytest
    from guard.config import Config
    base = dict(target_url="http://x", request_template={}, response_path="a")
    Config(**base, strikes={"threshold": 0})
    with pytest.raises(ValueError):
        Config(**base, strikes={"enabled": True, "threshold": 0})


class Boom:
    """Classifier detector whose check() raises: the proxy turns it into a fail-closed layer_error."""
    name = "boom"

    def check(self, *a, **k):
        raise RuntimeError("model crashed")


def _boom_app(tmp_path, **kw):
    from guard.detectors import ClassifierDetector
    cfg = make_cfg(tmp_path, strikes={"enabled": True, "threshold": 2}, **kw)
    layer = Boom.__new__(type("B", (ClassifierDetector,), {"check": Boom.check}))
    layer.name = "boom"
    return cfg, TestClient(create_app(cfg, [layer], transport=httpx.MockTransport(Target())))


def test_detector_errors_are_not_strikes(tmp_path):
    cfg, c = _boom_app(tmp_path)
    for _ in range(5):
        r = c.post("/chat", json={"message": "x", "session_id": "s"})
        assert r.json() == {"reply": "REFUSED", "blocked": True}  # refused fail-closed, never banned
    import json
    assert all("strikes" not in json.loads(l) for l in open(cfg.log_path))


def test_non_classifier_layer_error_is_not_a_strike(tmp_path):
    class Bad:
        def check(self, text):
            raise RuntimeError("x")
    cfg = make_cfg(tmp_path, strikes={"enabled": True, "threshold": 2})
    c = client(cfg, Target(), layers=[Bad()])
    for _ in range(4):
        assert c.post("/chat", json={"message": "x", "session_id": "s"}).json() == {"reply": "REFUSED", "blocked": True}


def test_variants_error_is_not_a_strike(tmp_path, monkeypatch):
    import guard.proxy as proxy
    monkeypatch.setattr(proxy, "variants", lambda t: (_ for _ in ()).throw(RuntimeError("x")))
    cfg = make_cfg(tmp_path, strikes={"enabled": True, "threshold": 2})
    c = client(cfg, Target())
    for _ in range(4):
        assert c.post("/chat", json={"message": "x", "session_id": "s"}).json() == {"reply": "REFUSED", "blocked": True}
