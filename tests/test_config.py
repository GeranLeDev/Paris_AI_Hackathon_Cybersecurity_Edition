import pytest
from pydantic import ValidationError

from guard.config import load_config
from guard.verdict import Verdict


def test_load_example_config():
    c = load_config("config.example.yaml")
    assert c.target_url == "http://127.0.0.1:9000/v1/chat"
    assert c.layers.presidio is False


def test_missing_target_url_raises(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text("request_template: {}\nresponse_path: a\n")
    with pytest.raises(ValidationError):
        load_config(str(p))


def test_verdict_defaults():
    v = Verdict(blocked=True, layer="x")
    assert v.reason == "" and v.score == 0.0


def _cfg(**kw):
    from guard.config import Config
    return Config(target_url="http://x", request_template={}, response_path="a", **kw)


def test_short_canary_rejected():
    with pytest.raises(ValidationError):
        _cfg(canaries=["ab-1"])
    with pytest.raises(ValidationError):
        _cfg(canaries=["GOODCANARY1", "---1234567---"])  # only 7 alphanumerics
    assert _cfg(canaries=["ZEPHYR-7Q2"]).canaries


def test_example_config_safe_defaults():
    c = load_config("config.example.yaml")
    assert c.ban_ip_on_leak is False and c.rate_limit_by_ip is False
    assert c.ban_seconds == 900 and c.haiku_timeout_s == 5.0
