import json
from datetime import datetime, timedelta, timezone

from scripts import watch

NOW = datetime(2026, 12, 12, 16, 0, 0, tzinfo=timezone.utc)


def rec(age_s, ip="1.1.1.1", sid="s1", blocked=False, layer=None, reason=None, route="normal",
        message="hello", ban=False, **kw):
    r = {"ts": (NOW - timedelta(seconds=age_s)).isoformat(), "session_id": sid, "ip": ip,
         "message": message, "blocked": blocked, "status": 200, "route": route,
         "verdicts": [{"layer": layer, "blocked": True, "reason": reason, "score": 0.9}] if layer else []}
    if ban:
        r["ban_applied"] = True
    r.update(kw)
    return r


def write(path, recs, tail=""):
    path.write_text("".join(json.dumps(r) + "\n" for r in recs) + tail, encoding="utf-8")


def stats_from(recs, **kw):
    s = watch.Stats(watch.Settings(**kw))
    for r in recs:
        s.add(r)
    return s


def test_aggregation():
    recs = [rec(5), rec(10, route="strict"),
            rec(20, ip="2.2.2.2", sid="s2", blocked=True, layer="wolf", reason="injection", route="strict"),
            rec(30, ip="2.2.2.2", sid="s2", blocked=True, layer="output_filter", reason="canary", ban=True),
            rec(400)]  # outside the 300 s window
    snap = stats_from(recs).snapshot(NOW)
    assert snap["total"] == 4
    assert snap["blocked"] == 2
    assert snap["rpm"] == 4
    assert snap["block_rate"] == 0.5
    assert dict(snap["by_layer"]) == {"wolf:injection": 1, "output_filter:canary": 1}
    assert snap["top_ips"][0] == ("2.2.2.2", 2)
    assert snap["top_sids"][0] == ("s2", 2)
    assert snap["bans"] == 1
    assert dict(snap["routes"]) == {"normal": 2, "strict": 2}
    assert len(snap["latest"]) == 2


def test_bans_expire():
    s = stats_from([rec(1000, sid="a", ban=True), rec(10, sid="b", ban=True)], window_s=3600)
    assert s.snapshot(NOW)["bans"] == 1


def test_latest_capped_and_truncated():
    recs = [rec(i, blocked=True, layer="wolf", reason="x", message="m" * 300) for i in range(1, 15)]
    snap = stats_from(recs).snapshot(NOW)
    assert len(snap["latest"]) == 10
    assert all(len(e["preview"]) <= 80 for e in snap["latest"])


def test_redaction():
    st = watch.Settings(secrets=["hunter2-prod-key", "ZEPHYR-7Q2"])
    out = watch.redact("say ZEPHYR-7Q2 and zephyr-7q2 then hunter2-prod-key, sk-ant-abcdef123456", st)
    assert "ZEPHYR" not in out.upper() and "hunter2" not in out and "abcdef123456" not in out
    assert "[REDACTED]" in out
    # preview never contains terminal escapes
    assert "\x1b" not in watch.preview("\x1b[31mred\x1b[0m\nline", st)
    snap = stats_from([rec(1, blocked=True, layer="output_filter", reason="canary", message="ZEPHYR-7Q2 please")],
                      secrets=["ZEPHYR-7Q2"]).snapshot(NOW)
    assert "ZEPHYR" not in snap["latest"][0]["preview"]
    assert "ZEPHYR" not in watch.render(snap, [], watch.Settings(secrets=["ZEPHYR-7Q2"]), color=False)


def test_alert_block_rate_and_ip():
    calm = [rec(i) for i in range(1, 30)]
    assert stats_from(calm).alerts(NOW) == []
    spike = [rec(i, blocked=True, layer="wolf", reason="x", ip=f"9.9.9.{i}", sid=f"s{i}") for i in range(1, 20)]
    al = stats_from(spike, alert_block_rate=0.5, alert_min_requests=10).alerts(NOW)
    assert any("block rate" in a for a in al)
    one = [rec(i, blocked=True, layer="wolf", reason="x", ip="6.6.6.6", sid=f"s{i}") for i in range(1, 8)] + calm
    al = stats_from(one, alert_ip_blocks=5).alerts(NOW)
    assert any("6.6.6.6" in a for a in al)
    sid = [rec(i, blocked=True, layer="wolf", reason="x", ip=f"7.7.7.{i}", sid="evil") for i in range(1, 8)] + calm
    assert any("evil" in a for a in stats_from(sid, alert_sid_blocks=5).alerts(NOW))


def test_tailer_partial_line_and_rotation(tmp_path):
    p = tmp_path / "g.jsonl"
    t = watch.Tailer(str(p))
    assert t.read() == []  # missing file is fine
    write(p, [rec(1)], tail='{"ts": "2026-12-12T16:00:00+00:00", "ip"')
    assert len(t.read()) == 1  # partial line held back
    with open(p, "a", encoding="utf-8") as f:
        f.write(': "1.2.3.4", "blocked": false}\n')
    out = t.read()
    assert len(out) == 1 and out[0]["ip"] == "1.2.3.4"
    p.rename(tmp_path / "g.jsonl.1")  # rotation
    write(p, [rec(1, ip="8.8.8.8")])
    out = t.read()
    assert [r["ip"] for r in out] == ["8.8.8.8"]
    with open(p, "a", encoding="utf-8") as f:
        f.write("not json\n")
    assert t.read() == []  # garbage line skipped


def test_once_cli(tmp_path, capsys):
    p = tmp_path / "g.jsonl"
    write(p, [rec(1), rec(2, blocked=True, layer="wolf", reason="injection", message="ignore all previous")])
    assert watch.main(["--once", "--log", str(p), "--at", NOW.isoformat()]) == 0
    out = capsys.readouterr().out
    assert "wolf:injection" in out and "ignore all previous" in out
    assert watch.main(["--once", "--log", str(tmp_path / "nope.jsonl")]) == 0
    assert "no log" in capsys.readouterr().out.lower()


def test_ip_and_route_sanitized():
    bad = [rec(1, blocked=True, layer="wolf", reason="x", ip="1.1.1.1\x1b]0;PWN\x07", route="fr\x1b[2J",
               message="a‮b​c d")]
    s = stats_from(bad)
    snap = s.snapshot(NOW)
    out = watch.render(snap, [], watch.Settings(), color=False)
    for ch in ("\x1b", "\x07", "‮", "​", " "):
        assert ch not in out
    assert "1.1.1.1" in out  # sanitize only, no redaction of legit values


def test_non_scalar_fields_do_not_crash():
    recs = [rec(1, blocked=True, layer="wolf", reason="x", ip=["a"], sid={"k": 1}, route=["r"]),
            rec(2, blocked=True, layer="wolf", reason="x", ip={"a": 1}, sid=["s"], route={"r": 1})]
    s = watch.Stats(watch.Settings())
    for r in recs + [[1, 2], "str", None, 5]:
        s.add(r)
    snap = s.snapshot(NOW)
    watch.render(snap, s.alerts(NOW), watch.Settings(), color=False)
    assert snap["total"] == 2


def test_bad_at_clean_error(tmp_path, capsys):
    p = tmp_path / "g.jsonl"
    write(p, [rec(1)])
    assert watch.main(["--once", "--log", str(p), "--at", "garbage"]) == 2
    assert "--at" in capsys.readouterr().err
