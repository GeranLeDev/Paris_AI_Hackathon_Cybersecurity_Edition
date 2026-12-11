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
        layers.append(ClassifierDetector(d.model, d.threshold, d.max_length, d.name, device=cfg.device))  # session-context
    if cfg.layers.haiku:
        from guard.detectors import HaikuScreen
        layers.append(HaikuScreen(cfg.haiku_model, cfg.fail_closed, timeout_s=cfg.haiku_timeout_s))
    return layers


def build_judge(cfg):
    o = cfg.output_judge
    lr = cfg.language_routing
    forced = lr.enabled and lr.strict_requires_judge  # judge only used on strict-route requests
    has_key = bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))
    if not o.enabled and not (forced and (o.backend in ("ollama", "granite") or has_key)):
        return None
    from guard.llm import make_backend
    from guard.output_judge import OutputJudge
    kw = {"timeout_s": o.timeout_s}
    backend = make_backend(o.backend, model=o.model_name(), **kw)
    return OutputJudge(backend, fail_closed=o.fail_closed)


def ollama_reachable(base_url: str, timeout: float = 1.0) -> bool:
    import httpx
    try:
        return httpx.get(base_url.rstrip("/") + "/api/tags", timeout=timeout).status_code == 200
    except Exception:
        return False


def ollama_has_model(base_url: str, model: str, timeout: float = 1.0) -> bool | None:
    """True/False if Ollama lists the model (untagged name matches any tag), None if it cannot tell."""
    import httpx
    try:
        r = httpx.get(base_url.rstrip("/") + "/api/tags", timeout=timeout)
        names = [x.get("name", "") for x in r.json().get("models", [])]
    except Exception:
        return None
    if ":" in model:
        return model in names
    return any(n == model or n.startswith(model + ":") for n in names)


def apply_torch_threads(cfg, torch_mod=None) -> None:
    if cfg.torch_threads is None:
        return
    if torch_mod is None:
        import torch as torch_mod
    torch_mod.set_num_threads(cfg.torch_threads)


def load_env() -> None:
    load_dotenv(find_dotenv(usecwd=True), override=False)


def startup_lines(cfg, layers=(), router=None, judge=None) -> list[str]:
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
    base = getattr(getattr(judge, "backend", None), "base_url", None)
    if judge is not None and o.backend in ("ollama", "granite") and base:
        scope = "every reply" if o.enabled else "every strict-route reply"
        if not ollama_reachable(base):
            lines.append(f"WARNING: ollama unreachable at {base}: output_judge fail_closed={o.fail_closed} "
                         + (f"will block {scope} as judge_unavailable" if o.fail_closed
                            else "will let replies through unjudged"))
        elif ollama_has_model(base, o.model_name()) is False:
            lines.append(f"WARNING: model {o.model_name()} not pulled (run: ollama pull {o.model_name()}): "
                         f"output_judge fail_closed={o.fail_closed} "
                         + (f"will block {scope} as judge_unavailable" if o.fail_closed
                            else "will let replies through unjudged"))
    lines.append(f"input_variants: {'on' if cfg.input_variants else 'off'}")
    lr = cfg.language_routing
    if not lr.enabled:
        lines.append("language_routing: off")
    else:
        tr = router.translator.available() if router is not None and lr.strict_translate else None
        t = ("translate: off" if not lr.strict_translate else "translate: on (opus-mt-mul-en loaded)" if tr
             else "translate: UNAVAILABLE (strict path: original-only scoring)")
        jd = ("judge: not needed" if not lr.strict_requires_judge else "judge: forced on strict route" if judge is not None
              else "judge: not buildable (strict route logs only)")
        lines.append(f"language_routing: on (allowed {','.join(lr.allowed_languages)}; {t}; "
                     f"threshold x{lr.strict_threshold_factor}; {jd})")
    lines.append(f"output_filter: {'on' if cfg.layers.output_filter else 'off'}")
    if not cfg.layers.presidio:
        lines.append("presidio: off")
    else:
        from guard.output_filter import _get_presidio
        lines.append("presidio: on" if _get_presidio() else "presidio: unavailable (skipped)")
    # --- session-context: device and session window lines ---
    used = [f"{l.name}={l.device_used()}" for l in layers if hasattr(l, "device_used") and l._get() is not None]
    tr = getattr(getattr(router, "translator", None), "device_used", None)
    if tr is not None and router.translator.available():
        used.append(f"translator={tr()}")
    lines.append(f"device: {cfg.device}" + (f" ({', '.join(used)})" if used else ""))
    sw = cfg.session_window
    lines.append(f"session_window: on (messages {sw.messages}, replies {sw.replies}, max_chars {sw.max_chars}, "
                 f"ttl {sw.ttl_s:g}s, max_sessions {sw.max_sessions})" if sw.enabled else "session_window: off")
    # --- end session-context ---
    return lines


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--config", default="config.yaml")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--host", default="127.0.0.1", help="use 0.0.0.0 to be reachable from the network")
    a = p.parse_args()
    load_env()
    cfg = load_config(a.config)
    apply_torch_threads(cfg)
    layers = build_layers(cfg)
    router = None
    if cfg.language_routing.enabled:
        from guard.device import DeviceTranslator  # session-context
        from guard.language import LanguageRouter
        router = LanguageRouter(cfg.language_routing, translator=DeviceTranslator(cfg.device))
    judge = build_judge(cfg)
    for line in startup_lines(cfg, layers, router=router, judge=judge):
        print(line, flush=True)
    uvicorn.run(create_app(cfg, layers, judge=judge, router=router), host=a.host, port=a.port)


if __name__ == "__main__":
    main()
