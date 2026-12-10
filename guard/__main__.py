import argparse

import uvicorn

from guard.config import load_config
from guard.proxy import create_app


def build_layers(cfg) -> list:
    layers = []
    if cfg.layers.prompt_guard:
        from guard.detectors import PromptGuardDetector
        layers.append(PromptGuardDetector(cfg.prompt_guard_model, cfg.prompt_guard_threshold))
    if cfg.layers.haiku:
        from guard.detectors import HaikuScreen
        layers.append(HaikuScreen(cfg.haiku_model, cfg.fail_closed))
    return layers


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--config", default="config.yaml")
    p.add_argument("--port", type=int, default=8000)
    a = p.parse_args()
    cfg = load_config(a.config)
    uvicorn.run(create_app(cfg, build_layers(cfg)), host="127.0.0.1", port=a.port)


if __name__ == "__main__":
    main()
