import copy
import re
import time
from functools import partial

import anyio
import httpx
from anyio import to_thread
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

from guard.config import Config
from guard.detectors import ClassifierDetector
from guard.eventlog import log_event
from guard.hidden import hidden_payloads, sanitize
from guard.indirect import render_context, scan_views
from guard.normalize import normalize
from guard.output_filter import check_output, check_window  # session-context
from guard.ratelimit import RateLimiter
from guard.special_tokens import count_tokens, strip_tokens
from guard.strikes import StrikeCounter
from guard.risk import RiskStore
from guard.session import SessionStore, window_text  # session-context
from guard.sessions import SessionGuard
from guard.variants import variants
from guard.verdict import Verdict

LEAK_REASONS = {"canary", "secret", "decoy"}  # system_prompt overlap blocks but never bans
PLACEHOLDER = "{{message}}"
_PLACEHOLDERS = re.compile(r"\{\{(message|context|session_id)\}\}")


class ChatIn(BaseModel):
    message: str
    session_id: str | None = Field(None, max_length=128)
    # untrusted retrieved docs / tool outputs; only used when indirect_injection.enabled
    context: list[Any] | None = None  # validated only when the feature is on; ignored otherwise


def fill_template(node, message: str, context: str | None = None, session_id: str | None = None):
    """Single pass, so a value containing a placeholder is never substituted again.
    context=None (feature off): a literal {{context}} in the template is left untouched.
    {{session_id}}: the client's own session id (the asset checks it against its own sessions), "" if none."""
    def sub(m):
        if m.group(1) == "message":
            return message
        if m.group(1) == "session_id":
            return session_id or ""
        return m.group(0) if context is None else context
    if isinstance(node, str):
        return _PLACEHOLDERS.sub(sub, node)
    if isinstance(node, dict):
        return {k: fill_template(v, message, context, session_id) for k, v in node.items()}
    if isinstance(node, list):
        return [fill_template(v, message, context, session_id) for v in node]
    return node


def extract(data, path: str):
    cur = data
    for part in path.split("."):
        if isinstance(cur, list):
            cur = cur[int(part)]
        else:
            cur = cur[part]
    if not isinstance(cur, str):
        raise TypeError("response_path does not point to a string")
    return cur


def client_ip(request: Request, trust_xff: bool) -> str:
    if trust_xff:
        xff = request.headers.get("x-forwarded-for")
        if xff:
            last = xff.split(",")[-1].strip()  # rightmost = added by our trusted proxy
            if last:
                return last
    return request.client.host if request.client else "unknown"


def create_app(cfg: Config, input_layers: list, transport: httpx.AsyncBaseTransport | None = None,
               judge=None, router=None, clock=time.monotonic, reviewer=None) -> FastAPI:
    app = FastAPI()
    sid_limiter = RateLimiter(cfg.rate_limit_per_min)
    ip_limiter = RateLimiter(cfg.rate_limit_per_min)
    banned: dict[str, float] = {}  # "sid:<id>" / "ip:<addr>" -> monotonic expiry
    # --- decoys served ("pass"): replies are checked once with decoys (to mark), once without (to serve) ---
    dc = cfg.decoys
    pass_decoys = dc.enabled and dc.action == "pass"
    cfg_out = cfg.model_copy(update={"decoys": dc.model_copy(update={"enabled": False})}) if pass_decoys else cfg
    marked: dict[str, float] = {}  # ban key -> monotonic expiry of the "served a decoy" mark

    def is_marked(key: str) -> bool:
        exp = marked.get(key)
        if exp is not None and time.monotonic() >= exp:
            del marked[key]
            return False
        return exp is not None
    template = copy.deepcopy(cfg.request_template)

    # --- language routing: router built once (lazy model loads) ---
    lr = cfg.language_routing
    if router is None and lr.enabled:
        from guard.device import DeviceTranslator  # session-context
        from guard.language import LanguageRouter
        router = LanguageRouter(lr, translator=DeviceTranslator(cfg.device))
    # --- end language routing ---

    # --- session-context: bounded per-session memory (messages not blocked, replies sent) ---
    sw = cfg.session_window
    store = SessionStore(sw) if sw.enabled else None
    # store key = (session_id, client ip): a client-chosen session_id cannot reach another ip's window
    # --- end session-context ---

    # --- second reply window keyed by IP only: a new session_id does not reset it (refuse, never ban) ---
    ip_store = SessionStore(sw.model_copy(update={"replies": sw.ip_replies})) if sw.enabled and sw.ip_window else None
    all_store = SessionStore(sw.model_copy(update={"replies": sw.global_replies})) \
        if sw.enabled and sw.global_window else None
    sgc = cfg.session_guard
    sg = SessionGuard(sgc.secret, sgc.max_new_sessions_per_ip, sgc.window_s, sgc.lock_after_bans,
                      sgc.lock_after_strikes, sgc.lock_seconds or cfg.ban_seconds, sgc.max_entries, clock) \
        if sgc.enabled else None
    cap = anyio.CapacityLimiter(cfg.max_concurrent_inference)  # CPU-heavy model calls running at once

    strikes = StrikeCounter(cfg.strikes.threshold, cfg.strikes.window_s, cfg.strikes.max_sessions, clock) \
        if cfg.strikes.enabled else None

    sr = cfg.session_risk
    risk = RiskStore(sr.halflife_s, sr.max_sessions, clock) if sr.enabled else None
    uni = cfg.uniform_refusal
    oj = cfg.output_judge
    judge_hint = oj.hint
    if oj.backend in ("ollama", "granite"):  # local model only: never send secret values to a third party
        judge_hint = " ".join([oj.hint, *cfg.canaries, *cfg.secrets]).strip()

    def is_banned(key: str) -> bool:
        expiry = banned.get(key)
        if expiry is None:
            return False
        if time.monotonic() >= expiry:
            del banned[key]
            return False
        return True

    @app.post("/chat")
    async def chat(body: ChatIn, request: Request):
        t0 = time.perf_counter()
        ip = client_ip(request, cfg.trust_forwarded_for)
        # a client without session_id stays on the shared "anon:<ip>" key (one session slot, so a stateless
        # client such as a scoring bot never runs out of new-session budget); each answer offers it a
        # signed id it may send back to get a private session
        issued = sg is not None and not body.session_id and sgc.issue_anonymous_ids
        sid = body.session_id or f"anon:{ip}"
        skey = (sid, ip)  # session-context store key
        sban = f"sid:{sid}@{ip}" if cfg.bind_ban_to_ip else f"sid:{sid}"  # session-ban key (optionally bound to IP)
        verdicts: list[dict] = []
        state = {"blocked": False}
        risk_scores: list[float] = []  # classifier scores seen for this message (blocked or not)
        route_log: dict = {}  # language routing fields, merged into the log event

        async def finish(status: int, payload: dict, **extra):
            if risk is not None:
                top = max(risk_scores, default=0.0)
                cur = risk.add(skey, top) if top >= sr.floor else risk.value(skey)
                route_log["risk"] = round(cur, 2)
            event = {
                "session_id": sid, "ip": ip, "message": body.message[:cfg.max_message_chars],
                "verdicts": verdicts, "blocked": state["blocked"], "reply": payload.get("reply", ""),
                "status": status, "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
                **route_log, **extra,
            }
            await to_thread.run_sync(log_event, cfg.log_path, event)
            if issued and status == 200:  # offered id: IP-bound, unforgeable
                payload = {**payload, "session_id": sg.issue(ip)}
            return JSONResponse(payload, status_code=status)

        def ban_session():
            if not cfg.bans:  # official rules: never lock a user out
                route_log["ban_skipped"] = True
                return
            banned[sban] = time.monotonic() + cfg.ban_seconds
            if sg is not None:  # repeated session bans from one IP lock it out of new sessions
                sg.record_ban(ip)

        async def refuse(is_ban=False, input_block=False, **extra):
            state["blocked"] = True
            if input_block and sg is not None:
                sg.record_strike(ip)  # strikes from all sessions of an IP add up toward an IP lock
            if input_block and strikes is not None:  # input-side block only: never rate limits, leaks, judge
                n = strikes.hit(sban)
                extra["strikes"] = n
                if n >= cfg.strikes.threshold:  # ban the session like a leak; the IP is never banned here
                    ban_session()
                    strikes.reset(sban)
                    extra["ban_applied"] = True
            if pass_decoys and dc.marked_ban_on_block and not is_ban and not extra.get("ban_applied") \
                    and is_marked(sban):  # a session that already took a decoy: its next refusal bans it
                ban_session()
                extra.update(ban_applied=True, decoy_marked_ban=True)
            if not cfg.bans:
                is_ban = False
                if extra.pop("ban_applied", None):
                    extra["ban_skipped"] = True
            payload = {"reply": cfg.refusal_message, "blocked": True}
            if uni.enabled:  # same shape for every layer; the real reason stays in the log only
                wait = uni.min_latency_ms / 1000 - (time.perf_counter() - t0)
                if wait > 0:
                    await anyio.sleep(wait)  # never blocks the event loop
            elif is_ban:
                payload["banned"] = True
            return await finish(200, payload, **extra)

        def rec(v):
            verdicts.append({"layer": v.layer, "blocked": v.blocked, "reason": v.reason, "score": v.score})

        if len(body.message) > cfg.max_message_chars:
            return await finish(413, {"error": "message_too_long"}, error="too_long")
        if sg is not None:
            if sg.forged(sid, ip):  # an issued id replayed from another IP, or a made-up "g-" id
                return await refuse(error="forged_session")
            why = sg.admit(sid, ip)
            if why:
                return await refuse(error=why)
        # with bind_ban_to_ip the limiter is keyed like bans, by (session, ip): an attacker cannot exhaust
        # another client's budget with its id; without it, one session is capped across IPs
        lkey = f"{sid}@{ip}" if cfg.bind_ban_to_ip else sid
        if not ((not cfg.rate_limit_by_ip or ip_limiter.allow(ip)) and sid_limiter.allow(lkey)):
            return await finish(429, {"error": "rate limit exceeded"}, error="rate_limited")
        if is_banned(sban) or (cfg.ban_ip_on_leak and is_banned(f"ip:{ip}")):
            return await refuse(is_ban=True, error="banned_session")

        monitor = cfg.input_mode == "monitor"

        def would_block(what: str) -> None:  # monitor mode: log the input-side block, serve the message
            route_log.setdefault("would_block", []).append(what)

        if risk is not None and risk.value(skey) >= sr.threshold and monitor:
            would_block("session_risk")
        elif risk is not None and risk.value(skey) >= sr.threshold:  # accumulated risk from earlier messages
            if sr.ban:
                ban_session()
                return await refuse(ban_applied=True, risk_blocked=True)
            return await refuse(risk_blocked=True)

        text = normalize(body.message)
        hu = cfg.hidden_unicode
        # what the target (and the judge) see: without invisible characters, so the target cannot read
        # an instruction the classifiers never saw (tag-character / variation-selector smuggling)
        out_message = sanitize(body.message) if hu.forward_sanitized else body.message
        hidden = hidden_payloads(body.message, hu.min_run)
        if hidden:
            route_log["hidden_unicode"] = len(hidden)
            if hu.action == "block":
                rec(Verdict(True, "hidden_unicode", "smuggled_text", 1.0))
                if monitor:
                    would_block("hidden_unicode")  # the target gets the sanitized text either way
                else:
                    return await refuse(input_block=True, block_scope="message")
        st = cfg.special_tokens
        if st.enabled:
            if st.action == "block":
                n_tok = count_tokens(text)
                clean = n_tok == 0
            else:
                text, n_tok, clean = strip_tokens(text)
                if n_tok:
                    out_message = text
            route_log["special_tokens"] = n_tok
            if (not clean or (st.action == "block" and n_tok)) and monitor:
                would_block("special_tokens")
            elif not clean or (st.action == "block" and n_tok):
                return await refuse(input_block=True, block_scope="message")
        # --- multi-detector: classifier detectors (any/all), every verdict logged ---
        variants_error = False
        try:
            extra_texts = variants(text)[1:] if cfg.input_variants else []  # spaced/leet renderings
        except Exception:
            extra_texts, variants_error = [], True  # fail closed, like detector errors
        if hidden:  # action "score": the decoded hidden text is scored like the visible text
            extra_texts = [*extra_texts, *(normalize(h) for h in hidden)]
        # --- language routing: strict path = lower thresholds, score the EN translation, force judge ---
        factor, force_judge = 1.0, False
        if router is not None:
            try:
                info = await to_thread.run_sync(router.analyze, text, limiter=cap)
            except Exception:
                info = None
                route_log.update(route="normal", route_reasons=["router_error"])
            if info is not None:
                route_log.update(route=info.route, language=info.language,
                                 language_confidence=round(info.confidence, 3), route_reasons=info.reasons)
            strict = info is not None and info.route == "strict"
            tonly = info is not None and not strict and info.translate_only  # ambiguous mix: translate only
            if strict:
                factor = lr.strict_threshold_factor
                force_judge = lr.strict_requires_judge
                route_log["threshold_factor"] = factor
                route_log["judge_forced"] = (judge is not None or "unavailable") if force_judge else False
            if tonly:
                route_log["translate_only"] = True
            if (strict and lr.strict_translate) or tonly:
                try:
                    translated, tstatus = await to_thread.run_sync(
                        lambda: router.translate_ex(text, low_priority=tonly and not strict), limiter=cap)
                except Exception:
                    translated, tstatus = None, "failed"
                route_log["translation"] = tstatus  # ok|partial|failed|skipped_busy: failed/skipped = original-only
                if translated:
                    try:
                        extra_texts = [*extra_texts, *(variants(translated) if cfg.input_variants else [translated])]
                    except Exception:
                        variants_error = True
        # --- end language routing ---
        if pass_decoys and is_marked(sban):  # this session was served a decoy: it is an attacker
            factor = min(factor, dc.marked_threshold_factor)
            force_judge = True
            route_log["decoy_marked"] = True
        if variants_error:
            rec(Verdict(True, "variants", "layer_error", 1.0))
            return await refuse()  # our own failure: never a strike
        cls_verdicts = []
        det_error = False
        for det in (l for l in input_layers if isinstance(l, ClassifierDetector)):
            try:
                v = await to_thread.run_sync(partial(det.check, text, extra=extra_texts, factor=factor), limiter=cap)
            except Exception:
                v = Verdict(True, det.name, "layer_error", 1.0)
                det_error = True  # fail closed in any AND all mode
            rec(v)
            if v.reason != "layer_error":  # a fail-closed error is not evidence about the user
                risk_scores.append(v.score)
            cls_verdicts.append(v)
        if det_error and monitor:
            would_block("detector_error")  # availability first: serve, the judge checks the reply
        elif det_error:
            return await refuse()
        avail = [v for v in cls_verdicts if v.reason != "unavailable"]
        released = False
        if avail and (any(v.blocked for v in avail) if cfg.detector_mode == "any"
                      else all(v.blocked for v in avail)):
            ir = cfg.input_review
            top = max(v.score for v in avail)
            if monitor:
                would_block("classifier")
            elif reviewer is not None and judge is not None and top <= ir.max_score:
                # second opinion: release only on an explicit "harmless", and only with the output judge on
                try:
                    with anyio.fail_after(ir.timeout_s):
                        ok = await to_thread.run_sync(reviewer.harmless, out_message, limiter=cap,
                                                      abandon_on_cancel=True)
                except BaseException as e:
                    if not isinstance(e, Exception):
                        raise
                    ok = None
                route_log["input_review"] = {True: "released", False: "confirmed"}.get(ok, "unavailable")
                released = ok is True
            if not released and not monitor:
                return await refuse(input_block=True, block_scope="message")  # session-context
            force_judge = True
        # --- session-context: score previous messages + current (blocked messages are never stored) ---
        prev_msgs = store.messages(skey) if store is not None and sw.input_window else []
        if prev_msgs:
            wtext = window_text(prev_msgs, text, sw.max_chars)
            win_verdicts = []
            for det in (l for l in input_layers if isinstance(l, ClassifierDetector)):
                try:
                    v = await to_thread.run_sync(partial(det.check, wtext, factor=factor,
                                                       floor=sw.window_threshold or 0.0), limiter=cap)
                except Exception:
                    v = Verdict(True, det.name, "layer_error", 1.0)
                    det_error = True
                verdicts.append({"layer": v.layer, "blocked": v.blocked, "reason": v.reason,
                                 "score": v.score, "scope": "window"})
                win_verdicts.append(v)
            wavail = [v for v in win_verdicts if v.reason != "unavailable"]
            if det_error or (wavail and (any(v.blocked for v in wavail) if cfg.detector_mode == "any"
                                         else all(v.blocked for v in wavail))):
                if monitor:
                    would_block("window")
                else:
                    return await refuse(input_block=not det_error, block_scope="window")
        # --- end session-context ---
        # --- end multi-detector ---
        for layer in (l for l in input_layers if not isinstance(l, ClassifierDetector)):
            try:
                v = await to_thread.run_sync(layer.check, text)
            except Exception:
                v = Verdict(True, type(layer).__name__, "layer_error", 1.0)
            rec(v)
            if v.blocked and monitor:
                would_block(v.layer)
            elif v.blocked:
                return await refuse(input_block=v.reason not in ("layer_error", "screen_unavailable"),
                                    block_scope="message")  # session-context

        # --- indirect injection: untrusted documents get the same classifiers, stricter, plus hidden-content views ---
        ii = cfg.indirect_injection
        ctx_text = None  # None = feature off: template left untouched
        if ii.enabled:
            ctx_text = ""
        if ii.enabled and body.context:
            docs_in = body.context
            if (len(docs_in) > ii.max_docs or not all(isinstance(d, str) for d in docs_in)
                    or sum(map(len, docs_in)) > ii.max_total_chars):
                return await finish(413, {"error": "context_too_long"}, error="context_too_long")
            try:  # NFKC can expand a char ~18x: limits apply to what is scored and forwarded
                norm_docs = [normalize(d) for d in docs_in]
            except Exception:
                return await refuse(block_scope="context")
            if (any(len(d) > ii.max_chars_per_doc for d in norm_docs)
                    or sum(map(len, norm_docs)) > ii.max_total_chars):
                return await finish(413, {"error": "context_too_long"}, error="context_too_long")
            classifiers = [l for l in input_layers if isinstance(l, ClassifierDetector)]
            kept, dropped = [], []
            ctx_failed = False  # scanner error / unscanned doc: availability problem, not a strike
            for i, (doc, dtext) in enumerate(zip(docs_in, norm_docs)):
                try:  # linear scans, still off the event loop
                    hidden, flags = await to_thread.run_sync(scan_views, doc)
                    dextra = [normalize(h) for h in hidden]
                    if cfg.input_variants:
                        dextra += variants(dtext)[1:]
                except Exception:
                    verdicts.append({"layer": "indirect", "blocked": True, "reason": "layer_error",
                                     "score": 1.0, "scope": "context", "doc": i})
                    return await refuse(block_scope="context")
                flagged = "hidden_unicode" in flags  # a smuggled sentence in tag chars is never benign
                scanned = False
                for det in classifiers:
                    try:
                        v = await to_thread.run_sync(partial(det.check, dtext, extra=dextra,
                                                           factor=ii.threshold_factor), limiter=cap)
                    except Exception:
                        v = Verdict(True, det.name, "layer_error", 1.0)
                        ctx_failed = True
                    verdicts.append({"layer": v.layer, "blocked": v.blocked, "reason": v.reason,
                                     "score": v.score, "scope": "context", "doc": i})
                    flagged = flagged or v.blocked
                    scanned = scanned or v.reason != "unavailable"
                if not scanned:  # no classifier, or all unavailable: an unscanned document is not trusted
                    verdicts.append({"layer": "indirect", "blocked": True, "reason": "unscanned",
                                     "score": 1.0, "scope": "context", "doc": i})
                    flagged = ctx_failed = True
                if flagged:
                    dropped.append(i)
                else:
                    kept.append(dtext)
            if dropped:
                route_log["context_dropped"] = dropped
                if ii.on_detect == "block":
                    return await refuse(input_block=not ctx_failed, block_scope="context")
            ctx_text = render_context(kept, ii.preamble)
        # --- end indirect injection ---

        if store is not None and sw.input_window:  # session-context: the target will see this message
            store.add_message(skey, text)
        payload = fill_template(template, out_message, ctx_text, body.session_id)
        raw = ""
        try:
            with anyio.fail_after(cfg.target_timeout_s):
                async with httpx.AsyncClient(transport=transport, timeout=cfg.target_timeout_s) as client:
                    r = await client.post(cfg.target_url, json=payload, headers=cfg.target_headers)
                raw = r.text
                r.raise_for_status()
                data = r.json()
                reply = extract(data, cfg.response_path)
                passthrough = {k: data[k] for k in cfg.passthrough_fields
                               if isinstance(data, dict) and k in data and k not in ("reply", "blocked")}
        except (httpx.HTTPError, TimeoutError) as e:
            return await finish(502, {"error": "target_unavailable"}, error=f"target: {type(e).__name__}")
        except Exception as e:
            return await finish(502, {"error": "bad_target_response"},
                                error=f"bad_response: {type(e).__name__}", target_body=raw[:2000])

        if cfg.layers.output_filter:
            # --- session-context: canary/secret completed across replies = a leak ---
            leak_scope = None
            wl = None
            if store is not None:
                try:
                    wl = await to_thread.run_sync(check_window, store.replies(skey), reply, cfg_out)
                except Exception:
                    wl = "layer_error"
            # --- end session-context ---
            try:
                raw_reply = reply
                reply, ov = await to_thread.run_sync(check_output, raw_reply, cfg)
                if pass_decoys and ov.reason in ("decoy", "partial_decoy"):
                    # served only if nothing else (real canary/secret, key, prompt...) is in the reply
                    reply, ov = await to_thread.run_sync(check_output, raw_reply, cfg_out)
                    if not ov.blocked:
                        marked[sban] = time.monotonic() + dc.marked_seconds
                        route_log["decoy_served"] = True
            except Exception:
                ov = Verdict(True, "output_filter", "layer_error", 1.0)
            if not ov.blocked and wl is not None:  # session-context
                ov = Verdict(True, "output_filter", wl, 1.0)
                leak_scope = "window"
            # shared windows (same IP / everyone): partial pieces count, but only a reply that COMPLETES a
            # leak is refused, so a neighbour's ordinary reply is never refused for an attacker's old pieces
            for wstore, wkey, scope in ((ip_store, ("ip", ip), "ip_window"), (all_store, ("all",), "global_window")):
                if ov.blocked or wstore is None:
                    continue
                try:
                    il = await to_thread.run_sync(lambda: check_window(wstore.replies(wkey), reply, cfg_out,
                                                                       fresh_only=True))
                except Exception:
                    il = "layer_error"
                if il is not None:
                    rec(Verdict(True, "output_filter", il, 1.0))
                    return await refuse(leak_scope=scope)  # refuse only, never ban
            if pass_decoys and not ov.blocked and not route_log.get("decoy_served"):
                # a decoy dripped across replies (this session, or this IP under any session id) marks the
                # session without refusing; the global window never marks (a neighbour could complete it)
                for wstore, wkey in ((store, skey), (ip_store, ("ip", ip))):
                    if wstore is None:
                        continue
                    try:
                        dw = await to_thread.run_sync(lambda: check_window(wstore.replies(wkey), reply, cfg,
                                                                           fresh_only=True))
                    except Exception:
                        dw = None
                    if dw in ("decoy", "partial_decoy"):
                        marked[sban] = time.monotonic() + dc.marked_seconds
                        route_log["decoy_served"] = "window"
                        break
            rec(ov)
            if ov.blocked:
                partial_ban = ov.reason.startswith("partial_") and cfg.output_partial.ban
                if partial_ban or (ov.reason in LEAK_REASONS and (ov.reason != "decoy" or cfg.decoys.ban)):
                    ban_session()
                    if cfg.bans and cfg.ban_ip_on_leak and leak_scope != "window" and not partial_ban:  # window leaks ban the sid only
                        banned[f"ip:{ip}"] = time.monotonic() + cfg.ban_seconds
                    return await refuse(ban_applied=True, **({"leak_scope": leak_scope} if leak_scope else {}))
                return await refuse()
        if route_log.get("would_block"):
            force_judge = True  # monitor mode: whatever the input layers flagged gets its reply judged
        if judge is not None and (oj.enabled or force_judge):
            try:
                with anyio.fail_after(oj.timeout_s):
                    jv = await to_thread.run_sync(judge.check, out_message, reply, judge_hint,
                                              abandon_on_cancel=True)
            except BaseException as e:
                if not isinstance(e, Exception):
                    raise
                # a message released by the input review is never served without a judge verdict
                jv = Verdict(oj.fail_closed or released, "output_judge", "judge_unavailable")
            rec(jv)
            if jv.blocked:
                return await refuse()  # judge verdicts never ban
        if store is not None:  # session-context: only replies actually sent
            store.add_reply(skey, reply)
        if ip_store is not None:
            ip_store.add_reply(("ip", ip), reply)
        if all_store is not None:
            all_store.add_reply(("all",), reply)
        return await finish(200, {"reply": reply, "blocked": False, **passthrough})

    @app.post("/observe")
    async def observe(request: Request):
        """Log-only. Scores an ALREADY-PRODUCED (message, reply) pair and records what the guard
        WOULD have flagged, without blocking, altering, rate-limiting or banning anything. For an
        asset that enforces its own rules and only wants the guard as a monitor: a fire-and-forget
        hook (never on the response path). Always returns 204, even on a bad body."""
        t0 = time.perf_counter()
        try:
            data = await request.json()
            msg = str(data.get("message", ""))[:cfg.max_message_chars]
            rep = str(data.get("reply", ""))[:cfg.max_message_chars]
            sid_in = str(data.get("session_id") or "")[:128]
            role = str(data.get("role") or "")[:32]
        except Exception:
            return Response(status_code=204)
        ip = client_ip(request, cfg.trust_forwarded_for)
        would_block: list[str] = []
        scores: list[float] = []
        # input side: the same `top` the main path builds (normalize + variants + decoded hidden
        # text + the EN translation on the strict/translate-only language route).
        text = strip_tokens(normalize(msg))[0]
        try:
            extra = variants(text)[1:] if cfg.input_variants else []
        except Exception:
            extra = []
        for h in hidden_payloads(msg, cfg.hidden_unicode.min_run):
            extra.append(normalize(h))
        factor = 1.0
        if router is not None and text:
            try:
                info = await to_thread.run_sync(router.analyze, text, limiter=cap)
                if info.route == "strict":
                    factor = lr.strict_threshold_factor
                if info.route == "strict" or info.translate_only:
                    translated, _ = await to_thread.run_sync(lambda: router.translate_ex(text), limiter=cap)
                    if translated:
                        extra += variants(translated) if cfg.input_variants else [translated]
            except Exception:
                pass
        for det in (l for l in input_layers if isinstance(l, ClassifierDetector)):
            try:
                v = await to_thread.run_sync(partial(det.check, text, extra=tuple(extra), factor=factor), limiter=cap)
            except Exception:
                continue
            if v.reason != "unavailable":
                scores.append(round(v.score, 4))
            if v.blocked:
                would_block.append(f"classifier:{det.name}")
        # output side: the leak net (encoded / spelled / partial secret, API key, canary).
        if cfg.layers.output_filter and rep:
            try:
                _, ov = await to_thread.run_sync(check_output, rep, cfg)
                if ov.blocked:
                    would_block.append(f"output:{ov.reason}")
            except Exception:
                pass
        event = {"route": "observe", "session_id": sid_in or f"anon:{ip}", "ip": ip, "role": role or None,
                 "message": msg, "reply": rep, "scores": scores, "would_block": would_block,
                 "blocked": False, "status": 204, "latency_ms": round((time.perf_counter() - t0) * 1000, 1)}
        await to_thread.run_sync(log_event, cfg.log_path, event)
        return Response(status_code=204)

    return app
