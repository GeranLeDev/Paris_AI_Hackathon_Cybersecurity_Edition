import argparse
import os

import uvicorn
from dotenv import find_dotenv, load_dotenv

from guard.config import load_config
from guard.proxy import create_app


def build_layers(cfg) -> list:
    layers = []
    from guard.detectors import ClassifierDetector
    for d in cfg.effective_detectors():  # loaded once at startup (see startup_lines)
        layers.append(ClassifierDetector(d.model, d.threshold, d.max_length, d.name))
    if cfg.layers.haiku:
        from guard.detectors import HaikuScreen
        layers.append(HaikuScreen(cfg.haiku_model, cfg.fail_closed, timeout_s=cfg.haiku_timeout_s))
    return layers


def build_judge(cfg):
    o = cfg.output_judge
    if not o.enabled:
        return None
    from guard.llm import make_backend
    from guard.output_judge import OutputJudge
    kw = {"timeout_s": o.timeout_s}
    backend = make_backend(o.backend, model=o.model_name(), **kw)
    return OutputJudge(backend, fail_closed=o.fail_closed)


def load_env() -> None:
    load_dotenv(find_dotenv(usecwd=True), override=False)


def startup_lines(cfg, layers=()) -> list[str]:
    """One status line per layer. Never includes secret values."""
    lines = []
    if not cfg.layers.prompt_guard:
        lines.append("prompt_guard: off")
    elif cfg.detectors:
        lines.append(f"detector_mode: {cfg.detector_mode}")
        by_name = {getattr(l, "name", None): l for l in layers if hasattr(l, "_get")}
        if not cfg.effective_detectors():
            lines.append("WARNING: layers.prompt_guard is on but no detector enabled (input classifiers inactive)")
        for d in cfg.detectors:
            if not d.enabled:
                lines.append(f"detector {d.name}: off")
            elif by_name.get(d.name) is not None and by_name[d.name]._get() is not None:
                lines.append(f"detector {d.name}: on (model {d.model}, threshold {d.threshold})")
            else:
                lines.append(f"detector {d.name}: unavailable (model not loaded, skipped)")
    else:
        pg = [l for l in layers if hasattr(l, "_get")]
        ok = bool(pg) and all(l._get() is not None for l in pg)
        lines.append(f"prompt_guard: on (model {cfg.prompt_guard_model} loaded)" if ok
                     else "prompt_guard: unavailable (model not loaded, fails open)")
    if not cfg.layers.haiku:
        lines.append("haiku: off")
    elif os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        lines.append("haiku: on (ANTHROPIC_API_KEY set)")
    else:
        lines.append("haiku: DEGRADED - no API key" + ("" if cfg.fail_closed else " (fails open)"))
    o = cfg.output_judge
    if not o.enabled:
        lines.append("output_judge: off")
    elif o.backend == "anthropic" and not (os.environ.get("ANTHROPIC_API_KEY")
                                           or os.environ.get("ANTHROPIC_AUTH_TOKEN")):
        lines.append("output_judge: DEGRADED - no API key"
                     + (" (blocks all replies)" if o.fail_closed else " (fails open)"))
    else:
        lines.append(f"output_judge: on ({o.backend} {o.model_name()})")
    lines.append(f"input_variants: {'on' if cfg.input_variants else 'off'}")
    lines.append(f"output_filter: {'on' if cfg.layers.output_filter else 'off'}")
    if not cfg.layers.presidio:
        lines.append("presidio: off")
    else:
        from guard.output_filter import _get_presidio
        lines.append("presidio: on" if _get_presidio() else "presidio: unavailable (skipped)")
    return lines


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--config", default="config.yaml")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--host", default="127.0.0.1", help="use 0.0.0.0 to be reachable from the network")
    a = p.parse_args()
    load_env()
    cfg = load_config(a.config)
    layers = build_layers(cfg)
    for line in startup_lines(cfg, layers):
        print(line, flush=True)
    uvicorn.run(create_app(cfg, layers, judge=build_judge(cfg)), host=a.host, port=a.port)


if __name__ == "__main__":
    main()
