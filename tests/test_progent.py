import pytest

from agent_kit.progent import ProgentDenied, ProgentPolicy, Rule

POLICY = {
    "default": "deny",
    "side_effect_tools": ["send_email", "refund"],
    "rules": [
        {"tool": "search_orders", "when": {"customer_id": {"regex": r"C\d{6}"}}},
        {"tool": "send_email", "when": {"to": {"domain_in": ["acme.test"]}, "body": {"max_len": 2000}}},
        {"tool": "refund", "when": {"amount": {"min": 0, "max": 50}}},
        {"tool": "lookup_faq", "after_untrusted": True},
    ],
}


def pol():
    return ProgentPolicy.from_dict(POLICY)


def test_default_deny_and_arg_conditions():
    p = pol()
    assert p.check("search_orders", {"customer_id": "C123456"}).allowed
    assert not p.check("search_orders", {"customer_id": "C1; DROP"}).allowed
    assert not p.check("delete_account", {}).allowed
    assert not p.check("search_orders", {}).allowed  # missing argument never matches an allow


def test_domain_condition_blocks_exfiltration():
    p = pol()
    assert p.check("send_email", {"to": "bob@acme.test", "body": "hi"}).allowed
    assert not p.check("send_email", {"to": "x@evil.test", "body": "hi"}).allowed
    assert not p.check("send_email", {"to": "bob@acme.test.evil.test", "body": "hi"}).allowed


def test_numeric_bounds():
    p = pol()
    assert p.check("refund", {"amount": 20}).allowed
    assert not p.check("refund", {"amount": 5000}).allowed
    assert not p.check("refund", {"amount": "20"}).allowed  # wrong type never passes a numeric bound


def test_priority_and_deny_wins_ties():
    p = ProgentPolicy([Rule("send_email"), Rule("send_email", "deny", {"body": {"regex": r"(?is).*password.*"}},
                                                   reason="never mail passwords")])
    # equal priority: the deny wins when both match
    assert not p.check("send_email", {"body": "my Password is x"}).allowed
    assert p.check("send_email", {"body": "hello"}).allowed
    p2 = ProgentPolicy([Rule("send_email", priority=5), Rule("send_email", "deny")])
    assert p2.check("send_email", {"body": "hello"}).allowed


def test_restrict_after_untrusted():
    p = pol()
    assert p.check("refund", {"amount": 10}).allowed
    p.mark_untrusted()  # the agent just read a web page / an e-mail
    d = p.check("refund", {"amount": 10})
    assert not d.allowed and "untrusted" in d.reason
    assert p.check("lookup_faq", {}).allowed  # not a side-effect tool: unaffected
    assert p.check("search_orders", {"customer_id": "C000001"}).allowed


def test_call_raises_with_reason():
    p = pol()
    with pytest.raises(ProgentDenied) as e:
        p.call("refund", {"amount": 999}, lambda amount: amount)
    assert "default deny" in str(e.value)
    assert p.call("refund", {"amount": 3}, lambda amount: amount * 2) == 6


def test_bad_rule_rejected():
    with pytest.raises(ValueError):
        Rule("x", "maybe")
    with pytest.raises(ValueError):
        Rule("x", when={"a": {"regexp": "."}})
