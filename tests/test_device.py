import sys
import types

import pytest

from guard import device as dev
from guard.detectors import ClassifierDetector, _build_pipeline


def fake_torch(mps):
    return types.SimpleNamespace(backends=types.SimpleNamespace(
        mps=types.SimpleNamespace(is_available=lambda: mps)))


def test_resolve_device():
    assert dev.resolve_device("cpu", fake_torch(True)) == "cpu"
    assert dev.resolve_device("mps", fake_torch(False)) == "mps"
    assert dev.resolve_device("auto", fake_torch(True)) == "mps"
    assert dev.resolve_device("auto", fake_torch(False)) == "cpu"


def test_resolve_auto_without_torch_backend_attr():
    assert dev.resolve_device("auto", types.SimpleNamespace()) == "cpu"


class FakePipe:
    calls = []

    def __init__(self, device, fail_on):
        self.device, self.fail_on = device, fail_on
        self.tokenizer = types.SimpleNamespace(encode=lambda t, add_special_tokens=False: [1],
                                               decode=lambda ids: "x")

    def __call__(self, chunks):
        if self.device == "mps" and self.fail_on == "infer":
            raise RuntimeError("mps op not implemented")
        return [[{"label": "LABEL_1", "score": 0.8}] for _ in chunks]


def patch_pipeline(monkeypatch, fail_on=None):
    built = []

    def pipeline(task, model, device="cpu", **kw):
        built.append(device)
        if device == "mps" and fail_on == "load":
            raise RuntimeError("mps load failure")
        return FakePipe(device, fail_on)
    monkeypatch.setitem(sys.modules, "transformers", types.SimpleNamespace(pipeline=pipeline))
    monkeypatch.setitem(sys.modules, "torch", fake_torch(True))
    return built


def test_pipeline_uses_requested_device(monkeypatch):
    built = patch_pipeline(monkeypatch)
    clf = _build_pipeline("m", 512, "auto")
    assert built == ["mps"] and clf.device == "mps"
    assert clf(["hi"]) == [0.8]


def test_mps_load_failure_falls_back_to_cpu(monkeypatch, caplog):
    built = patch_pipeline(monkeypatch, fail_on="load")
    clf = _build_pipeline("m", 512, "mps")
    assert built == ["mps", "cpu"] and clf.device == "cpu"
    assert any("falling back to cpu" in r.getMessage() for r in caplog.records)


def test_mps_inference_failure_falls_back_to_cpu(monkeypatch):
    built = patch_pipeline(monkeypatch, fail_on="infer")
    clf = _build_pipeline("m", 512, "mps")
    assert clf(["hi"]) == [0.8]
    assert clf.device == "cpu" and built[-1] == "cpu"


def test_cpu_failure_not_masked(monkeypatch):
    def pipeline(*a, **k):
        raise OSError("no model")
    monkeypatch.setitem(sys.modules, "transformers", types.SimpleNamespace(pipeline=pipeline))
    monkeypatch.setitem(sys.modules, "torch", fake_torch(False))
    with pytest.raises(OSError):
        _build_pipeline("m", 512, "cpu")


def test_run_with_fallback_generic():
    state = {"dev": "mps"}
    calls = []

    def run():
        calls.append(state["dev"])
        if state["dev"] == "mps":
            raise RuntimeError("boom")
        return "ok"

    assert dev.run_with_fallback(state, run, lambda: state.update(dev="cpu")) == "ok"
    assert calls == ["mps", "cpu"]


def test_detector_exposes_device():
    d = ClassifierDetector("m", 0.5, classifier=lambda xs: [0.0 for _ in xs])
    assert d.device_used() == "cpu"


def test_translator_device_fallback():
    state = {"moved": []}

    def loader(device):
        def run(sents):
            return [s.upper() for s in sents]
        run.device = device
        return run
    tr = dev.DeviceTranslator("mps", loader=loader)
    assert tr.translate("abc") == "ABC"
    assert tr.device_used() == "mps"


def test_run_with_fallback_concurrent_failures_all_retry_on_cpu():
    import threading
    import time
    state = {"dev": "mps"}
    barrier = threading.Barrier(4)
    results, moves = [], []

    def run():
        if state["dev"] == "mps":
            barrier.wait(timeout=5)  # every thread is in flight on mps when they all fail
            raise RuntimeError("mps boom")
        return "ok"

    def worker():
        try:
            results.append(dev.run_with_fallback(state, run, lambda: moves.append(1)))
        except Exception as e:  # pragma: no cover
            results.append(e)

    ts = [threading.Thread(target=worker) for _ in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert results == ["ok"] * 4
    assert len(moves) == 1 and state["dev"] == "cpu"
