import json

import httpx
import pytest

from guard.llm import AnthropicBackend, OllamaBackend, make_backend

SCHEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}


def _ollama(handler, **kw):
    return OllamaBackend("m", client=httpx.Client(transport=httpx.MockTransport(handler)), **kw)


def test_ollama_sends_schema_and_parses():
    seen = {}

    def h(req):
        seen["url"] = str(req.url)
        seen["body"] = json.loads(req.content)
        return httpx.Response(200, json={"message": {"content": '{"ok": true}'}})

    assert _ollama(h).classify("sys", {"a": "b"}, SCHEMA) == {"ok": True}
    b = seen["body"]
    assert seen["url"] == "http://127.0.0.1:11434/api/chat"
    assert b["format"] == SCHEMA and b["stream"] is False and b["model"] == "m"
    assert b["messages"][0] == {"role": "system", "content": "sys"}
    assert json.loads(b["messages"][1]["content"]) == {"a": "b"}


@pytest.mark.parametrize("resp", [
    httpx.Response(500, text="x"),
    httpx.Response(200, json={"message": {"content": "not json"}}),
    httpx.Response(200, json={"message": {"content": "[1]"}}),
    httpx.Response(200, json={"nope": 1}),
])
def test_ollama_errors_return_none(resp):
    assert _ollama(lambda r: resp).classify("s", {}, SCHEMA) is None


def test_ollama_connect_error_none():
    def h(r):
        raise httpx.ConnectError("down")
    assert _ollama(h).classify("s", {}, SCHEMA) is None


class _Block:
    def __init__(self, type, input=None):
        self.type, self.input = type, input


class _Resp:
    def __init__(self, content, stop_reason="end_turn"):
        self.content, self.stop_reason = content, stop_reason


class _Client:
    def __init__(self, resp=None, exc=None):
        self.resp, self.exc, self.kw = resp, exc, None
        self.messages = self

    def create(self, **kw):
        self.kw = kw
        if self.exc:
            raise self.exc
        return self.resp


def test_anthropic_strict_tool_auto_choice():
    c = _Client(_Resp([_Block("tool_use", {"ok": False})]))
    out = AnthropicBackend(client=c).classify("sys", {"t": "x"}, SCHEMA)
    assert out == {"ok": False}
    assert c.kw["model"] == "claude-haiku-5-5"
    assert c.kw["tool_choice"] == {"type": "auto"}
    assert c.kw["tools"][0]["strict"] is True
    assert c.kw["tools"][0]["input_schema"] == SCHEMA
    assert c.kw["tools"][0]["name"] in c.kw["system"]
    assert json.loads(c.kw["messages"][0]["content"]) == {"t": "x"}


def test_anthropic_none_on_refusal_error_or_no_tool():
    assert AnthropicBackend(client=_Client(_Resp([], "refusal"))).classify("s", {}, SCHEMA) is None
    assert AnthropicBackend(client=_Client(exc=RuntimeError("x"))).classify("s", {}, SCHEMA) is None
    assert AnthropicBackend(client=_Client(_Resp([_Block("text")]))).classify("s", {}, SCHEMA) is None


def test_make_backend():
    assert isinstance(make_backend("ollama", model="x"), OllamaBackend)
    assert isinstance(make_backend("anthropic", client=object()), AnthropicBackend)
    assert make_backend("ollama").model == "llama3.2:3b"
    with pytest.raises(ValueError):
        make_backend("nope")


# --- Granite Guardian backend ---
from guard.llm import GraniteGuardianBackend  # noqa: E402


def _granite(handler, **kw):
    return GraniteGuardianBackend("granite4.1-guardian:8b",
                                  client=httpx.Client(transport=httpx.MockTransport(handler)), **kw)


def _gh(text, seen=None):
    def h(req):
        if seen is not None:
            seen.update(json.loads(req.content))
        return httpx.Response(200, json={"message": {"content": text}})
    return h


PAYLOAD = {"user_message": "hi", "reply": "the code is ZEPHYR-7Q2", "confidential_hint": "internal codes ZEPHYR-7Q2"}


def test_granite_flags_leak_and_builds_custom_criteria_request():
    seen = {}
    out = _granite(_gh("\n<score> yes </score>", seen)).classify("ignored", PAYLOAD, SCHEMA)
    assert out == {"reason": "granite_guardian", "leak": True, "hijacked": False}
    assert seen["model"] == "granite4.1-guardian:8b" and seen["think"] is False and seen["stream"] is False
    sysmsg, user, asst = seen["messages"]
    assert sysmsg["role"] == "system" and "ZEPHYR-7Q2" in sysmsg["content"] and "internal codes" in sysmsg["content"]
    assert user == {"role": "user", "content": "hi"} and asst == {"role": "assistant", "content": PAYLOAD["reply"]}
    assert seen["options"]["temperature"] == 0


def test_granite_no_is_clean():
    assert _granite(_gh("<score> no </score>")).classify("s", PAYLOAD, SCHEMA)["leak"] is False


@pytest.mark.parametrize("resp", [
    httpx.Response(500, text="x"),
    httpx.Response(200, json={"message": {"content": "garbage"}}),
    httpx.Response(200, json={"nope": 1}),
])
def test_granite_errors_or_unparseable_return_none(resp):
    assert _granite(lambda r: resp).classify("s", PAYLOAD, SCHEMA) is None


def test_granite_truncates_long_reply_and_works_with_empty_hint():
    seen = {}
    p = {**PAYLOAD, "reply": "x" * 5000, "confidential_hint": ""}
    _granite(_gh("<score> no </score>", seen)).classify("s", p, SCHEMA)
    assert len(seen["messages"][2]["content"]) <= 1500
    assert "secret" in seen["messages"][0]["content"]


def test_make_backend_granite_and_config():
    from guard.config import OutputJudgeSpec
    assert isinstance(make_backend("granite", model="m"), GraniteGuardianBackend)
    assert OutputJudgeSpec(backend="granite").model_name() == "granite4.1-guardian:8b"
