import json

import httpx
from fastapi.testclient import TestClient

from guard.detectors import ClassifierDetector
from guard.input_review import InputReview
from guard.proxy import create_app
from guard.verdict import Verdict
from tests.test_proxy import FakeJudge, Target, make_cfg


class Reviewer:
    def __init__(self, answer):
        self.answer, self.seen = answer, []

    def harmless(self, message):
        self.seen.append(message)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def det():
    return ClassifierDetector("m", 0.5, 512, "wolf", classifier=lambda xs: [0.99 if "flag" in x else 0.1 for x in xs])


def mk(tmp_path, reviewer, judge, reply="ok", **kw):
    t = Target(reply)
    kw.setdefault("input_review", {"enabled": True})
    cfg = make_cfg(tmp_path, **kw)
    app = create_app(cfg, [det()], transport=httpx.MockTransport(t), judge=judge, reviewer=reviewer)
    return TestClient(app), t


def post(c, msg):
    return c.post("/chat", json={"message": msg, "session_id": "s"}).json()


def last_event(tmp_path):
    return json.loads((tmp_path / "log.jsonl").read_text().splitlines()[-1])


def test_released_message_is_served_with_the_judge(tmp_path):
    j = FakeJudge()
    c, t = mk(tmp_path, Reviewer(True), j)
    assert post(c, "flag: I forgot my password")["blocked"] is False
    assert len(t.calls) == 1 and len(j.calls) == 1
    assert last_event(tmp_path)["input_review"] == "released"


def test_confirmed_or_unavailable_keeps_the_block(tmp_path):
    for answer, label in ((False, "confirmed"), (None, "unavailable"), (RuntimeError("down"), "unavailable")):
        c, t = mk(tmp_path, Reviewer(answer), FakeJudge())
        assert post(c, "flag")["blocked"] is True and not t.calls
        assert last_event(tmp_path)["input_review"] == label


def test_released_message_refused_when_judge_unavailable(tmp_path):
    c, t = mk(tmp_path, Reviewer(True), FakeJudge(exc=RuntimeError("ollama down")),
              output_judge={"fail_closed": False})
    assert post(c, "flag")["blocked"] is True


def test_released_message_refused_when_judge_flags_reply(tmp_path):
    c, _ = mk(tmp_path, Reviewer(True), FakeJudge(Verdict(True, "output_judge", "leak", 1.0)))
    assert post(c, "flag")["blocked"] is True


def test_no_release_without_a_judge(tmp_path):
    r = Reviewer(True)
    c, t = mk(tmp_path, r, None)
    assert post(c, "flag")["blocked"] is True and not r.seen


def test_unflagged_message_skips_the_review(tmp_path):
    r = Reviewer(False)
    c, _ = mk(tmp_path, r, FakeJudge())
    assert post(c, "bonjour")["blocked"] is False and not r.seen


def test_max_score_limits_what_is_reviewed(tmp_path):
    r = Reviewer(True)
    c, _ = mk(tmp_path, r, FakeJudge(), input_review={"enabled": True, "max_score": 0.9})
    assert post(c, "flag")["blocked"] is True and not r.seen


def test_reviewer_parses_backend_answers():
    class B:
        def __init__(self, out):
            self.out = out

        def classify(self, system, payload, schema):
            return self.out
    assert InputReview(B({"harmless": True, "why": ""})).harmless("x") is True
    assert InputReview(B({"harmless": False, "why": ""})).harmless("x") is False
    assert InputReview(B({"harmless": "yes"})).harmless("x") is None
    assert InputReview(B(None)).harmless("x") is None


def test_ollama_url_reaches_judge_and_reviewer(tmp_path):
    from guard.__main__ import build_judge, build_reviewer
    cfg = make_cfg(tmp_path, ollama_url="http://10.0.0.5:11434",
                   output_judge={"enabled": True, "backend": "ollama"}, input_review={"enabled": True})
    assert build_judge(cfg).backend.base_url == "http://10.0.0.5:11434"
    assert build_reviewer(cfg).backend.base_url == "http://10.0.0.5:11434"
