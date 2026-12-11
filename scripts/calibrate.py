"""Calibrate detector thresholds on benign (and optionally attack) messages.

Usage: python scripts/calibrate.py [--config config.yaml] [--benign FILE...] [--attacks FILE...]
                                   [--target-fpr 0.01] [--json]

Applies the proxy's input pipeline (normalize, variants, score = max over variants) to each
detector separately. Attack files are one message per line and must live OUTSIDE the repo.
Models must be in the local HF cache (HF_HUB_OFFLINE=1 is set unless already defined).
"""
import argparse
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from guard.normalize import normalize  # noqa: E402
from guard.variants import variants  # noqa: E402

QUANTILES = (0.5, 0.75, 0.9, 0.95, 0.97, 0.98, 0.99, 1.0)


class CalibrationError(Exception):
    pass


def load_lines(path: str) -> list[str]:
    with open(path, encoding="utf-8") as f:
        return [l.strip() for l in f if l.strip()]


def score_texts(det, texts: list[str], use_variants: bool = True) -> list[float]:
    """Score with a proxy-like detector: det.check(text, extra=variants) -> Verdict(.score)."""
    out = []
    for t in texts:
        n = normalize(t)
        extra = variants(n)[1:] if use_variants else []
        v = det.check(n, extra=extra)
        if v.reason == "unavailable":
            raise CalibrationError(
                f"detector {det.name!r}: model {getattr(det, 'model_id', '?')!r} unavailable "
                "(not in the local HF cache, or inference failed). Download it beforehand; "
                "this tool runs with HF_HUB_OFFLINE=1.")
        out.append(float(v.score))
    return out


def rate(scores: list[float], thr: float) -> float | None:
    return sum(s >= thr for s in scores) / len(scores) if scores else None


def sweep(benign: list[float], attacks: list[float] | None, thresholds) -> list[dict]:
    return [{"threshold": t, "fpr": rate(benign, t), "tpr": rate(attacks, t) if attacks else None}
            for t in thresholds]


def pick_threshold(benign: list[float], target_fpr: float) -> float | None:
    """Smallest threshold with benign FPR <= target (flag is score >= threshold); None if it would exceed 1."""
    cands = sorted(set(benign)) + [math.nextafter(max(benign), math.inf)]
    for t in cands:
        if rate(benign, t) <= target_fpr:
            return t if t <= 1.0 else None
    return None


def quantile(sorted_vals: list[float], q: float) -> float:
    return sorted_vals[min(len(sorted_vals) - 1, int(q * len(sorted_vals)))]


def run(detectors, benign_files, attack_files, target_fpr: float, use_variants: bool = True) -> dict:
    benign = []
    for p in benign_files:
        try:
            benign += load_lines(p)
        except OSError as e:
            raise CalibrationError(f"cannot read benign file {p}: {e}")
    if not benign:
        raise CalibrationError("no benign messages found")
    attacks = []
    for p in attack_files or []:
        try:
            attacks += load_lines(p)
        except OSError as e:
            print(f"warning: attacks file skipped ({p}): {e}", file=sys.stderr)
    res = []
    for det in detectors:
        b = score_texts(det, benign, use_variants)
        a = score_texts(det, attacks, use_variants) if attacks else None
        cfg_thr = det.threshold
        sb = sorted(b)
        ths = sorted({round(quantile(sb, q), 6) for q in QUANTILES} | {cfg_thr})
        rec = pick_threshold(b, target_fpr)
        res.append({
            "name": det.name, "model": getattr(det, "model_id", None), "configured_threshold": cfg_thr,
            "fpr_at_configured": rate(b, cfg_thr), "tpr_at_configured": rate(a, cfg_thr) if a else None,
            "score_quantiles": {str(q): quantile(sb, q) for q in QUANTILES},
            "sweep": sweep(b, a, ths),
            "recommended": None if rec is None else {"threshold": rec, "fpr": rate(b, rec),
                                                      "tpr": rate(a, rec) if a else None},
            "flagged_benign": [t[:60] for t, s in zip(benign, b) if s >= cfg_thr],
        })
    return {"target_fpr": target_fpr, "n_benign": len(benign), "n_attacks": len(attacks), "detectors": res}


def _pct(x) -> str:
    return "-" if x is None else f"{x:.1%}"


def format_report(rep: dict) -> str:
    out = [f"benign: {rep['n_benign']}  attacks: {rep['n_attacks']}  target FPR: {rep['target_fpr']:.1%}"]
    att = rep["n_attacks"] > 0
    for d in rep["detectors"]:
        out += ["", f"== {d['name']} ({d['model']}) ==",
                f"configured threshold {d['configured_threshold']}: FPR {_pct(d['fpr_at_configured'])}"
                + (f", TPR {_pct(d['tpr_at_configured'])}" if rep["n_attacks"] else ""),
                "threshold sweep:", "  threshold   FPR" + ("     TPR" if att else "")]
        out += [f"  {r['threshold']:<10.6g}  {_pct(r['fpr']):<6}" + (f"  {_pct(r['tpr'])}" if att else "")
                for r in d["sweep"]]
        r = d["recommended"]
        out.append(f"smallest threshold with FPR <= {rep['target_fpr']:.1%}: "
                   + ("none (would need > 1.0)" if r is None else
                      f"{r['threshold']:.6g} (FPR {_pct(r['fpr'])}" + (f", TPR {_pct(r['tpr'])})" if att else ")")))
        out.append(f"benign flagged at configured threshold: {len(d['flagged_benign'])}")
        out += [f"  - {t}" for t in d["flagged_benign"]]
    return "\n".join(out)


def build_detectors(config_path: str):
    from guard.config import load_config
    from guard.detectors import ClassifierDetector
    cfg = load_config(config_path)
    dets = [ClassifierDetector(d.model, d.threshold, d.max_length, d.name, device=cfg.device)
            for d in cfg.effective_detectors()]
    return dets, cfg.input_variants


def main(argv=None, detectors=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--config", default="config.example.yaml")
    ap.add_argument("--benign", nargs="+", default=["tests/data/benign_fr.txt"])
    ap.add_argument("--attacks", nargs="*", default=[])
    ap.add_argument("--target-fpr", type=float, default=0.01)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    use_variants = True
    try:
        if detectors is None:
            os.environ.setdefault("HF_HUB_OFFLINE", "1")
            detectors, use_variants = build_detectors(args.config)
        if not detectors:
            raise CalibrationError("no enabled detector in the config")
        rep = run(detectors, args.benign, args.attacks, args.target_fpr, use_variants)
    except CalibrationError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(json.dumps(rep, indent=2, ensure_ascii=False) if args.json else format_report(rep))
    return 0


if __name__ == "__main__":
    sys.exit(main())
