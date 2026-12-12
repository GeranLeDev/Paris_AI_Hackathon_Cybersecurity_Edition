import re
import argparse
import os
import threading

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
    # judge only used on strict-route requests, or on replies to messages released by the input review
    forced = (lr.enabled and lr.strict_requires_judge) or cfg.input_review.enabled or cfg.input_mode == "monitor"
    has_key = bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))
    if not o.enabled and not (forced and (o.backend in ("ollama", "granite") or has_key)):
        return None
    from guard.llm import make_backend
    from guard.output_judge import OutputJudge
    kw = {"timeout_s": o.timeout_s}
    if o.backend in ("ollama", "granite"):
        kw["base_url"] = cfg.ollama_url
    backend = make_backend(o.backend, model=o.model_name(), **kw)
    return OutputJudge(backend, fail_closed=o.fail_closed)


def build_reviewer(cfg):
    ir = cfg.input_review
    if not ir.enabled:
        return None
    from guard.input_review import InputReview
    from guard.llm import make_backend
    return InputReview(make_backend("ollama", model=ir.model, timeout_s=ir.timeout_s, base_url=cfg.ollama_url))


def warm_judge(judge) -> threading.Thread | None:
    """Load the judge model in the background at startup, so the first foreign-language user does not
    wait for a cold model load (~7 s measured for llama3.2:3b). Errors are ignored: the judge has its own
    timeout and fail_closed policy on real requests."""
    if judge is None:
        return None

    def run():
        try:
            judge.check("Bonjour", "Bonjour, comment puis-je vous aider ?", "")
        except Exception:
            pass

    t = threading.Thread(target=run, name="judge-warmup", daemon=True)
    t.start()
    return t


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
    lines += hardening_lines(cfg)
    return lines


def hardening_lines(cfg) -> list[str]:
    """Status of the optional defenses (never prints secret or decoy values)."""
    def onoff(b):
        return "on" if b else "off"
    hu, d, st, sg = cfg.hidden_unicode, cfg.decoys, cfg.strikes, cfg.session_guard
    out = [f"hidden_unicode: forward {'sanitized' if hu.forward_sanitized else 'RAW'}, action {hu.action}"]
    out.append("input_mode: MONITOR (input detections logged as would_block, message served, reply judged)"
               if cfg.input_mode == "monitor" else "input_mode: block")
    out.append("bans: on" if cfg.bans else "bans: OFF (leaks refuse the reply, nobody is ever locked out)")
    for sf in cfg.secrets_files:
        if not os.path.isfile(sf):
            out.append(f"WARNING: secrets file {sf} not found: its tokens and passwords are NOT protected "
                       "(key_formats still catches mbu-/mbs- tokens)")
    if cfg.secrets_files:
        out.append(f"secrets: {len(cfg.secrets)} values (config + secrets_files), never printed")
    if cfg.bans and cfg.input_mode == "block" and cfg.passthrough_fields:
        out.append("NOTE: passthrough_fields set (a bank?) with bans on and input_mode block: the official "
                   "bank rules punish refusing access, see config.bank.example.yaml")
    if d.enabled:
        mode = (f"PASS: served, session marked {int(d.marked_seconds)}s (threshold x{d.marked_threshold_factor}, "
                f"judge forced, ban at next refusal {onoff(d.marked_ban_on_block)})") if d.action == "pass" \
            else f"refused, ban {onoff(d.ban)}"
        out.append(f"decoys: on ({len(d.values)} values, {mode})")
        an = lambda v: re.sub(r"[^a-z0-9]", "", v.lower())
        for dv in d.values:
            for rv in [*cfg.canaries, *cfg.secrets]:
                a, b = an(dv), an(rv)
                if any(a[i:i + 5] in b for i in range(len(a) - 4)):
                    out.append(f"NOTE: decoy {dv!r} shares 5+ characters with a real value: a leak of one "
                               "can be read as the other (regenerate with scripts/make_decoys.py)")
                    break
    else:
        out.append("decoys: off")
    out.append(f"strikes: on (ban after {st.threshold} input blocks in {st.window_s:g}s)" if st.enabled else "strikes: off")
    out.append(f"session_guard: on (max {sg.max_new_sessions_per_ip} new sessions/IP per {sg.window_s:g}s, "
               f"IP lock after {sg.lock_after_bans} bans or {sg.lock_after_strikes} strikes)" if sg.enabled
               else "session_guard: off")
    out.append(f"uniform_refusal: on (min {cfg.uniform_refusal.min_latency_ms:g} ms)" if cfg.uniform_refusal.enabled
               else "uniform_refusal: off")
    out.append(f"session_risk: {onoff(cfg.session_risk.enabled)}, special_tokens: {onoff(cfg.special_tokens.enabled)}")
    os_, op = cfg.output_spell, cfg.output_partial
    out.append(f"output_spell: {onoff(os_.enabled)}, output_partial: "
               + (f"on ({op.min_chars} chars, ban {onoff(op.ban)})" if op.enabled else "off")
               + f", ip_window: {onoff(cfg.session_window.enabled and cfg.session_window.ip_window)}")
    ir = cfg.input_review
    if ir.enabled and not ollama_reachable(cfg.ollama_url):
        out.append(f"WARNING: ollama unreachable at {cfg.ollama_url}: input_review keeps every classifier block")
    elif ir.enabled and ollama_has_model(cfg.ollama_url, ir.model) is False:
        out.append(f"WARNING: model {ir.model} not pulled at {cfg.ollama_url}: input_review keeps every block")
    out.append(f"input_review: on ({ir.model} at {cfg.ollama_url}, releases classifier blocks it finds clearly harmless; "
               "output judge forced on them)" if ir.enabled else "input_review: off")
    out.append(f"bind_ban_to_ip: {onoff(cfg.bind_ban_to_ip)}, max_concurrent_inference: {cfg.max_concurrent_inference}")
    short = [c for c in [*cfg.canaries, *cfg.secrets, *(d.values if d.enabled else [])]
             if len("".join(ch for ch in c if ch.isalnum())) < 10]
    if short and os_.enabled and os_.fuzzy_edits:
        out.append(f"NOTE: {len(short)} canary/secret/decoy value(s) under 10 alphanumeric chars: no near-miss matching for them")
    return out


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
    if warm_judge(judge) is not None:
        print("output_judge: warm-up started in background", flush=True)
    reviewer = build_reviewer(cfg)
    uvicorn.run(create_app(cfg, layers, judge=judge, router=router, reviewer=reviewer), host=a.host, port=a.port)


if __name__ == "__main__":
    main()
