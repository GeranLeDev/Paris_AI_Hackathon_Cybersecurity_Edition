import pytest
from pydantic import BaseModel

from agent_kit.policy import PolicyError, ToolPolicy


class Mail(BaseModel):
    to: str
    body: str


class Echo(BaseModel):
    text: str


def make(**kw):
    return ToolPolicy({"send_mail": Mail, "echo": Echo}, **kw)


def test_tool_not_in_plan():
    plan = make().plan(["echo"])
    with pytest.raises(PolicyError):
        plan.call("send_mail", {"to": "a@b.com", "body": "x"}, lambda a: a)


def test_bad_args():
    plan = make().plan(["echo"])
    with pytest.raises(PolicyError):
        plan.call("echo", {"nope": 1}, lambda a: a)


def test_domain_not_allowed():
    plan = make(allowed_domains=["example.com"]).plan(["send_mail"])
    with pytest.raises(PolicyError):
        plan.call("send_mail", {"to": "x@evil.com", "body": "hi"}, lambda a: a)
    with pytest.raises(PolicyError):
        plan.call("send_mail", {"to": "x@notexample.com", "body": "hi"}, lambda a: a)
    with pytest.raises(PolicyError):
        make().plan(["echo"]).call("echo", {"text": "http://a.com/x"}, lambda a: a)


def test_confirm_required():
    plan = make(confirm={"echo"}).plan(["echo"])
    with pytest.raises(PolicyError):
        plan.call("echo", {"text": "hi"}, lambda a: a)
    assert plan.call("echo", {"text": "hi"}, lambda a: a.text, confirmed=True) == "hi"


def test_allowed_call_runs():
    plan = make(allowed_domains=["example.com"]).plan(["send_mail", "echo"])
    assert plan.call("send_mail", {"to": "x@api.example.com", "body": "see https://example.com/a"}, lambda a: a.to) == "x@api.example.com"


@pytest.mark.parametrize("text", [
    "http://evil.com\\@example.com",
    '"a@example.com"@evil.com',
    "a@localhost",
    "a@evil",
    "http://evil.com?x=example.com",
    "http://example.com.evil.com/",
    "http://example.com@evil.com/",
    "a@example.com@evil.com",
    "mail me at a@evil.com please",
])
def test_domain_bypasses_rejected(text):
    plan = make(allowed_domains=["example.com"]).plan(["echo"])
    with pytest.raises(PolicyError):
        plan.call("echo", {"text": text}, lambda a: a)


@pytest.mark.parametrize("text", [
    "HTTPS://EXAMPLE.COM/x", "a@EXAMPLE.com", "http://example.com:8080/p?q=1",
])
def test_allowed_variants(text):
    plan = make(allowed_domains=["example.com"]).plan(["echo"])
    assert plan.call("echo", {"text": text}, lambda a: a.text) == text


def test_nested_values_checked():
    class Nested(BaseModel):
        items: list[dict[str, str]]

    plan = ToolPolicy({"n": Nested}, allowed_domains=["example.com"]).plan(["n"])
    with pytest.raises(PolicyError):
        plan.call("n", {"items": [{"u": "http://evil.com/"}]}, lambda a: a)
    assert plan.call("n", {"items": [{"u": "http://example.com/"}]}, lambda a: 1) == 1
