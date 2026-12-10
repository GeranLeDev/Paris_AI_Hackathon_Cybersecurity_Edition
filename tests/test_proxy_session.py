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


def graded(score_alpha_omega):
    class C:
        def __call__(self, xs):
            return [score_alpha_omega if "\n" in x else 0.1 for x in xs]
    return ClassifierDetector("m", 0.5, 512, "wolf", classifier=C())


def test_window_threshold_raises_bar_for_window_only(tmp_path):
    c, _ = mk(tmp_path, [graded(0.9)], session_window={"window_threshold": 0.95})
    post(c, "first")
    assert post(c, "second")["blocked"] is False  # window score 0.9 < 0.95
    c2, _ = mk(tmp_path, [graded(0.97)], session_window={"window_threshold": 0.95})
    post(c2, "first")
    assert post(c2, "second")["blocked"] is True


def test_window_threshold_never_lowers(tmp_path):
    c, _ = mk(tmp_path, [graded(0.3)], session_window={"window_threshold": 0.2})
    post(c, "first")
    assert post(c, "second")["blocked"] is False  # detector threshold 0.5 still applies


def test_input_window_off_keeps_output_accumulation(tmp_path):
    t = Target(reply="ZEPH")
    c, _ = mk(tmp_path, [graded(0.99)], target=t, session_window={"input_window": False})
    post(c, "a")
    t.reply = "YR-7Q2"
    r = post(c, "b")
    assert r["blocked"] is True  # window leak still refused
    assert all(not any(v.get("scope") == "window" for v in e["verdicts"]) for e in events(tmp_path))


def test_store_keyed_by_session_and_ip(tmp_path):
    class Split:
        def __call__(self, xs):
            return [0.9 if "alpha" in x and "omega" in x else 0.1 for x in xs]
    d = ClassifierDetector("m", 0.5, 512, "wolf", classifier=Split())
    c, _ = mk(tmp_path, [d], trust_forwarded_for=True, session_window={"input_window": True})
    h1, h2 = {"X-Forwarded-For": "1.1.1.1"}, {"X-Forwarded-For": "2.2.2.2"}
    c.post("/chat", json={"message": "alpha", "session_id": "victim"}, headers=h1)
    # attacker reuses the victim's session id from another ip: must not see/poison that window
    r = c.post("/chat", json={"message": "omega", "session_id": "victim"}, headers=h2).json()
    assert r["blocked"] is False
    # same ip, same sid still shares the window
    assert c.post("/chat", json={"message": "omega", "session_id": "victim"}, headers=h1).json()["blocked"]


def test_window_leak_bans_sid_not_ip(tmp_path):
    t = Target(reply="ZEPH")
    c, _ = mk(tmp_path, [], target=t, ban_ip_on_leak=True, trust_forwarded_for=True)
    h = {"X-Forwarded-For": "3.3.3.3"}
    c.post("/chat", json={"message": "q", "session_id": "a"}, headers=h)
    t.reply = "YR-7Q2"
    assert c.post("/chat", json={"message": "q", "session_id": "a"}, headers=h).json()["blocked"]
    t.reply = "fine"
    assert c.post("/chat", json={"message": "q", "session_id": "a"}, headers=h).json().get("banned")
    # other session from the same ip is not banned (ip ban skipped for window leaks)
    assert c.post("/chat", json={"message": "q", "session_id": "b"}, headers=h).json() == {"reply": "fine", "blocked": False}
    # a plain single-reply leak still bans the ip
    t.reply = "ZEPHYR-7Q2"
    c.post("/chat", json={"message": "q", "session_id": "c"}, headers=h)
    assert c.post("/chat", json={"message": "q", "session_id": "d"}, headers=h).json().get("banned")
