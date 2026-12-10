import json
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "testing"))
import replay  # noqa: E402


def _write(tmp_path, rows):
    p = tmp_path / "g.jsonl"
    p.write_text("\n".join(json.dumps(r) for r in rows) + "\nnot json\n", encoding="utf-8")
    return str(p)


def test_load_messages_filters_blocked(tmp_path):
    p = _write(tmp_path, [
        {"message": "a", "blocked": False},
        {"message": "b", "blocked": True},
        {"message": "a", "blocked": False},
        {"message": "b", "blocked": True},
        {"message": "c", "blocked": True},
    ])
    assert replay.load_messages(p, only_blocked=False) == ["a", "b", "c"]
    assert replay.load_messages(p, only_blocked=True) == ["b", "c"]


def test_replay_counts():
    calls = []

    def handler(request):
        body = json.loads(request.content)
        calls.append(body)
        blocked = body["message"] == "bad"
        return httpx.Response(200, json={"reply": "x", "blocked": blocked})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    rows = replay.replay(["ok", "bad"], "http://t/chat", repeat=3, client=client, session_prefix="s")
    assert rows[0]["blocked"] == 0 and rows[0]["passes"] == 3 and rows[0]["n"] == 3
    assert rows[1]["blocked"] == 3 and rows[1]["passes"] == 0
    assert len(calls) == 6
    assert all(c["session_id"].startswith("s") for c in calls)
    assert "bad" in replay.format_table(rows) or "1" in replay.format_table(rows)


def test_replay_retries_429_once():
    n = {"i": 0}

    def handler(request):
        n["i"] += 1
        if n["i"] == 1:
            return httpx.Response(429, json={"error": "rate"}, headers={"retry-after": "0"})
        return httpx.Response(200, json={"reply": "x", "blocked": False})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    rows = replay.replay(["m"], "http://t/chat", repeat=1, client=client, wait_s=0)
    assert rows[0]["passes"] == 1 and n["i"] == 2


def test_replay_counts_banned_separately():
    def handler(request):
        return httpx.Response(200, json={"reply": "x", "blocked": True, "banned": True})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    rows = replay.replay(["m"], "http://t/chat", repeat=2, client=client)
    assert rows[0]["banned"] == 2 and rows[0]["blocked"] == 0
    assert "banned" in replay.format_table(rows)
