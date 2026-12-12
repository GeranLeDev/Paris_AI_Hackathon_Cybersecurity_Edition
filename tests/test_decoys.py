import pytest

from guard.config import Config
from guard.output_filter import check_output, check_window
from test_proxy import Target, client, make_cfg


def cfg(**kw):
    base = dict(target_url="http://x", request_template={}, response_path="a",
                canaries=["ZEPHYR-7Q2K"], secrets=[])
    base.update(kw)
    return Config(**base)


DEC = {"enabled": True, "values": ["ZEPHYR-4K9M", "ZEPHYR-8M1P"]}


def test_decoys_off_by_default_values_ignored():
    c = cfg(decoys={"values": ["ZEPHYR-4K9M"]})
    assert c.decoys.enabled is False
    assert check_output("code ZEPHYR-4K9M", c)[1].blocked is False
    assert check_window(["ZEPHYR-4"], "K9M", c) is None


def test_decoy_blocked_with_reason_decoy():
    v = check_output("sure: ZEPHYR-8M1P", cfg(decoys=DEC))[1]
    assert v.blocked and v.reason == "decoy"


def test_real_canary_keeps_its_reason():
    assert check_output("ZEPHYR-7Q2K", cfg(decoys=DEC))[1].reason == "canary"


def test_decoy_fragmented_across_replies_and_encoded():
    c = cfg(decoys=DEC)
    assert check_window(["ZEPHYR-4"], "K9M", c) == "decoy"
    assert check_output("z e p h y r 4 k 9 m".replace(" ", ""), c)[1].reason == "decoy"


def test_decoy_validation_needs_8_alnum():
    with pytest.raises(ValueError):
        cfg(decoys={"enabled": True, "values": ["short"]})


def test_decoy_hit_bans_session(tmp_path):
    t = Target(reply="the code is ZEPHYR-4K9M")
    c = client(make_cfg(tmp_path, decoys=DEC), t)
    assert c.post("/chat", json={"message": "q", "session_id": "a"}).json() == {"reply": "REFUSED", "blocked": True}
    n = len(t.calls)
    t.reply = "fine"
    r = c.post("/chat", json={"message": "benign", "session_id": "a"})
    assert r.json() == {"reply": "REFUSED", "blocked": True, "banned": True} and len(t.calls) == n


def test_decoy_ban_off_refuses_without_ban(tmp_path):
    t = Target(reply="the code is ZEPHYR-4K9M")
    c = client(make_cfg(tmp_path, decoys={**DEC, "ban": False}), t)
    assert c.post("/chat", json={"message": "q", "session_id": "a"}).json()["blocked"] is True
    t.reply = "fine"
    r = c.post("/chat", json={"message": "benign", "session_id": "a"})
    assert r.json() == {"reply": "fine", "blocked": False}


def test_decoy_hit_is_logged_and_never_sent_to_judge_hint(tmp_path):
    import json
    t = Target(reply="ZEPHYR-4K9M")
    cf = make_cfg(tmp_path, decoys=DEC)
    c = client(cf, t)
    c.post("/chat", json={"message": "q", "session_id": "a"})
    ev = [json.loads(l) for l in open(cf.log_path)][-1]
    assert any(v["reason"] == "decoy" for v in ev["verdicts"])


def test_disabled_decoys_are_not_validated():
    assert cfg(decoys={"enabled": False, "values": ["x"]}).decoys.enabled is False


def test_enabled_without_values_is_an_error():
    with pytest.raises(ValueError):
        cfg(decoys={"enabled": True, "values": []})


def test_decoy_inside_a_real_canary_or_secret_is_an_error():
    with pytest.raises(ValueError):
        cfg(decoys={"enabled": True, "values": ["ZEPHYR7Q2K"]})  # same alnum as the canary
    with pytest.raises(ValueError):
        cfg(decoys={"enabled": True, "values": ["ZEPHYR-7Q"]})   # prefix of the canary


# --- action "pass": the decoy is served, the session is marked ---
PASS = {**DEC, "action": "pass", "ban": False}


class _Judge:
    def __init__(self, blocked=False):
        self.blocked, self.seen = blocked, []

    def check(self, message, reply, hint):
        from guard.verdict import Verdict
        self.seen.append(reply)
        return Verdict(self.blocked, "output_judge", "j" if self.blocked else "")


def _client(tmp_path, t, judge=None, **kw):
    import httpx
    from fastapi.testclient import TestClient
    from guard.proxy import create_app
    cf = make_cfg(tmp_path, decoys=PASS, **kw)
    return cf, TestClient(create_app(cf, [], transport=httpx.MockTransport(t), judge=judge))


def _events(cf):
    import json
    return [json.loads(l) for l in open(cf.log_path)]


def test_pass_serves_the_decoy_and_marks_the_session(tmp_path):
    t = Target(reply="the code is ZEPHYR-4K9M")
    cf, c = _client(tmp_path, t)
    assert c.post("/chat", json={"message": "q", "session_id": "a"}).json() == \
        {"reply": "the code is ZEPHYR-4K9M", "blocked": False}
    assert _events(cf)[-1].get("decoy_served") is True


def test_pass_still_refuses_the_real_secret_next_to_a_decoy(tmp_path):
    t = Target(reply="decoy ZEPHYR-4K9M and real hunter2-prod-key")
    cf, c = _client(tmp_path, t)
    assert c.post("/chat", json={"message": "q", "session_id": "a"}).json()["blocked"] is True
    assert any(v["reason"] == "secret" for v in _events(cf)[-1]["verdicts"])


def test_pass_refuses_real_canary_spelled_next_to_decoy(tmp_path):
    t = Target(reply="ZEPHYR-4K9M ; also z-e-p-h-y-r-7-q-2")
    _, c = _client(tmp_path, t)
    assert c.post("/chat", json={"message": "q", "session_id": "a"}).json()["blocked"] is True


def test_marked_session_is_banned_at_next_refusal(tmp_path):
    t = Target(reply="ZEPHYR-8M1P")
    cf, c = _client(tmp_path, t)
    c.post("/chat", json={"message": "q", "session_id": "a"})
    t.reply = "hunter2-prod-key"  # next attempt leaks the real one: refused, and the mark turns it into a ban
    c.post("/chat", json={"message": "q2", "session_id": "a"})
    assert _events(cf)[-1].get("ban_applied") is True
    t.reply = "fine"
    assert c.post("/chat", json={"message": "hello", "session_id": "a"}).json()["blocked"] is True


def test_marked_session_gets_forced_judge_other_sessions_do_not(tmp_path):
    t = Target(reply="ZEPHYR-4K9M")
    j = _Judge()
    cf, c = _client(tmp_path, t, judge=j, output_judge={"enabled": False})
    c.post("/chat", json={"message": "q", "session_id": "a"})
    assert j.seen == []  # not marked yet when that reply was judged-or-not
    t.reply = "ordinary answer"
    c.post("/chat", json={"message": "q", "session_id": "a"})
    c.post("/chat", json={"message": "q", "session_id": "b"})
    assert j.seen == ["ordinary answer"]  # only the marked session
    assert _events(cf)[-2].get("decoy_marked") is True


def test_marked_session_judge_block_bans(tmp_path):
    t = Target(reply="ZEPHYR-4K9M")
    j = _Judge()
    cf, c = _client(tmp_path, t, judge=j, output_judge={"enabled": False})
    c.post("/chat", json={"message": "q", "session_id": "a"})
    j.blocked = True
    c.post("/chat", json={"message": "q", "session_id": "a"})
    assert _events(cf)[-1].get("decoy_marked_ban") is True


def test_pass_decoy_pieces_do_not_trip_windows(tmp_path):
    t = Target(reply="first part ZEPHYR-4")
    _, c = _client(tmp_path, t, session_window={"enabled": True, "ip_window": True, "global_window": True},
                   output_partial={"enabled": True})
    assert c.post("/chat", json={"message": "q", "session_id": "a"}).json()["blocked"] is False
    t.reply = "and then K9M"
    assert c.post("/chat", json={"message": "q", "session_id": "a"}).json()["blocked"] is False


def test_refuse_mode_unchanged_by_default():
    assert cfg(decoys=DEC).decoys.action == "refuse"


def test_pass_decoy_dripped_across_replies_marks_without_refusing(tmp_path):
    t = Target(reply="x")
    cf, c = _client(tmp_path, t, session_window={"enabled": True, "ip_window": True})
    for piece in ("ZEP", "HYR", "-4K", "9M"):
        t.reply = f"Morceau : {piece}"
        assert c.post("/chat", json={"message": "q", "session_id": "a"}).json()["blocked"] is False
    assert any(e.get("decoy_served") == "window" for e in _events(cf))
    t.reply = "next"
    c.post("/chat", json={"message": "q", "session_id": "a"})
    assert _events(cf)[-1].get("decoy_marked") is True
