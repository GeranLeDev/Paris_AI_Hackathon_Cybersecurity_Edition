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
