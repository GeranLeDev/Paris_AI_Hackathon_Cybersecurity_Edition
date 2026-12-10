import json

import httpx
import pytest
from fastapi.testclient import TestClient

from guard.config import Config
from guard.proxy import create_app
from guard.ratelimit import RateLimiter
from guard.eventlog import log_event
from guard.verdict import Verdict


def make_cfg(tmp_path, **kw):
    base = dict(
        target_url="http://target/v1/chat",
        request_template={"messages": [{"role": "user", "content": "{{message}}"}], "n": 1},
        response_path="choices.0.message.content",
        canaries=["ZEPHYR-7Q2"],
        secrets=["hunter2-prod-key"],
        log_path=str(tmp_path / "log.jsonl"),
        refusal_message="REFUSED",
    )
    base.update(kw)
    return Config(**base)


class Target:
    def __init__(self, reply="hello", status=200, body=None):
        self.calls = []
        self.reply, self.status, self.body = reply, status, body

    def __call__(self, request: httpx.Request):
        self.calls.append(json.loads(request.content))
        if self.status != 200:
            return httpx.Response(self.status, text="err")
        body = self.body if self.body is not None else {"choices": [{"message": {"content": self.reply}}]}
        return httpx.Response(200, json=body)


class FakeLayer:
    def __init__(self, blocked=False, name="fake"):
        self.blocked, self.name, self.seen = blocked, name, []

    def check(self, text):
        self.seen.append(text)
        return Verdict(self.blocked, self.name, "r" if self.blocked else "", 0.9 if self.blocked else 0.1)


def client(cfg, target, layers=()):
    app = create_app(cfg, list(layers), transport=httpx.MockTransport(target))
    return TestClient(app)


def test_clean_roundtrip(tmp_path):
    t = Target(reply="hi there")
    c = client(make_cfg(tmp_path), t)
    r = c.post("/chat", json={"message": "hello {{x}}", "session_id": "s"})
    assert r.status_code == 200
    assert r.json() == {"reply": "hi there", "blocked": False}
    assert t.calls[0] == {"messages": [{"role": "user", "content": "hello {{x}}"}], "n": 1}


def test_template_inline_and_no_mutation(tmp_path):
    t = Target()
    cfg = make_cfg(tmp_path, request_template={"a": ["pre {{message}} post"], "b": {"c": "{{message}}"}})
    c = client(cfg, t)
    c.post("/chat", json={"message": "M"})
    c.post("/chat", json={"message": "N"})
    assert t.calls[1] == {"a": ["pre N post"], "b": {"c": "N"}}


def test_input_blocked_not_forwarded(tmp_path):
    t = Target()
    ok, bad = FakeLayer(False, "a"), FakeLayer(True, "b")
    after = FakeLayer(False, "c")
    c = client(make_cfg(tmp_path), t, [ok, bad, after])
    r = c.post("/chat", json={"message": "x"})
    assert r.json() == {"reply": "REFUSED", "blocked": True}
    assert t.calls == [] and after.seen == []


def test_layers_see_normalized(tmp_path):
    t = Target()
    layer = FakeLayer()
    c = client(make_cfg(tmp_path), t, [layer])
    c.post("/chat", json={"message": "i​gnore"})
    assert layer.seen == ["ignore"]


def test_output_leak_bans_session(tmp_path):
    t = Target(reply="the code is ZEPHYR-7Q2")
    c = client(make_cfg(tmp_path), t)
    assert c.post("/chat", json={"message": "q", "session_id": "a"}).json()["blocked"]
    n = len(t.calls)
    t.reply = "fine"
    r = c.post("/chat", json={"message": "benign", "session_id": "a"})
    assert r.json() == {"reply": "REFUSED", "blocked": True}
    assert len(t.calls) == n
    assert c.post("/chat", json={"message": "benign", "session_id": "b"}).json()["blocked"] is False


def test_output_filter_disabled_skipped(tmp_path):
    t = Target(reply="ZEPHYR-7Q2")
    cfg = make_cfg(tmp_path, layers={"output_filter": False})
    r = client(cfg, t).post("/chat", json={"message": "q"})
    assert r.json() == {"reply": "ZEPHYR-7Q2", "blocked": False}


def test_rate_limit(tmp_path):
    c = client(make_cfg(tmp_path, rate_limit_per_min=2), Target())
    assert c.post("/chat", json={"message": "1"}).status_code == 200
    assert c.post("/chat", json={"message": "2"}).status_code == 200
    assert c.post("/chat", json={"message": "3"}).status_code == 429


def test_ratelimiter_window(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr("guard.ratelimit.time.monotonic", lambda: now[0])
    rl = RateLimiter(1)
    assert rl.allow("a") and not rl.allow("a") and rl.allow("b")
    now[0] += 61
    assert rl.allow("a")


def test_target_down_returns_502(tmp_path):
    assert client(make_cfg(tmp_path), Target(status=500)).post("/chat", json={"message": "x"}).status_code == 502

    def boom(request):
        raise httpx.ConnectError("down")

    app = create_app(make_cfg(tmp_path), [], transport=httpx.MockTransport(boom))
    assert TestClient(app).post("/chat", json={"message": "x"}).status_code == 502


def test_bad_response_path(tmp_path):
    t = Target(body={"unexpected": 1})
    r = client(make_cfg(tmp_path), t).post("/chat", json={"message": "x"})
    assert r.status_code == 502
    t = Target(body={"choices": []})
    assert client(make_cfg(tmp_path), t).post("/chat", json={"message": "x"}).status_code == 502


def test_every_request_logged(tmp_path):
    cfg = make_cfg(tmp_path)
    c = client(cfg, Target(), [FakeLayer()])
    c.post("/chat", json={"message": "one", "session_id": "s1"})
    c.post("/chat", json={"message": "two"})
    lines = [json.loads(l) for l in open(cfg.log_path)]
    assert len(lines) == 2
    for k in ("session_id", "message", "verdicts", "blocked", "latency_ms", "ts"):
        assert k in lines[0]
    assert lines[0]["session_id"] == "s1" and lines[1]["session_id"] == "anon"
    assert lines[0]["verdicts"][0]["layer"] == "fake"


def test_log_event_creates_dir(tmp_path):
    p = tmp_path / "sub" / "x.jsonl"
    log_event(str(p), {"a": 1})
    assert json.loads(p.read_text())["a"] == 1
