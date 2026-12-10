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
