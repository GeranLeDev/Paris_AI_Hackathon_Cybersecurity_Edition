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
