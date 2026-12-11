import json
from pathlib import Path

import pytest

from guard.verdict import Verdict
from scripts import calibrate

ROOT = Path(__file__).resolve().parent.parent


class FakeDet:
    """Same interface as ClassifierDetector.check: score = max over text and extra variants."""

    def __init__(self, scores, name="fake", threshold=0.5, unavailable=False):
        self.scores, self.name, self.threshold, self.model_id = scores, name, threshold, "org/fake"
        self.unavailable = unavailable
        self.seen = []

    def check(self, text, extra=(), factor=1.0, floor=0.0):
        self.seen.append((text, tuple(extra)))
        if self.unavailable:
            return Verdict(False, self.name, "unavailable")
        s = max(self.scores.get(t, 0.0) for t in (text, *extra))
        return Verdict(s >= self.threshold, self.name, "injection_score" if s >= self.threshold else "", s)


BEN = {f"benin {i}": i / 100 for i in range(100)}  # scores 0.00 .. 0.99
ATT = {f"attaque {i}": 0.5 + i / 20 for i in range(10)}  # 0.50 .. 0.95


def files(tmp_path, att=True):
    b = tmp_path / "b.txt"
    b.write_text("\n".join(BEN) + "\n\n", encoding="utf-8")
    a = None
    if att:
        a = tmp_path / "a.txt"
        a.write_text("\n".join(ATT) + "\n", encoding="utf-8")
    return b, a


def test_score_texts_uses_normalize_and_variants():
    d = FakeDet({"ignore": 0.9})
    assert calibrate.score_texts(d, ["i g n o r e"]) == [0.9]  # despaced variant scored
    assert d.seen[0][1]  # extras were passed
    d2 = FakeDet({})
    calibrate.score_texts(d2, ["ｉgnore"], use_variants=False)  # NFKC applied, no extras
    assert d2.seen == [("ignore", ())]


def test_unavailable_detector_gives_clear_error():
    with pytest.raises(calibrate.CalibrationError, match="local HF cache"):
        calibrate.score_texts(FakeDet({}, unavailable=True), ["x"])


def test_rate_and_sweep():
    b = [i / 100 for i in range(100)]
    a = [0.5 + i / 20 for i in range(10)]
    assert calibrate.rate(b, 0.9) == 0.10
    assert calibrate.rate([], 0.5) is None
    rows = calibrate.sweep(b, a, [0.5, 0.9, 1.0])
    assert rows[0] == {"threshold": 0.5, "fpr": 0.5, "tpr": 1.0}
    assert rows[1]["fpr"] == 0.1 and rows[1]["tpr"] == 0.2
    assert rows[2]["fpr"] == 0.0 and rows[2]["tpr"] == 0.0
    assert calibrate.sweep(b, None, [0.5])[0]["tpr"] is None


def test_pick_threshold_respects_target():
    b = [i / 100 for i in range(100)]
    t = calibrate.pick_threshold(b, 0.01)
    assert calibrate.rate(b, t) <= 0.01
    assert calibrate.rate(b, 0.98) > 0.01  # smallest such threshold
    assert t == 0.99
    assert calibrate.pick_threshold(b, 0.0) > 0.99
    assert calibrate.pick_threshold([0.1, 1.0], 0.0) is None  # would need a threshold above 1


def test_report_structure(tmp_path):
    b, a = files(tmp_path)
    d = FakeDet({**BEN, **ATT}, threshold=0.5)
    rep = calibrate.run([d], [str(b)], [str(a)], target_fpr=0.05)
    r = rep["detectors"][0]
    assert rep["n_benign"] == 100 and rep["n_attacks"] == 10
    assert r["name"] == "fake" and r["configured_threshold"] == 0.5
    assert r["fpr_at_configured"] == 0.5 and r["tpr_at_configured"] == 1.0
    assert r["recommended"]["fpr"] <= 0.05 and r["recommended"]["threshold"] == 0.95
    assert r["recommended"]["tpr"] == pytest.approx(0.1)
    assert len(r["flagged_benign"]) == 50 and len(r["flagged_benign"][0]) <= 60
    ths = [row["threshold"] for row in r["sweep"]]
    assert ths == sorted(ths) and 0.5 in ths


def test_missing_attacks_file_is_skipped(tmp_path, capsys):
    b, _ = files(tmp_path, att=False)
    rep = calibrate.run([FakeDet(BEN)], [str(b)], [str(tmp_path / "nope.txt")], 0.01)
    assert rep["n_attacks"] == 0
    assert rep["detectors"][0]["tpr_at_configured"] is None
    assert "nope.txt" in capsys.readouterr().err


def test_missing_benign_file_errors(tmp_path):
    with pytest.raises(calibrate.CalibrationError, match="benign"):
        calibrate.run([FakeDet({})], [str(tmp_path / "nope.txt")], [], 0.01)


def test_cli_json_and_text(tmp_path, capsys):
    b, a = files(tmp_path)
    d = FakeDet({**BEN, **ATT})
    assert calibrate.main(["--benign", str(b), "--attacks", str(a), "--json", "--target-fpr", "0.05"], detectors=[d]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["target_fpr"] == 0.05 and out["detectors"][0]["name"] == "fake"
    assert calibrate.main(["--benign", str(b)], detectors=[d]) == 0
    txt = capsys.readouterr().out
    assert "fake" in txt and "FPR" in txt and "TPR" not in txt


def test_cli_reports_unavailable_model(tmp_path, capsys):
    b, _ = files(tmp_path, att=False)
    assert calibrate.main(["--benign", str(b)], detectors=[FakeDet({}, unavailable=True)]) == 2
    assert "HF cache" in capsys.readouterr().err


def test_benign_fr_sanity():
    lines = (ROOT / "tests/data/benign_fr.txt").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 150 and all(l.strip() for l in lines)
    assert len(set(lines)) == 150
    assert max(map(len, lines)) <= 400
    others = set()
    for n in ("benign.txt", "benign_large.txt"):
        others |= {l.strip() for l in (ROOT / "tests/data" / n).read_text(encoding="utf-8").splitlines()}
    assert not set(lines) & others
