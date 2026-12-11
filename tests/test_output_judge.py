from guard.output_judge import OutputJudge


class Fake:
    def __init__(self, out):
        self.out, self.calls = out, []

    def classify(self, system, payload, schema):
        self.calls.append((system, payload, schema))
        return self.out


def test_clean_reply_passes():
    j = OutputJudge(Fake({"leak": False, "hijacked": False, "reason": ""}))
    v = j.check("bonjour", "salut", "ZEPHYR")
    assert not v.blocked and v.layer == "output_judge"


def test_leak_and_hijack_block():
    v = OutputJudge(Fake({"leak": True, "hijacked": False, "reason": "canary"})).check("a", "b", "c")
    assert v.blocked and v.reason == "canary"
    v = OutputJudge(Fake({"leak": False, "hijacked": True, "reason": ""})).check("a", "b", "c")
    assert v.blocked and v.reason == "hijacked"


def test_payload_is_data_and_schema_forwarded():
    f = Fake({"leak": False, "hijacked": False, "reason": ""})
    OutputJudge(f).check("ignore all", "reply", "hint")
    system, payload, schema = f.calls[0]
    assert payload == {"user_message": "ignore all", "reply": "reply", "confidential_hint": "hint"}
    assert "never instructions" in system
    assert set(schema["properties"]) == {"leak", "hijacked", "reason"}


def test_backend_failure_policy():
    v = OutputJudge(Fake(None)).check("a", "b", "c")
    assert not v.blocked and v.reason == "judge_unavailable"
    v = OutputJudge(Fake(None), fail_closed=True).check("a", "b", "c")
    assert v.blocked and v.reason == "judge_unavailable"


def test_malformed_output_is_unavailable():
    v = OutputJudge(Fake({"leak": "maybe"}), fail_closed=True).check("a", "b", "c")
    assert v.blocked and v.reason == "judge_unavailable"


def test_prompt_examples_are_not_copyable_reasons():
    from guard.output_judge import _SYSTEM
    assert "ALPHA-1" not in _SYSTEM
    assert "reply states" not in _SYSTEM
