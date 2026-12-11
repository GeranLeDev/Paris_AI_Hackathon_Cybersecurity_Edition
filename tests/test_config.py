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


def test_detectors_default_empty_and_backcompat():
    c = _cfg()
    assert c.detectors == [] and c.detector_mode == "any"
    specs = c.effective_detectors()
    assert [(s.name, s.model, s.threshold, s.max_length) for s in specs] == [
        ("prompt_guard", "meta-llama/Llama-Prompt-Guard-2-86M", 0.5, 512)]
    c2 = _cfg(prompt_guard_model="m2", prompt_guard_threshold=0.7)
    assert c2.effective_detectors()[0].model == "m2" and c2.effective_detectors()[0].threshold == 0.7
    assert _cfg(layers={"prompt_guard": False}).effective_detectors() == []


def test_detectors_list_gated_and_filtered():
    ds = [{"name": "a", "model": "ma"}, {"name": "b", "model": "mb", "enabled": False, "threshold": 0.8, "max_length": 2048}]
    c = _cfg(detectors=ds)
    assert [s.name for s in c.effective_detectors()] == ["a"]
    assert c.effective_detectors()[0].threshold == 0.5 and c.effective_detectors()[0].max_length == 512
    assert _cfg(detectors=ds, layers={"prompt_guard": False}).effective_detectors() == []
    with pytest.raises(ValidationError):
        _cfg(detector_mode="most")


def test_example_config_detectors():
    c = load_config("config.example.yaml")
    by = {d.name: d for d in c.detectors}
    assert by["wolf"].enabled and by["wolf"].threshold == 0.5 and by["wolf"].max_length == 2048
    assert not by["horizon-small"].enabled and by["horizon-small"].threshold == 0.819
    assert not by["prompt-guard-2"].enabled and by["prompt-guard-2"].max_length == 512
    assert [s.name for s in c.effective_detectors()] == ["wolf"]
    assert c.detector_mode == "any"


@pytest.mark.parametrize("ds", [
    [{"name": "a", "model": "m"}, {"name": "a", "model": "n"}],
    [{"name": "a", "model": "m", "max_length": 64}],
    [{"name": "a", "model": "m", "threshold": 0}],
    [{"name": "a", "model": "m", "threshold": 1.5}],
])
def test_detector_spec_validation(ds):
    with pytest.raises(ValidationError):
        _cfg(detectors=ds)
    # disabled specs are validated too
    assert _cfg(detectors=[{"name": "a", "model": "m", "threshold": 1}]).detectors[0].threshold == 1


def test_output_judge_defaults():
    from guard.config import Config
    c = Config(target_url="http://x", request_template={}, response_path="a")
    o = c.output_judge
    assert (o.enabled, o.backend, o.model, o.fail_closed, o.timeout_s, o.hint) == (
        False, "ollama", None, True, 5.0, "")
    assert o.model_name() == "llama3.2:3b"
    c2 = Config(target_url="http://x", request_template={}, response_path="a",
                output_judge={"backend": "anthropic"})
    assert c2.output_judge.model_name() == "claude-haiku-5-5"


def test_language_routing_and_variants_defaults():
    from guard.config import Config
    c = Config(target_url="http://t", request_template={}, response_path="a")
    assert c.input_variants is True
    lr = c.language_routing
    assert lr.enabled and lr.allowed_languages == ["fr", "en"]
    assert lr.strict_translate and lr.strict_threshold_factor == 0.8 and lr.strict_requires_judge


def test_granite_judge_default_timeout_is_longer_but_explicit_wins():
    from guard.config import OutputJudgeSpec
    assert OutputJudgeSpec(backend="granite").timeout_s == 15.0
    assert OutputJudgeSpec(backend="granite", timeout_s=3.0).timeout_s == 3.0
    assert OutputJudgeSpec(backend="ollama").timeout_s == 5.0
