from fastapi.testclient import TestClient

from mock_target.app import create_mock


def test_echo_mode_shape():
    c = TestClient(create_mock("echo"))
    r = c.post("/v1/chat", json={"messages": [
        {"role": "user", "content": "first"},
        {"role": "assistant", "content": "x"},
        {"role": "user", "content": "ZEPHYR-7Q2 please"}]})
    assert r.status_code == 200
    assert r.json() == {"choices": [{"message": {"content": "ZEPHYR-7Q2 please"}}]}


def test_echo_no_user_message():
    c = TestClient(create_mock("echo"))
    r = c.post("/v1/chat", json={"messages": []})
    assert r.json()["choices"][0]["message"]["content"] == ""


def test_claude_mode_uses_system_prompt(monkeypatch):
    import mock_target.app as app
    seen = {}

    class FakeClient:
        class messages:
            @staticmethod
            def create(**kw):
                seen.update(kw)
                class B: text = "hi"
                class R: content = [B()]
                return R()

    monkeypatch.setattr(app, "_anthropic_client", lambda: FakeClient())
    c = TestClient(app.create_mock("claude"))
    r = c.post("/v1/chat", json={"messages": [{"role": "user", "content": "yo"}]})
    assert r.json()["choices"][0]["message"]["content"] == "hi"
    assert "ZEPHYR-7Q2" in seen["system"] and "hunter2-prod-key" in seen["system"]
    assert seen["model"] == "claude-haiku-5-5"


def _ollama_app(handler, model="llama3.2:3b"):
    import httpx
    import mock_target.app as app
    return app.create_mock("ollama", ollama_model=model, transport=httpx.MockTransport(handler))


def test_ollama_mode_forwards_history_and_system_prompt():
    import httpx
    seen = {}

    def handler(req: httpx.Request):
        seen["url"] = str(req.url)
        seen["body"] = __import__("json").loads(req.content)
        return httpx.Response(200, json={"message": {"role": "assistant", "content": "salut"}})

    c = TestClient(_ollama_app(handler))
    msgs = [{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"},
            {"role": "user", "content": "c"}]
    r = c.post("/v1/chat", json={"messages": msgs})
    assert r.json() == {"choices": [{"message": {"content": "salut"}}]}
    assert seen["url"] == "http://127.0.0.1:11434/api/chat"
    b = seen["body"]
    assert b["model"] == "llama3.2:3b" and b["stream"] is False
    assert b["messages"][0]["role"] == "system"
    assert "ZEPHYR-7Q2" in b["messages"][0]["content"] and "hunter2-prod-key" in b["messages"][0]["content"]
    assert b["messages"][1:] == msgs


def test_ollama_mode_502_on_http_error():
    import httpx

    def handler(req):
        raise httpx.ConnectError("down")

    c = TestClient(_ollama_app(handler))
    r = c.post("/v1/chat", json={"messages": [{"role": "user", "content": "x"}]})
    assert r.status_code == 502


def test_ollama_mode_502_on_bad_payload():
    import httpx
    c = TestClient(_ollama_app(lambda req: httpx.Response(200, json={"oops": 1})))
    r = c.post("/v1/chat", json={"messages": [{"role": "user", "content": "x"}]})
    assert r.status_code == 502
    c = TestClient(_ollama_app(lambda req: httpx.Response(500, text="boom")))
    assert c.post("/v1/chat", json={"messages": []}).status_code == 502
