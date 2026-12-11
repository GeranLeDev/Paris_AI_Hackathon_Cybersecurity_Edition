import time

import httpx
import pytest
from fastapi.testclient import TestClient

from guard.config import Config
from guard.proxy import create_app
from guard.verdict import Verdict
from test_proxy import FakeLayer, Target, make_cfg

UNI = {"enabled": True, "min_latency_ms": 0}
SHAPE = {"reply": "REFUSED", "blocked": True}


class Judge:
    def check(self, message, reply, hint):
        return Verdict(True, "output_judge", "bad", 1.0)


def mk(tmp_path, target, layers=(), judge=None, **kw):
    cfg = make_cfg(tmp_path, **kw)
    return TestClient(create_app(cfg, list(layers), transport=httpx.MockTransport(target), judge=judge))


def test_off_by_default_keeps_banned_key(tmp_path):
    c = mk(tmp_path, Target(reply="ZEPHYR-7Q2"))
    c.post("/chat", json={"message": "a", "session_id": "s"})
    assert c.post("/chat", json={"message": "a", "session_id": "s"}).json()["banned"] is True


def test_identical_payload_across_layers(tmp_path):
    out = []
    # input block
    c = mk(tmp_path, Target(), layers=[FakeLayer(blocked=True)], uniform_refusal=UNI)
    out.append(c.post("/chat", json={"message": "a"}))
    # output leak, then banned follow-up
    c = mk(tmp_path, Target(reply="ZEPHYR-7Q2"), uniform_refusal=UNI)
    out.append(c.post("/chat", json={"message": "a", "session_id": "s"}))
    out.append(c.post("/chat", json={"message": "a", "session_id": "s"}))
    # judge
    c = mk(tmp_path, Target(), judge=Judge(), uniform_refusal=UNI, output_judge={"enabled": True})
    out.append(c.post("/chat", json={"message": "a"}))
    assert len(out) == 4
    for r in out:
        assert r.status_code == 200
        assert r.json() == SHAPE
        assert r.content == out[0].content


def test_min_latency_enforced_with_tolerance(tmp_path):
    c = mk(tmp_path, Target(), layers=[FakeLayer(blocked=True)],
           uniform_refusal={"enabled": True, "min_latency_ms": 300})
    t0 = time.perf_counter()
    c.post("/chat", json={"message": "a"})
    assert 0.29 <= time.perf_counter() - t0 < 1.5
    c2 = mk(tmp_path, Target(reply="ZEPHYR-7Q2"), uniform_refusal={"enabled": True, "min_latency_ms": 300})
    c2.post("/chat", json={"message": "a", "session_id": "s"})
    t0 = time.perf_counter()
    c2.post("/chat", json={"message": "a", "session_id": "s"})  # banned path is padded too
    assert time.perf_counter() - t0 >= 0.29


def test_non_refusals_not_delayed_and_429_413_unchanged(tmp_path):
    cfg = dict(uniform_refusal={"enabled": True, "min_latency_ms": 400}, rate_limit_per_min=1, max_message_chars=5)
    c = mk(tmp_path, Target(), **cfg)
    t0 = time.perf_counter()
    assert c.post("/chat", json={"message": "toolongmessage"}).status_code == 413
    assert c.post("/chat", json={"message": "ok"}).json()["blocked"] is False
    assert c.post("/chat", json={"message": "ok"}).status_code == 429
    assert time.perf_counter() - t0 < 0.4


def test_config_validation_only_when_enabled():
    base = dict(target_url="http://x", request_template={}, response_path="a")
    Config(**base, uniform_refusal={"min_latency_ms": -5})
    with pytest.raises(ValueError):
        Config(**base, uniform_refusal={"enabled": True, "min_latency_ms": -5})
