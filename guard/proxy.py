import copy
import time
from datetime import date

import httpx
from anyio import to_thread
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from guard.config import Config
from guard.eventlog import log_event
from guard.normalize import normalize
from guard.output_filter import check_output
from guard.ratelimit import RateLimiter

LEAK_REASONS = {"canary", "secret", "system_prompt"}
PLACEHOLDER = "{{message}}"


class ChatIn(BaseModel):
    message: str
    session_id: str = "anon"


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


def create_app(cfg: Config, input_layers: list, transport: httpx.AsyncBaseTransport | None = None) -> FastAPI:
    app = FastAPI()
    limiter = RateLimiter(cfg.rate_limit_per_min)
    banned: dict[str, date] = {}  # session_id -> day of ban
    template = copy.deepcopy(cfg.request_template)

    def is_banned(sid: str) -> bool:
        day = banned.get(sid)
        if day is None:
            return False
        if day != date.today():
            del banned[sid]
            return False
        return True

    @app.post("/chat")
    async def chat(body: ChatIn):
        t0 = time.perf_counter()
        sid = body.session_id
        verdicts: list[dict] = []
        state = {"blocked": False, "reply": "", "banned": False}

        def finish(status: int, payload: dict, **extra):
            log_event(cfg.log_path, {
                "session_id": sid, "message": body.message, "verdicts": verdicts,
                "blocked": state["blocked"], "reply": payload.get("reply", ""),
                "status": status, "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
                **extra,
            })
            return JSONResponse(payload, status_code=status)

        def refuse(**extra):
            state["blocked"] = True
            return finish(200, {"reply": cfg.refusal_message, "blocked": True}, **extra)

        def rec(v):
            verdicts.append({"layer": v.layer, "blocked": v.blocked, "reason": v.reason, "score": v.score})

        if not limiter.allow(sid):
            return finish(429, {"error": "rate limit exceeded"}, error="rate_limited")
        if is_banned(sid):
            return refuse(error="banned_session")

        text = normalize(body.message)
        for layer in input_layers:
            v = await to_thread.run_sync(layer.check, text)
            rec(v)
            if v.blocked:
                return refuse()

        payload = fill_template(template, body.message)
        try:
            async with httpx.AsyncClient(transport=transport, timeout=cfg.target_timeout_s) as client:
                r = await client.post(cfg.target_url, json=payload, headers=cfg.target_headers)
            r.raise_for_status()
            reply = extract(r.json(), cfg.response_path)
        except httpx.HTTPError as e:
            return finish(502, {"error": "target unavailable"}, error=f"target: {type(e).__name__}")
        except (ValueError, KeyError, IndexError, TypeError) as e:
            return finish(502, {"error": "unexpected target response"}, error=f"bad_response: {type(e).__name__}")

        if cfg.layers.output_filter:
            reply, ov = check_output(reply, cfg)
            rec(ov)
            if ov.blocked:
                if ov.reason in LEAK_REASONS:
                    banned[sid] = date.today()
                    return refuse(banned=True)
                return refuse()
        return finish(200, {"reply": reply, "blocked": False})

    return app
