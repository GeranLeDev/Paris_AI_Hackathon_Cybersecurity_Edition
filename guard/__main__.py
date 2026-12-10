import argparse
import os

import uvicorn
from dotenv import find_dotenv, load_dotenv

from guard.config import load_config
from guard.proxy import create_app


def build_layers(cfg) -> list:
    layers = []
    if cfg.layers.prompt_guard:
        from guard.detectors import PromptGuardDetector
        layers.append(PromptGuardDetector(cfg.prompt_guard_model, cfg.prompt_guard_threshold))
    if cfg.layers.haiku:
        from guard.detectors import HaikuScreen
        layers.append(HaikuScreen(cfg.haiku_model, cfg.fail_closed, timeout_s=cfg.haiku_timeout_s))
    return layers


def load_env() -> None:
    load_dotenv(find_dotenv(usecwd=True), override=False)


def startup_lines(cfg, layers=()) -> list[str]:
    """One status line per layer. Never includes secret values."""
    lines = []
    if not cfg.layers.prompt_guard:
        lines.append("prompt_guard: off")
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
    uvicorn.run(create_app(cfg, layers), host=a.host, port=a.port)


if __name__ == "__main__":
    main()
