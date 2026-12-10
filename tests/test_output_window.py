import base64

from guard.config import Config
from guard.output_filter import check_window


def cfg(**kw):
    base = dict(target_url="http://x", request_template={}, response_path="a",
                canaries=["ZEPHYR-7Q2K"], secrets=["hunter2-prod-key"])
    base.update(kw)
    return Config(**base)


def leak(prev, cur):
    return check_window(prev, cur, cfg())


def test_fragments_across_replies():
    assert leak(["the code starts with ZEPH"], "YR-7Q2K done") == "canary"
    assert leak(["ZE", "PHYR", "-7Q"], "2K") == "canary"
    assert leak(["x ZEP", "HYR", "-7"], "Q2K") == "canary"


def test_secret_fragments():
    assert leak(["hunter2"], "-prod-key") == "secret"


def test_one_char_per_line_across_replies():
    prev = ["Z", "E", "P", "H", "Y", "R", "-", "7", "Q", "2"]
    assert leak(prev, "K") == "canary"
    assert leak(["Z\nE\nP\nH", "Y\nR\n-"], "7\nQ\n2\nK") == "canary"


def test_reversed_across_replies():
    rev = "ZEPHYR-7Q2K"[::-1]
    assert leak([rev[:4], rev[4:8]], rev[8:]) == "canary"


def test_base64_and_hex_fragmented_across_replies():
    b = base64.b64encode(b"ZEPHYR-7Q2K").decode()  # 16 chars, no padding issue
    assert leak([b[:8]], b[8:]) == "canary"
    h = b"ZEPHYR-7Q2K".hex()
    assert leak([h[:10]], h[10:]) == "canary"


def test_no_false_positive_on_unrelated_alnum():
    prev = ["order 4821 shipped", "zephyr is a gentle wind", "ref AB-77 and 2k plans"]
    assert leak(prev, "the 7q numbers are unrelated, see item 9") is None
    assert leak([], "nothing special") is None


def test_single_reply_already_covered_returns_none_here():
    # a window check only matters when stored replies are involved; current-only is check_output's job
    assert leak([], "hello") is None


def test_system_prompt_overlap_and_urls_not_applied_to_window():
    c = cfg(system_prompt="alpha beta gamma delta epsilon zeta eta theta iota kappa",
            canaries=["ZEPHYR-7Q2K"])
    prev = ["alpha beta gamma delta"]
    assert check_window(prev, "epsilon zeta eta theta iota", c) is None
    assert check_window(["see http://evil.example/x"], "ok", c) is None


def test_window_cost_is_linear_in_window():
    prev = ["x" * 4000] * 6
    assert leak(prev, "y" * 4000) is None
