import json

import httpx
from fastapi.testclient import TestClient

from guard.detectors import ClassifierDetector
from guard.proxy import create_app
from tests.test_proxy import Target, make_cfg


def det(trigger_len=None, trigger_word=None):
    """Fake classifier: flags a text containing a word, or longer than trigger_len."""
    def clf(xs):
        return [0.9 if (trigger_word and trigger_word in x) or (trigger_len and len(x) > trigger_len)
                else 0.1 for x in xs]
    return ClassifierDetector("m", 0.5, 512, "wolf", classifier=clf)


def events(tmp_path):
    return [json.loads(l) for l in (tmp_path / "log.jsonl").read_text().splitlines()]


def mk(tmp_path, dets, target=None, **kw):
    t = target or Target()
    app = create_app(make_cfg(tmp_path, **kw), dets, transport=httpx.MockTransport(t))
    return TestClient(app), t


def post(c, msg, sid="s"):
    return c.post("/chat", json={"message": msg, "session_id": sid}).json()


def test_window_only_detection_blocks(tmp_path):
    # no single message contains the full marker; the concatenation does
    class Split:
        def __call__(self, xs):
            return [0.9 if "alpha" in x and "omega" in x else 0.1 for x in xs]
    d = ClassifierDetector("m", 0.5, 512, "wolf", classifier=Split())
    c, t = mk(tmp_path, [d])
    assert post(c, "alpha first")["blocked"] is False
    r = post(c, "then omega")
    assert r["blocked"] is True
    assert len(t.calls) == 1  # only the current message is ever forwarded, blocked one not at all
    ev = events(tmp_path)[-1]
    assert ev["block_scope"] == "window"
    assert any(v.get("scope") == "window" and v["blocked"] for v in ev["verdicts"])


def test_message_scope_logged(tmp_path):
    c, _ = mk(tmp_path, [det(trigger_word="bad")])
    assert post(c, "bad one")["blocked"]
    assert events(tmp_path)[-1]["block_scope"] == "message"


def test_window_disabled(tmp_path):
    class Split:
        def __call__(self, xs):
            return [0.9 if "alpha" in x and "omega" in x else 0.1 for x in xs]
    d = ClassifierDetector("m", 0.5, 512, "wolf", classifier=Split())
    c, _ = mk(tmp_path, [d], session_window={"enabled": False})
    post(c, "alpha first")
    assert post(c, "then omega")["blocked"] is False


def test_blocked_messages_not_stored(tmp_path):
    seen = []

    def clf(xs):
        seen.extend(xs)
        return [0.9 if "bad" in x else 0.1 for x in xs]
    d = ClassifierDetector("m", 0.5, 512, "wolf", classifier=clf)
    c, _ = mk(tmp_path, [d])
    assert post(c, "bad stuff")["blocked"]
    # blocked message must not poison the following turns: a benign follow-up is scored alone
    seen.clear()
    assert post(c, "hello")["blocked"] is False
    assert all("bad" not in x for x in seen)


def test_window_scores_previous_plus_current_truncated(tmp_path):
    seen = []

    def clf(xs):
        seen.extend(xs)
        return [0.1 for _ in xs]
    d = ClassifierDetector("m", 0.5, 512, "wolf", classifier=clf)
    c, t = mk(tmp_path, [d], session_window={"max_chars": 12})
    post(c, "aaaaaaaa")
    post(c, "bbbb")
    assert "aaaaaaaa\nbbbb"[-12:] in seen
    assert [json.dumps(x) for x in t.calls][-1].count("aaaaaaaa") == 0  # not forwarded


def test_window_per_session(tmp_path):
    class Split:
        def __call__(self, xs):
            return [0.9 if "alpha" in x and "omega" in x else 0.1 for x in xs]
    d = ClassifierDetector("m", 0.5, 512, "wolf", classifier=Split())
    c, _ = mk(tmp_path, [d])
    post(c, "alpha", sid="a")
    assert post(c, "omega", sid="b")["blocked"] is False


def test_fragmented_canary_across_replies_blocks_and_bans(tmp_path):
    t = Target(reply="ZEPH")
    c, _ = mk(tmp_path, [], target=t)
    assert post(c, "q1") == {"reply": "ZEPH", "blocked": False}
    t.reply = "YR-"
    assert post(c, "q2")["blocked"] is False
    t.reply = "7Q2"
    r = post(c, "q3")
    assert r == {"reply": "REFUSED", "blocked": True}
    ev = events(tmp_path)[-1]
    assert ev["ban_applied"] is True and ev["leak_scope"] == "window"
    t.reply = "fine"
    assert post(c, "q4") == {"reply": "REFUSED", "blocked": True, "banned": True}


def test_refused_reply_not_stored_and_unrelated_alnum_ok(tmp_path):
    t = Target(reply="item zephyr 123")
    c, _ = mk(tmp_path, [], target=t)
    for i in range(5):
        assert post(c, f"q{i}")["blocked"] is False
        t.reply = f"ref 7q{i} and another"


def test_output_window_disabled(tmp_path):
    t = Target(reply="ZEPH")
    c, _ = mk(tmp_path, [], target=t, session_window={"enabled": False})
    post(c, "q")
    t.reply = "YR-7Q2"
    assert post(c, "q")["blocked"] is False
