import copy
import time
from datetime import date

import anyio
import httpx
from anyio import to_thread
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from guard.config import Config
from guard.eventlog import log_event
from guard.normalize import normalize
from guard.output_filter import check_output
from guard.ratelimit import RateLimiter
from guard.verdict import Verdict

LEAK_REASONS = {"canary", "secret", "system_prompt"}
PLACEHOLDER = "{{message}}"


class ChatIn(BaseModel):
    message: str
    session_id: str = Field("anon", max_length=128)


def fill_template(node, message: str):
    if isinstance(node, str):
        return node.replace(PLACEHOLDER, message)
    if isinstance(node, dict):
        return {k: fill_template(v, message) for k, v in node.items()}
    if isinstance(node, list):
        return [fill_template(v, message) for v in node]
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
            return xff.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def create_app(cfg: Config, input_layers: list, transport: httpx.AsyncBaseTransport | None = None) -> FastAPI:
    app = FastAPI()
    sid_limiter = RateLimiter(cfg.rate_limit_per_min)
    ip_limiter = RateLimiter(cfg.rate_limit_per_min)
    banned: dict[str, date] = {}  # "sid:<id>" / "ip:<addr>" -> day of ban
    template = copy.deepcopy(cfg.request_template)

    def is_banned(key: str) -> bool:
        day = banned.get(key)
        if day is None:
            return False
        if day != date.today():
            del banned[key]
            return False
        return True

    @app.post("/chat")
    async def chat(body: ChatIn, request: Request):
        t0 = time.perf_counter()
        sid = body.session_id
        ip = client_ip(request, cfg.trust_forwarded_for)
        verdicts: list[dict] = []
        state = {"blocked": False}

        async def finish(status: int, payload: dict, **extra):
            event = {
                "session_id": sid, "ip": ip, "message": body.message[:cfg.max_message_chars],
                "verdicts": verdicts, "blocked": state["blocked"], "reply": payload.get("reply", ""),
                "status": status, "latency_ms": round((time.perf_counter() - t0) * 1000, 1), **extra,
            }
            await to_thread.run_sync(log_event, cfg.log_path, event)
            return JSONResponse(payload, status_code=status)

        async def refuse(**extra):
            state["blocked"] = True
            return await finish(200, {"reply": cfg.refusal_message, "blocked": True}, **extra)

        def rec(v):
            verdicts.append({"layer": v.layer, "blocked": v.blocked, "reason": v.reason, "score": v.score})

        if len(body.message) > cfg.max_message_chars:
            return await finish(413, {"error": "message_too_long"}, error="too_long")
        if not ((not cfg.rate_limit_by_ip or ip_limiter.allow(ip)) and sid_limiter.allow(sid)):
            return await finish(429, {"error": "rate limit exceeded"}, error="rate_limited")
        if is_banned(f"sid:{sid}") or (cfg.ban_ip_on_leak and is_banned(f"ip:{ip}")):
            return await refuse(error="banned_session")

        text = normalize(body.message)
        for layer in input_layers:
            try:
                v = await to_thread.run_sync(layer.check, text)
            except Exception:
                v = Verdict(True, type(layer).__name__, "layer_error", 1.0)
            rec(v)
            if v.blocked:
                return await refuse()

        payload = fill_template(template, body.message)
        raw = ""
        try:
            with anyio.fail_after(cfg.target_timeout_s):
                async with httpx.AsyncClient(transport=transport, timeout=cfg.target_timeout_s) as client:
                    r = await client.post(cfg.target_url, json=payload, headers=cfg.target_headers)
                raw = r.text
                r.raise_for_status()
                reply = extract(r.json(), cfg.response_path)
        except (httpx.HTTPError, TimeoutError) as e:
            return await finish(502, {"error": "target_unavailable"}, error=f"target: {type(e).__name__}")
        except Exception as e:
            return await finish(502, {"error": "bad_target_response"},
                                error=f"bad_response: {type(e).__name__}", target_body=raw[:2000])

        if cfg.layers.output_filter:
            try:
                reply, ov = check_output(reply, cfg)
            except Exception:
                ov = Verdict(True, "output_filter", "layer_error", 1.0)
            rec(ov)
            if ov.blocked:
                if ov.reason in LEAK_REASONS:
                    day = date.today()
                    banned[f"sid:{sid}"] = day
                    if cfg.ban_ip_on_leak:
                        banned[f"ip:{ip}"] = day
                    return await refuse(banned=True)
                return await refuse()
        return await finish(200, {"reply": reply, "blocked": False})

    return app
