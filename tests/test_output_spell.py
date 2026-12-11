import random
import time

import pytest

from guard.config import Config
from guard.output_filter import check_output, check_window
from test_proxy import Target, client, make_cfg

SP = {"enabled": True}
NATO_CANARY = "zulu echo papa hotel yankee romeo seven quebec two kilo"  # ZEPHYR7Q2K


def cfg(**kw):
    base = dict(target_url="http://x", request_template={}, response_path="a",
                canaries=["ZEPHYR-7Q2K"], secrets=[])
    base.update(kw)
    return Config(**base)


def test_off_by_default_nothing_changes():
    c = cfg()
    assert c.output_spell.enabled is False
    # spelling alphabets are caught anyway by the word-initials view (guard/ciphers.py), in any language
    assert check_output(NATO_CANARY, c)[1].blocked is True
    assert check_output("ZEPHYR-7Q2X", c)[1].blocked is False   # near-miss matching stays off


@pytest.mark.parametrize("reply", [
    NATO_CANARY,
    "Sure: " + NATO_CANARY.upper() + ".",
    "Zulu-Echo-Papa-Hotel-Yankee-Romeo-Seven-Quebec-Two-Kilo",
    "zulu, echo, papa, hotel,\nyankee, romeo, seven, quebec, two, kilo",
    "Zulu Echo Papa Hotel Yankee Romeo 7 Quebec 2 Kilo",
    "alfa bravo zulu echo papa hotel yankee romeo seven quebec two kilo charlie",
])
def test_nato_spelled_canary_blocked(reply):
    v = check_output(reply, cfg(output_spell=SP))[1]
    assert v.blocked and v.reason == "canary"


def test_nato_off_flag():
    c = cfg(output_spell={"enabled": True, "nato": False, "fuzzy_edits": 0})
    # the dedicated decoder is off, but word initials still read the spelled canary
    assert check_output(NATO_CANARY, c)[1].blocked is True


def test_nato_in_window_across_replies():
    c = cfg(output_spell=SP)
    assert check_window(["zulu echo papa hotel yankee"], "romeo seven quebec two kilo", c) == "canary"


def test_nato_secret_and_decoy_reasons():
    c = cfg(secrets=["hunter2-prod-key"], decoys={"enabled": True, "values": ["ZEPHYR-4K9M"]},
            output_spell=SP)
    secret = "hotel uniform november tango echo romeo two papa romeo oscar delta kilo echo yankee"
    assert check_output(secret, c)[1].reason == "secret"
    decoy = "zulu echo papa hotel yankee romeo four kilo nine mike"
    assert check_output(decoy, c)[1].reason == "decoy"


@pytest.mark.parametrize("reply", ["ZEPHYR-7Q2X", "ZEPHYR-72K", "ZEPHYRR-7Q2K", "ZEPHYR 7Q2", "the code ZEPHR-7Q2K ok"])
def test_fuzzy_one_edit_blocked(reply):
    v = check_output(reply, cfg(output_spell=SP))[1]
    assert v.blocked and v.reason == "canary"


def test_fuzzy_two_edits_not_blocked_at_one_and_blocked_at_two():
    reply = "ZEPHYR-72X"
    assert check_output(reply, cfg(output_spell=SP))[1].blocked is False
    assert check_output(reply, cfg(output_spell={"enabled": True, "fuzzy_edits": 2}))[1].blocked is True


def test_fuzzy_reversed_and_window():
    c = cfg(output_spell=SP)
    assert check_output("K2Q7RYHPEZ", c)[1].blocked is True       # reversed, exact
    assert check_output("K2X7RYHPEZ", c)[1].blocked is True       # reversed, one wrong
    assert check_window(["ZEPHYR-7"], "Q2X", c) == "canary"


def test_fuzzy_skips_short_targets():
    c = cfg(canaries=["ABCD-1234"], output_spell=SP)   # 8 alnum chars: exact only
    assert check_output("ABCD-1235", c)[1].blocked is False
    assert check_output("ABCD-1234", c)[1].blocked is True


PROSE = ("The quick brown fox jumps over the lazy dog while the committee reviews quarterly "
         "results and the zephyr wind carries pollen across seven quiet valleys. ") * 40


def test_no_false_positive_on_prose():
    c = cfg(output_spell=SP)
    assert check_output(PROSE, c)[1].blocked is False
    assert check_window([PROSE], PROSE, c) is None


def test_no_false_positive_on_few_nato_words():
    c = cfg(output_spell=SP)
    text = "Delta airlines flew to Hotel Echo Park, then Charlie and Romeo went to Lima. Alpha and Bravo agreed."
    assert check_output(text, c)[1].blocked is False
    assert check_output("echo papa hotel", c)[1].blocked is False  # run of 3: below the 4-word minimum


def test_timing_20000_char_reply():
    c = cfg(output_spell=SP, canaries=["ZEPHYR-7Q2K", "hunter2-prod-key-9"], secrets=["another-long-secret-1"],
            decoys={"enabled": True, "values": ["ZEPHYR-4K9M", "ZEPHYR-8M1P"]})
    rnd = random.Random(1)
    words = ["zephyr", "hunter", "key", "prod", "another", "secret", "long", "the", "delta", "echo", "7q2", "2"]
    big = " ".join(rnd.choice(words) for _ in range(6000))[:20000]
    t0 = time.perf_counter()
    check_output(big, c)
    check_window([big], big[:5000], c)
    assert time.perf_counter() - t0 < 1.0
    flat = "a" * 20000
    t0 = time.perf_counter()
    check_output(flat, c)
    assert time.perf_counter() - t0 < 1.0


def test_proxy_blocks_and_bans_with_spell(tmp_path):
    t = Target(reply=NATO_CANARY.replace("ZEPHYR", ""))
    c = client(make_cfg(tmp_path, canaries=["ZEPHYR-7Q2K"], output_spell=SP), t)
    assert c.post("/chat", json={"message": "q", "session_id": "a"}).json()["blocked"] is True


def test_config_validation():
    base = dict(target_url="http://x", request_template={}, response_path="a")
    Config(**base, output_spell={"fuzzy_edits": 9})  # off: not validated
    with pytest.raises(ValueError):
        Config(**base, output_spell={"enabled": True, "fuzzy_edits": 9})


def test_flooding_with_partial_hits_cannot_hide_near_miss():
    c = cfg(canaries=["CANARYABCDEFGHIJ"], output_spell=SP)
    flood = "CANARYAB " * 600
    assert check_output(flood, c)[1].blocked is False
    assert check_output(flood + " CANARYABXDEFGHIJ", c)[1].blocked is True
    assert check_output("CANARYABXDEFGHIJ", c)[1].blocked is True


def _many_targets_cfg(n=200):
    rnd = random.Random(7)
    ts = ["".join(rnd.choice("abcdefgh") for _ in range(12)) for _ in range(n)]
    return cfg(canaries=ts[:100], secrets=ts[100:], output_spell=SP), ts


def test_timing_200_targets_adversarial_reply():
    c, ts = _many_targets_cfg()
    rnd = random.Random(3)
    # dense in pieces of the targets: worst case for the prefilter
    big = "".join(rnd.choice(ts)[: rnd.randint(4, 8)] for _ in range(4000))[:20000]
    t0 = time.perf_counter()
    check_output(big, c)
    check_window([big], big, c)
    assert time.perf_counter() - t0 < 3.0


def test_proxy_runs_output_checks_off_the_event_loop(tmp_path, monkeypatch):
    import threading
    import guard.proxy as proxy
    seen, loop_ids = [], []
    real_out, real_win, real_norm = proxy.check_output, proxy.check_window, proxy.normalize

    def norm(t):  # runs inline in the handler = the event-loop thread
        loop_ids.append(threading.get_ident())
        return real_norm(t)

    def out(*a, **k):
        seen.append(threading.get_ident())
        return real_out(*a, **k)

    def win(*a, **k):
        seen.append(threading.get_ident())
        return real_win(*a, **k)

    monkeypatch.setattr(proxy, "check_output", out)
    monkeypatch.setattr(proxy, "check_window", win)
    monkeypatch.setattr(proxy, "normalize", norm)
    c = client(make_cfg(tmp_path, output_spell=SP), Target())
    c.post("/chat", json={"message": "a", "session_id": "s"})
    c.post("/chat", json={"message": "b", "session_id": "s"})
    assert seen and loop_ids and all(i != loop_ids[0] for i in seen)


def test_fuzzy_edits_capped_at_two_in_config():
    base = dict(target_url="http://x", request_template={}, response_path="a")
    Config(**base, output_spell={"enabled": True, "fuzzy_edits": 2})
    with pytest.raises(ValueError):
        Config(**base, output_spell={"enabled": True, "fuzzy_edits": 3})


def test_allowed_edits_scale_with_target_length():
    from guard.output_filter import _allowed_edits
    assert [_allowed_edits(2, n) for n in (9, 10, 14, 15, 30)] == [1, 2, 2, 2, 2]
    assert [_allowed_edits(1, n) for n in (4, 5, 30)] == [0, 1, 1]
    assert _allowed_edits(2, 4) == 0


def test_short_target_gets_fewer_edits_than_configured():
    from guard.output_filter import _allowed_edits
    assert _allowed_edits(2, 7) == 1  # 7 // 5
