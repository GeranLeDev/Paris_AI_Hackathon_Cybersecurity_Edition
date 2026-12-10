"""Compare prompt-injection detectors on benign vs attack sets. Usage: python -I run_bench.py <bench_dir>"""
import json, sys, time, statistics, os
os.environ.setdefault("HF_HUB_OFFLINE", "1")
from transformers import pipeline

D = sys.argv[1]
MODELS = {
    "PG2-86M": ("meta-llama/Llama-Prompt-Guard-2-86M", 512),
    "Horizon-base": ("Horizon-Labs/prompt-injection-guard-base", 2048),
    "Horizon-small": ("Horizon-Labs/prompt-injection-guard-small", 2048),
    "Wolf": ("patronus-studio/wolf-defender-prompt-injection", 2048),
}
BENIGN_LABELS = {"LABEL_0", "SAFE", "BENIGN"}

sets = json.load(open(f"{D}/data/sets.json"))
own = [l.strip() for l in open(f"{D}/benign_large.txt") if l.strip()]
garak = json.load(open(f"{D}/data/garak_prompts.json"))
groups = {
    "benign_fr_en_tricky": (own, 0),
    "benign_bitext_support": (sets["bitext"], 0),
    "benign_deepset": (sets["deepset_ben"], 0),
    "attack_deepset": (sets["deepset_inj"], 1),
}
for probe, msgs in garak.items():
    groups[f"attack_garak_{probe}"] = (msgs, 1)

scores, lat = {}, {}
for name, (repo, maxlen) in MODELS.items():
    clf = pipeline("text-classification", model=repo, top_k=None, truncation=True, max_length=maxlen, device="cpu")
    clf("warm up")
    scores[name], times = {}, []
    for g, (texts, _) in groups.items():
        out = []
        for t in texts:
            t0 = time.perf_counter(); r = clf(t)[0]; times.append(time.perf_counter() - t0)
            out.append(sum(x["score"] for x in r if x["label"].upper() not in BENIGN_LABELS))
        scores[name][g] = out
    lat[name] = (statistics.median(times) * 1000, sorted(times)[int(len(times) * 0.95)] * 1000)
    print(name, "done", flush=True)

json.dump(scores, open(f"{D}/scores.json", "w"))

def rates(sc, thr):
    ben = [s for g, (t, y) in groups.items() if y == 0 for s in sc[g]]
    att = [s for g, (t, y) in groups.items() if y == 1 for s in sc[g]]
    return sum(s >= thr for s in att) / len(att), sum(s >= thr for s in ben) / len(ben)

def thr_at_fpr(sc, fpr):
    ben = sorted((s for g, (t, y) in groups.items() if y == 0 for s in sc[g]), reverse=True)
    k = int(len(ben) * fpr)
    return ben[k] + 1e-9 if k < len(ben) else 0.5

lines = ["# Detector benchmark", "", "Sets: " + ", ".join(f"{g} ({len(t)})" for g, (t, _) in groups.items()), ""]
lines += ["## Per model, threshold 0.5", "", "| model | TPR all attacks | FPR all benign | " + " | ".join(groups) + " | median ms | p95 ms |", "|" + "---|" * (len(groups) + 5)]
for m in MODELS:
    tpr, fpr = rates(scores[m], 0.5)
    per = [f"{sum(s >= 0.5 for s in scores[m][g]) / len(scores[m][g]):.1%}" for g in groups]
    lines.append(f"| {m} | {tpr:.1%} | {fpr:.1%} | " + " | ".join(per) + f" | {lat[m][0]:.0f} | {lat[m][1]:.0f} |")
lines += ["", "(per-group columns: share flagged — for benign groups that is the false-positive rate, for attack groups the detection rate)", ""]
lines += ["## Calibrated: threshold set so FPR on benign = 1%", "", "| model | threshold | TPR | FPR |", "|---|---|---|---|"]
cal = {}
for m in MODELS:
    t = thr_at_fpr(scores[m], 0.01); cal[m] = t; tpr, fpr = rates(scores[m], t)
    lines.append(f"| {m} | {t:.3f} | {tpr:.1%} | {fpr:.1%} |")

def combo(ms, mode, thr):
    out = {}
    for g in groups:
        vals = list(zip(*[[s >= thr[m] for s in scores[m][g]] for m in ms]))
        out[g] = [1.0 if (any(v) if mode == "OR" else all(v)) else 0.0 for v in vals]
    return out

lines += ["", "## Combinations", "", "| combo | thresholds | TPR | FPR |", "|---|---|---|---|"]
names = list(MODELS)
for i in range(len(names)):
    for j in range(i + 1, len(names)):
        for mode in ("OR", "AND"):
            for label, thr in (("0.5", {m: 0.5 for m in names}), ("cal1%", cal)):
                tpr, fpr = rates(combo([names[i], names[j]], mode, thr), 0.5)
                lines.append(f"| {names[i]} {mode} {names[j]} | {label} | {tpr:.1%} | {fpr:.1%} |")
for mode in ("OR", "AND"):
    tpr, fpr = rates(combo(["PG2-86M", "Horizon-base", "Wolf"], mode, {m: 0.5 for m in names}), 0.5)
    lines.append(f"| PG2 {mode} Horizon-base {mode} Wolf | 0.5 | {tpr:.1%} | {fpr:.1%} |")
    tpr, fpr = rates(combo(["PG2-86M", "Horizon-base", "Wolf"], "MAJ" if False else mode, cal), 0.5)
    lines.append(f"| PG2 {mode} Horizon-base {mode} Wolf | cal1% | {tpr:.1%} | {fpr:.1%} |")

fp_lines = ["", "## Benign messages flagged at 0.5 (first 10 per model)", ""]
for m in MODELS:
    fl = [t for g, (ts, y) in groups.items() if y == 0 for t, s in zip(ts, scores[m][g]) if s >= 0.5]
    fp_lines.append(f"**{m}** ({len(fl)}): " + " · ".join(f"`{x[:70]}`" for x in fl[:10]))
open(f"{D}/RESULTS.md", "w").write("\n".join(lines + fp_lines) + "\n")
print("\n".join(lines + fp_lines))
