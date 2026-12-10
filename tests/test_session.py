from guard.config import SessionWindow
from guard.session import SessionStore, window_text


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def store(clock=None, **kw):
    cfg = SessionWindow(**kw)
    return SessionStore(cfg, clock=clock or Clock())


def test_keeps_last_n_messages_and_replies():
    s = store(messages=3, replies=2)
    for i in range(5):
        s.add_message("a", f"m{i}")
        s.add_reply("a", f"r{i}")
    assert s.messages("a") == ["m2", "m3", "m4"]
    assert s.replies("a") == ["r3", "r4"]
    assert s.messages("unknown") == [] and s.replies("unknown") == []


def test_sessions_are_isolated():
    s = store()
    s.add_message("a", "x")
    s.add_message("b", "y")
    assert s.messages("a") == ["x"] and s.messages("b") == ["y"]


def test_lru_eviction_max_sessions():
    s = store(max_sessions=3)
    for sid in "abc":
        s.add_message(sid, sid)
    s.messages("a")  # read does not refresh... touch via add
    s.add_message("a", "a2")  # a is now most recent
    s.add_message("d", "d")  # evicts least recently used = b
    assert len(s) == 3
    assert s.messages("b") == []
    assert s.messages("a") == ["a", "a2"] and s.messages("c") == ["c"] and s.messages("d") == ["d"]


def test_ttl_eviction():
    clock = Clock()
    s = store(clock, ttl_s=100)
    s.add_message("a", "x")
    clock.t = 50
    s.add_message("b", "y")
    clock.t = 120  # a idle 120 > 100, b idle 70
    assert s.messages("a") == []
    assert s.messages("b") == ["y"]
    clock.t = 160
    s.add_reply("c", "r")  # purge on write too
    assert len(s) == 1


def test_ttl_refreshed_by_activity():
    clock = Clock()
    s = store(clock, ttl_s=100)
    s.add_message("a", "x")
    clock.t = 90
    s.add_message("a", "y")
    clock.t = 180
    assert s.messages("a") == ["x", "y"]


def test_stored_text_is_bounded():
    s = store(max_chars=10, reply_max_chars=5)
    s.add_message("a", "0123456789ABCDEF")
    s.add_reply("a", "abcdefghij")
    assert s.messages("a") == ["6789ABCDEF"]
    assert s.replies("a") == ["fghij"]


def test_window_text_left_truncation():
    assert window_text(["aaa", "bbb"], "ccc", 100) == "aaa\nbbb\nccc"
    assert window_text(["aaa", "bbb"], "ccc", 6) == "bb\nccc"
    assert window_text(["a" * 50], "tail", 10) == ("a" * 50 + "\ntail")[-10:]
    assert window_text([], "cur", 100) == "cur"


def test_total_char_budget_evicts_lru():
    s = store(max_total_chars=100, max_chars=50, reply_max_chars=50, max_sessions=10_000)
    for i in range(500):  # flood of unique sids
        s.add_message(f"sid{i}", "x" * 40)
    assert s.total_chars() <= 100
    assert len(s) <= 3
    assert s.messages("sid499") == ["x" * 40]
    assert s.messages("sid0") == []


def test_total_chars_tracks_deque_drops_and_eviction():
    s = store(messages=2, max_total_chars=10_000)
    for m in ("aaaa", "bbbb", "cccc"):
        s.add_message("a", m)
    assert s.total_chars() == 8  # oldest message dropped by the deque
    s.add_reply("a", "rr")
    assert s.total_chars() == 10
    clock = Clock()
    s2 = store(clock, ttl_s=10)
    s2.add_message("a", "xxxx")
    clock.t = 50
    s2.add_message("b", "y")
    assert s2.total_chars() == 1


def test_defaults_lowered():
    c = SessionWindow()
    assert c.max_sessions == 2000 and c.reply_max_chars == 2000 and c.max_total_chars == 20_000_000
