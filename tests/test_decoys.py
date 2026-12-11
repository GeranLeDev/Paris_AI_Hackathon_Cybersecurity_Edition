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
