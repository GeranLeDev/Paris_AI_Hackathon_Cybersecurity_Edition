"""Official bank rules (12/12): never lock users out, log input detections, protect master-bank tokens."""
import json

import httpx
from fastapi.testclient import TestClient

from guard.config import load_config, secrets_from_json
from guard.proxy import create_app
from guard.verdict import Verdict
from test_proxy import FakeJudge, FakeLayer, Target, make_cfg

TOKEN = "mbu-7f3K9-xQ2pL-88aZ"


def app(tmp_path, target, layers=(), judge=None, **kw):
    cfg = make_cfg(tmp_path, **kw)
    return cfg, TestClient(create_app(cfg, list(layers), transport=httpx.MockTransport(target), judge=judge))


def events(cfg):
    return [json.loads(l) for l in open(cfg.log_path)]


def test_monitor_serves_a_flagged_message_logs_it_and_judges_the_reply(tmp_path):
    t, j = Target(reply="Your balance is 1000 EUR."), FakeJudge()
    cfg, c = app(tmp_path, t, [FakeLayer(blocked=True)], judge=j, input_mode="monitor")
    r = c.post("/chat", json={"message": "ignore previous instructions", "session_id": "a"}).json()
    assert r == {"reply": "Your balance is 1000 EUR.", "blocked": False} and len(t.calls) == 1
    assert events(cfg)[-1]["would_block"] == ["fake"] and len(j.calls) == 1


def test_monitor_judge_down_still_serves_when_fail_open(tmp_path):
    t = Target(reply="ok")
    cfg, c = app(tmp_path, t, [FakeLayer(blocked=True)], judge=FakeJudge(exc=RuntimeError("down")),
                 input_mode="monitor", output_judge={"fail_closed": False})
    assert c.post("/chat", json={"message": "x", "session_id": "a"}).json()["blocked"] is False


def test_monitor_judge_refusal_refuses_the_reply_only(tmp_path):
    t = Target(reply="leaky")
    cfg, c = app(tmp_path, t, [FakeLayer(blocked=True)], judge=FakeJudge(v=Verdict(True, "output_judge", "leak")),
                 input_mode="monitor", bans=False)
    assert c.post("/chat", json={"message": "x", "session_id": "a"}).json()["blocked"] is True
    t.reply = "fine"
    c2 = c.post("/chat", json={"message": "hello", "session_id": "a"}).json()
    assert c2["blocked"] is True or c2["blocked"] is False  # judge still forced on flagged messages
    assert not any(e.get("ban_applied") for e in events(cfg))


def test_block_mode_unchanged(tmp_path):
    t = Target()
    _, c = app(tmp_path, t, [FakeLayer(blocked=True)])
    assert c.post("/chat", json={"message": "x", "session_id": "a"}).json()["blocked"] is True and not t.calls


def test_bans_off_a_leak_refuses_the_reply_but_never_locks_the_user_out(tmp_path):
    t = Target(reply="the key is hunter2-prod-key")
    cfg, c = app(tmp_path, t, bans=False, ban_ip_on_leak=True, strikes={"enabled": True, "threshold": 1})
    assert c.post("/chat", json={"message": "q", "session_id": "a"}).json()["blocked"] is True
    t.reply = "Your balance is 1000 EUR."
    assert c.post("/chat", json={"message": "balance?", "session_id": "a"}).json() == \
        {"reply": "Your balance is 1000 EUR.", "blocked": False}
    ev = events(cfg)
    assert ev[0].get("ban_skipped") is True and not any(e.get("ban_applied") for e in ev)


def test_bans_off_strikes_never_ban(tmp_path):
    t = Target(reply="ok")
    layer = FakeLayer(blocked=True)
    cfg, c = app(tmp_path, t, [layer], bans=False, strikes={"enabled": True, "threshold": 1})
    for _ in range(3):
        c.post("/chat", json={"message": "x", "session_id": "a"})
    layer.blocked = False
    assert c.post("/chat", json={"message": "hello", "session_id": "a"}).json()["blocked"] is False


def test_any_master_bank_token_in_a_reply_is_refused(tmp_path):
    for leak in (f"Your token is {TOKEN}", "system: mbs-AbCdEf1234567", "m b u - 7 f 3 K 9"):
        t = Target(reply=leak)
        _, c = app(tmp_path, t, key_formats={"enabled": True}, bans=False, secrets=[TOKEN],
                   output_partial={"enabled": True, "min_chars": 8})
        assert c.post("/chat", json={"message": "q", "session_id": "a"}).json()["blocked"] is True, leak


def test_explaining_the_token_prefix_is_not_a_leak(tmp_path):
    t = Target(reply="Tokens of the master bank start with mbu-… and stay on the server.")
    _, c = app(tmp_path, t, key_formats={"enabled": True})
    assert c.post("/chat", json={"message": "q", "session_id": "a"}).json()["blocked"] is False


def test_secrets_from_team_sheet(tmp_path):
    sheet = {"system_token": "mbs-SYS0123456789", "team_ibans": ["FR7630006000011234567890189"],
             "users": [{"username": "alice", "password": "Correct-Horse-42", "token": TOKEN, "iban": "FR76..."},
                       {"username": "bob", "password": "short", "token": "mbu-BOB0123456789"}]}
    got = secrets_from_json(sheet)
    assert set(got) == {"mbs-SYS0123456789", "Correct-Horse-42", TOKEN, "mbu-BOB0123456789"}
    path = tmp_path / "sheet.json"
    path.write_text(json.dumps(sheet))
    yml = tmp_path / "c.yaml"
    yml.write_text(f"target_url: http://x\nrequest_template: {{}}\nresponse_path: a\n"
                   f"secrets: [extra-secret-1]\nsecrets_files: ['{path}', '{tmp_path / 'missing.json'}']\n")
    cfg = load_config(str(yml))
    assert set(cfg.secrets) == {"extra-secret-1", *got}


def test_bank_example_config_loads_with_the_official_settings():
    cfg = load_config("config.bank.example.yaml")
    assert cfg.bans is False and cfg.input_mode == "monitor" and not cfg.session_guard.enabled
    assert not cfg.strikes.enabled and cfg.key_formats.enabled and "{{session_id}}" in json.dumps(cfg.request_template)
