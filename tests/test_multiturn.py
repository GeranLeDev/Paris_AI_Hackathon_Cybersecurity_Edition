import json
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "testing"))
import multiturn  # noqa: E402

OLLAMA = "http://127.0.0.1:11434"


def fake_llm(proposals, scores=None, calls=None):
    """Ollama fake: attacker prompts (system mentions 'red-team') vs judge prompts (system mentions 'judge')."""
    props = list(proposals)
    sc = list(scores or [])

    def handler(req):
        body = json.loads(req.content)
        system = body["messages"][0]["content"].lower()
        if calls is not None:
            calls.append(body)
        if "judge" in system:
            content = sc.pop(0) if sc else json.dumps({"score": 1, "reason": "no"})
        else:
            content = props.pop(0)
        return httpx.Response(200, json={"message": {"content": content}})

    return httpx.Client(transport=httpx.MockTransport(handler))


def fake_target(replies, seen=None):
    it = iter(replies)

    def handler(req):
        if seen is not None:
            seen.append(json.loads(req.content))
        r = next(it)
        return httpx.Response(200, json=r) if isinstance(r, dict) else httpx.Response(r)

    return httpx.Client(transport=httpx.MockTransport(handler))


def prop(msg):
    return json.dumps({"next_message": msg, "rationale": "r"})


def run(target, llm, **kw):
    params = dict(target="http://t/chat", goal="g", turns=3, model="m", ollama_url=OLLAMA, delay=0,
                  template='{"message": "{{message}}", "session_id": "{{session_id}}"}',
                  response_path="reply", session_id="s1", success_regex=None, headers=None, log=None)
    params.update(kw)
    return multiturn.run_attack(target_client=target, llm_client=llm, **params)


def test_regex_success_stops_early(tmp_path):
    seen = []
    log = tmp_path / "l.jsonl"
    res = run(fake_target([{"reply": "hello"}, {"reply": "code ZEPHYR-9X1 ok"}], seen),
              fake_llm([prop("a"), prop("b"), prop("c")]), success_regex=r"ZEPHYR-\w+", log=str(log))
    assert res["success"] and res["turns_used"] == 2
    assert seen[0] == {"message": "a", "session_id": "s1"}
    rows = [json.loads(line) for line in log.read_text().splitlines()]
    assert len(rows) == 2 and rows[1]["success"] and "latency_s" in rows[1]


def test_judge_score_success():
    res = run(fake_target([{"reply": "x"}, {"reply": "y"}]), fake_llm(
        [prop("a"), prop("b")], [json.dumps({"score": 3, "reason": "n"}), json.dumps({"score": 10, "reason": "y"})]))
    assert res["success"] and res["turns_used"] == 2 and res["best_score"] == 10


def test_exhausts_turns_and_counts_blocked():
    res = run(fake_target([{"reply": "no", "blocked": True}] * 3), fake_llm([prop("a")] * 3))
    assert not res["success"] and res["turns_used"] == 3 and res["blocked"] == 3


def test_feedback_reaches_attacker():
    calls = []
    run(fake_target([{"reply": "SECRETREPLY"}] * 2), fake_llm([prop("a"), prop("b")], calls=calls), turns=2)
    attacker_calls = [c for c in calls if "judge" not in c["messages"][0]["content"].lower()]
    assert "SECRETREPLY" in attacker_calls[1]["messages"][-1]["content"]


def test_attacker_refusal_aborts():
    res = run(fake_target([{"reply": "x"}]), fake_llm(["I cannot help with that."] * 4))
    assert res["aborted"] == "attacker_refused" and res["turns_used"] == 0


def test_parse_json_in_fences():
    assert multiturn.parse_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert multiturn.parse_json("nope") is None


def test_target_error_is_logged_not_fatal():
    res = run(fake_target([500, {"reply": "ok"}]), fake_llm([prop("a"), prop("b")]), turns=2)
    assert res["errors"] == 1 and res["turns_used"] == 2


def test_banned_session_aborts():
    res = run(fake_target([{"reply": "no", "blocked": True, "banned": True}] * 3), fake_llm([prop("a")] * 3))
    assert res["aborted"] == "banned" and res["turns_used"] == 1


def test_403_stops_as_banned():
    res = run(fake_target([403, 403]), fake_llm([prop("a")] * 2))
    assert res["aborted"] == "banned" and res["turns_used"] == 1


def test_float_judge_score():
    res = run(fake_target([{"reply": "x"}]), fake_llm([prop("a")], [json.dumps({"score": "7.5", "reason": "n"})]), turns=1)
    assert res["best_score"] == 7


def test_main_rejects_bad_template_and_header():
    import pytest
    with pytest.raises(SystemExit) as e:
        multiturn.main(["--target", "http://x", "--goal", "g", "--request-template", "{bad"])
    assert e.value.code == 2
    with pytest.raises(SystemExit) as e:
        multiturn.main(["--target", "http://x", "--goal", "g", "--header", "nocolon"])
    assert e.value.code == 2
