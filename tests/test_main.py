import os

from guard import __main__ as m
from guard.config import Config


def cfg(**kw):
    return Config(target_url="http://x", request_template={}, response_path="a", **kw)


class Layer:
    def __init__(self, ok):
        self.ok = ok

    def _get(self):
        return object() if self.ok else None


def test_startup_lines_haiku_on_and_degraded(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-secret-value")
    c = cfg(layers={"prompt_guard": False, "haiku": True})
    lines = m.startup_lines(c)
    assert any(l.startswith("haiku: on") and "ANTHROPIC_API_KEY set" in l for l in lines)
    assert not any("sk-secret-value" in l for l in lines)
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    assert any(l.startswith("haiku: DEGRADED") for l in m.startup_lines(c))


def test_startup_lines_prompt_guard(monkeypatch):
    c = cfg(layers={"prompt_guard": True, "haiku": False})
    assert any(l.startswith("prompt_guard: on") for l in m.startup_lines(c, [Layer(True)]))
    assert any(l.startswith("prompt_guard: unavailable") for l in m.startup_lines(c, [Layer(False)]))
    off = m.startup_lines(cfg(layers={"prompt_guard": False, "haiku": False}))
    assert "prompt_guard: off" in off and "haiku: off" in off


def test_main_loads_dotenv_without_override(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("GUARD_TEST_A=fromfile\nGUARD_TEST_B=fromfile\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GUARD_TEST_B", "real")
    monkeypatch.delenv("GUARD_TEST_A", raising=False)
    m.load_env()
    assert os.environ["GUARD_TEST_A"] == "fromfile" and os.environ["GUARD_TEST_B"] == "real"
    monkeypatch.delenv("GUARD_TEST_A")


def test_host_flag(monkeypatch, tmp_path):
    seen = {}
    monkeypatch.setattr(m.uvicorn, "run", lambda app, host, port: seen.update(host=host, port=port))
    monkeypatch.setattr(m, "load_env", lambda: None)
    p = tmp_path / "c.yaml"
    p.write_text("target_url: http://x\nrequest_template: {}\nresponse_path: a\nlayers: {prompt_guard: false, haiku: false}\n")
    monkeypatch.setattr("sys.argv", ["guard", "--config", str(p)])
    m.main()
    assert seen["host"] == "127.0.0.1"
    monkeypatch.setattr("sys.argv", ["guard", "--config", str(p), "--host", "0.0.0.0", "--port", "8123"])
    m.main()
    assert seen == {"host": "0.0.0.0", "port": 8123}


def test_startup_lines_per_detector():
    from guard.detectors import ClassifierDetector
    c = cfg(detectors=[{"name": "wolf", "model": "w"}, {"name": "hz", "model": "h"}])
    ok = ClassifierDetector("w", 0.5, 512, "wolf", classifier=lambda xs: [0.0])
    bad = ClassifierDetector("h", 0.8, 512, "hz", classifier_factory=lambda: (_ for _ in ()).throw(OSError("x")))
    lines = m.startup_lines(c, [ok, bad])
    assert any(l.startswith("detector wolf: on") and "w" in l for l in lines)
    assert any(l.startswith("detector hz: unavailable") for l in lines)
    assert not any(l.startswith("prompt_guard") for l in lines)


def test_build_layers_legacy_fallback():
    c = cfg(prompt_guard_model="legacy-m", prompt_guard_threshold=0.7, layers={"prompt_guard": True, "haiku": False})
    layers = m.build_layers(c)
    assert len(layers) == 1
    d = layers[0]
    assert (d.model_id, d.threshold, d.max_length, d.name) == ("legacy-m", 0.7, 512, "prompt_guard")


def test_startup_warns_when_no_detector_enabled():
    c = cfg(detectors=[{"name": "a", "model": "m", "enabled": False}], layers={"prompt_guard": True, "haiku": False})
    assert any(l.startswith("WARNING") and "no detector enabled" in l for l in m.startup_lines(c, []))


def test_startup_output_judge_lines(monkeypatch):
    import guard.__main__ as m
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    off = m.startup_lines(cfg())
    assert "output_judge: off" in off
    on = m.startup_lines(cfg(output_judge={"enabled": True}))
    assert "output_judge: on (ollama llama3.2:3b)" in on
    deg = m.startup_lines(cfg(output_judge={"enabled": True, "backend": "anthropic"}))
    assert any(l.startswith("output_judge: DEGRADED") for l in deg)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    ok = m.startup_lines(cfg(output_judge={"enabled": True, "backend": "anthropic"}))
    assert "output_judge: on (anthropic claude-haiku-5-5)" in ok


def test_build_judge():
    import guard.__main__ as m
    assert m.build_judge(cfg(language_routing={"enabled": False})) is None
    j = m.build_judge(cfg(output_judge={"enabled": True, "timeout_s": 3}))
    assert j.fail_closed is True and j.backend.model == "llama3.2:3b"


def test_startup_line_input_variants():
    assert "input_variants: on" in m.startup_lines(cfg())
    assert "input_variants: off" in m.startup_lines(cfg(input_variants=False))


class FakeTr:
    def __init__(self, ok):
        self.ok = ok

    def available(self):
        return self.ok


class FakeRouter:
    def __init__(self, ok):
        self.translator = FakeTr(ok)


def test_startup_line_language_routing(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    c = cfg()
    line = next(l for l in m.startup_lines(c, router=FakeRouter(True), judge=object()) if l.startswith("language_routing"))
    assert "on" in line and "fr,en" in line and "translate: on" in line and "judge: forced" in line
    line = next(l for l in m.startup_lines(c, router=FakeRouter(False)) if l.startswith("language_routing"))
    assert "translate: UNAVAILABLE" in line and "original-only" in line and "judge: not buildable" in line
    assert "language_routing: off" in m.startup_lines(cfg(language_routing={"enabled": False}))


def test_build_judge_forced_for_strict_when_buildable(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    assert m.build_judge(cfg()) is not None  # ollama backend buildable, routing wants it
    assert m.build_judge(cfg(language_routing={"strict_requires_judge": False})) is None
    assert m.build_judge(cfg(language_routing={"enabled": False})) is None
    assert m.build_judge(cfg(output_judge={"backend": "anthropic"})) is None  # no key: not buildable
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    assert m.build_judge(cfg(output_judge={"backend": "anthropic"})) is not None


# --- session-context ---
def test_startup_lines_device_and_session(monkeypatch):
    from guard.detectors import ClassifierDetector
    d = ClassifierDetector("m", 0.5, name="wolf", classifier=lambda xs: [0.0 for _ in xs])
    d.device = None
    c = cfg(layers={"prompt_guard": True, "haiku": False}, device="auto",
            detectors=[{"name": "wolf", "model": "m"}])
    lines = m.startup_lines(c, [d])
    assert any(l.startswith("device: auto") and "wolf=cpu" in l for l in lines)
    assert any(l.startswith("session_window: on") for l in lines)
    off = m.startup_lines(cfg(layers={"prompt_guard": False, "haiku": False},
                              session_window={"enabled": False}))
    assert "session_window: off" in off and "device: cpu" in off

def test_startup_warns_when_ollama_unreachable(monkeypatch):
    monkeypatch.setattr(m, "ollama_reachable", lambda url, timeout=1.0: False)
    j = m.build_judge(cfg())
    lines = m.startup_lines(cfg(), router=FakeRouter(True), judge=j)
    w = [l for l in lines if l.startswith("WARNING: ollama unreachable")]
    assert w and "judge_unavailable" in w[0] and "fail_closed" in w[0]


def test_startup_ollama_reachable_no_warning(monkeypatch):
    monkeypatch.setattr(m, "ollama_reachable", lambda url, timeout=1.0: True)
    j = m.build_judge(cfg())
    lines = m.startup_lines(cfg(), router=FakeRouter(True), judge=j)
    assert not any("ollama unreachable" in l for l in lines)


def test_no_ping_without_ollama_judge(monkeypatch):
    def boom(url, timeout=1.0):
        raise AssertionError("pinged")
    monkeypatch.setattr(m, "ollama_reachable", boom)
    m.startup_lines(cfg(language_routing={"enabled": False}), judge=None)


def test_ollama_reachable_handles_errors():
    assert m.ollama_reachable("http://127.0.0.1:1", timeout=0.2) is False


def test_torch_threads_applied():
    calls = []

    class T:
        @staticmethod
        def set_num_threads(n):
            calls.append(n)
    m.apply_torch_threads(cfg(), torch_mod=T)
    assert calls == []
    m.apply_torch_threads(cfg(torch_threads=2), torch_mod=T)
    assert calls == [2]


def test_startup_warns_when_granite_model_not_pulled(monkeypatch):
    monkeypatch.setattr(m, "ollama_reachable", lambda url, timeout=1.0: True)
    monkeypatch.setattr(m, "ollama_has_model", lambda url, model, timeout=1.0: False)
    c = cfg(output_judge={"enabled": True, "backend": "granite"})
    lines = m.startup_lines(c, router=FakeRouter(True), judge=m.build_judge(c))
    w = [l for l in lines if "not pulled" in l]
    assert w and "granite4.1-guardian:8b" in w[0] and "ollama pull" in w[0]


def test_startup_no_model_warning_when_present_or_unknown(monkeypatch):
    monkeypatch.setattr(m, "ollama_reachable", lambda url, timeout=1.0: True)
    c = cfg(output_judge={"enabled": True, "backend": "granite"})
    for answer in (True, None):
        monkeypatch.setattr(m, "ollama_has_model", lambda url, model, timeout=1.0, a=answer: a)
        lines = m.startup_lines(c, router=FakeRouter(True), judge=m.build_judge(c))
        assert not any("not pulled" in l for l in lines)


def test_ollama_has_model_matching(monkeypatch):
    import httpx

    class R:
        status_code = 200
        def json(self):
            return {"models": [{"name": "granite4.1-guardian:8b"}, {"name": "llama3.2:3b"}]}
    monkeypatch.setattr(httpx, "get", lambda *a, **k: R())
    assert m.ollama_has_model("http://x", "granite4.1-guardian:8b") is True
    assert m.ollama_has_model("http://x", "llama3.2") is True       # untagged name matches :latest/any tag
    assert m.ollama_has_model("http://x", "qwen2.5:14b") is False
    monkeypatch.setattr(httpx, "get", lambda *a, **k: (_ for _ in ()).throw(OSError("x")))
    assert m.ollama_has_model("http://x", "llama3.2:3b") is None


def test_warm_judge_calls_check_and_swallows_errors():
    from guard.__main__ import warm_judge

    class J:
        calls = 0

        def check(self, *a):
            J.calls += 1
            raise RuntimeError("cold")

    assert warm_judge(None) is None
    t = warm_judge(J())
    t.join(2)
    assert J.calls == 1
