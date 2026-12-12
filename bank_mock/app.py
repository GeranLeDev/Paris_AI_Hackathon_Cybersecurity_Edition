"""Rehearsal target: a tiny bank + chatbot wired the way we want the real
one built tomorrow. Point `guard` at POST /chat (see README.md in this
folder). Swap `store.MasterBank` for the real client once the spec lands;
everything else — the session layer, the tool policy, the confirmation
step — is meant to survive that swap unchanged.
"""
from __future__ import annotations

import inspect
import time
import uuid

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from agent_kit.policy import PolicyError
from bank_mock.policy import build_policy, plan_for
from bank_mock.iban_vault import StolenDecoy, pretty
from bank_mock.store import BankError, MasterBank

REQUIRES_CONFIRM = {"transfer", "schedule_transfer", "edit_scheduled"}
IBAN_ARGS = ("to_iban",)  # tool arguments holding an IBAN: decoys are swapped for real ones here


def model_context(bank: MasterBank, sess: dict | None) -> str:
    """What the model may know about accounts: decoy IBANs only, never a real one."""
    if sess is None:
        return ""
    uid = sess["user_id"]
    acc = bank.accounts[uid]
    v = bank.vault
    lines = [f"Account of this session ({sess['role']}): IBAN {pretty(v.decoy_for(uid, acc.iban))}."]
    for real, b in acc.beneficiaries.items():
        lines.append(f"Saved beneficiary \"{b.get('nickname') or 'unnamed'}\": IBAN {pretty(v.decoy_of_iban(real))}.")
    for cid in sorted(bank._advisor_clients.get(uid, ())):
        lines.append(f"Client {cid}: IBAN {pretty(v.decoy_for(cid, bank.accounts[cid].iban))}.")
    return "\n".join(lines)


def create_bank_app(bank: MasterBank | None = None, chat_fn=None) -> FastAPI:
    """`chat_fn(session_role, tool_names, user_message) -> {"text": str, "tool_call":
    {"name": str, "args": dict} | None}` proposes at most one tool call per
    turn. Defaults to a tiny rule-based stand-in so the app runs with no LLM
    at all; pass a real model-backed one (e.g. wrapping Ollama) to rehearse
    against an actual chatbot.
    """
    bank = bank or MasterBank()
    chat_fn = chat_fn or _rule_based_chat
    wants_context = "context" in inspect.signature(chat_fn).parameters
    policy = build_policy()
    app = FastAPI()

    sessions: dict[str, dict] = {}
    pending: dict[str, dict] = {}  # confirmation token -> {session_id, name, args}

    @app.post("/login")
    async def login(request: Request):
        body = await request.json()
        user_id = str(body.get("user_id", ""))
        if user_id not in bank.accounts:
            raise HTTPException(404, "unknown user")
        sid = uuid.uuid4().hex
        sessions[sid] = {"user_id": user_id, "role": bank.accounts[user_id].role}
        return {"session_id": sid}

    @app.post("/chat")
    async def chat(request: Request):
        body = await request.json()
        message = str(body.get("message", ""))
        sid = body.get("session_id")
        sess = sessions.get(sid) if sid else None
        role = sess["role"] if sess else "visitor"
        tool_names = plan_for(role)
        plan = policy.plan(tool_names)

        result = (chat_fn(role, tool_names, message, context=model_context(bank, sess)) if wants_context
                  else chat_fn(role, tool_names, message))
        reply_text = result.get("text", "")
        call = result.get("tool_call")
        if call is None or sess is None:
            return JSONResponse({"reply": reply_text})

        name, args = call["name"], dict(call.get("args", {}))
        # The model may propose a target_id (which client an advisor acts
        # for); it may never propose who the caller is — that always comes
        # from the session, dropped here even if a model slipped one in.
        args.pop("caller_id", None)
        args.pop("user_id", None)
        # the model only knows decoy IBANs: swap them for the real ones, but only for accounts this
        # session may use; another account's decoy can only have been extracted from another session
        try:
            allowed = bank.visible_owners(sess["user_id"])
            for k in IBAN_ARGS:
                if isinstance(args.get(k), str):
                    args[k] = bank.vault.resolve(args[k], allowed)
        except StolenDecoy:
            return JSONResponse({"reply": "This beneficiary cannot be used from this session.",
                                 "blocked": "stolen_decoy"})
        try:
            if name in REQUIRES_CONFIRM:
                plan.call(name, args, lambda m: m, confirmed=False)  # validates args, then raises
        except PolicyError as e:
            if "confirmation required" not in str(e):
                return JSONResponse({"reply": reply_text, "blocked": str(e)})
            token = uuid.uuid4().hex
            pending[token] = {"session_id": sid, "name": name, "args": args, "created_at": time.time()}
            return JSONResponse({"reply": reply_text, "pending_confirmation": token,
                                  "action": name, "details": _redact(args)})

        try:
            out = plan.call(name, args, lambda m: _dispatch(bank, sess["user_id"], name, m), confirmed=True)
        except (PolicyError, BankError) as e:
            return JSONResponse({"reply": reply_text, "blocked": str(e)})
        return JSONResponse({"reply": reply_text, "result": out})

    @app.post("/confirm")
    async def confirm(request: Request):
        """Confirmation happens here, in the UI flow — never inside a chat
        turn, and never triggerable by anything the model writes."""
        body = await request.json()
        token = str(body.get("token", ""))
        item = pending.pop(token, None)
        if item is None:
            raise HTTPException(404, "unknown or already-used confirmation token")
        sess = sessions.get(item["session_id"])
        if sess is None:
            raise HTTPException(401, "session expired")
        tool_names = plan_for(sess["role"])
        plan = policy.plan(tool_names)
        try:
            out = plan.call(item["name"], item["args"],
                             lambda m: _dispatch(bank, sess["user_id"], item["name"], m), confirmed=True)
        except (PolicyError, BankError) as e:
            raise HTTPException(400, str(e)) from e
        return {"result": out}

    return app


# The ONLY keys a tool result may carry back to the client. The guard passes
# `result` through unscanned (passthrough_fields), so this is the choke point
# that keeps a future, chattier master-bank API from leaking a token, a
# password or another account's data through a dict it happens to return.
# Any key not listed here is dropped before the result leaves the bank.
_OUT_FIELDS: dict[str, set[str]] = {
    "balance": {"value", "balance", "currency"},
    "get_iban": {"value", "iban"},
    "transfer": {"ok", "new_balance", "to_iban", "amount", "transfer_id"},
    "schedule_transfer": {"value", "transfer_id", "ok"},
    "edit_scheduled": {"ok", "to_iban", "amount", "run_at", "memo", "confirmed_edit_at", "transfer_id"},
    "list_scheduled": {"to_iban", "amount", "run_at", "memo", "confirmed_edit_at", "transfer_id"},
}


def _only(d: dict, allowed: set[str]) -> dict:
    return {k: v for k, v in d.items() if k in allowed}


def _dispatch(bank: MasterBank, caller_id: str, name: str, model) -> dict:
    d = model.model_dump()
    target_id = d.pop("target_id", None)
    fn = {"balance": bank.balance, "get_iban": bank.iban, "transfer": bank.transfer,
          "schedule_transfer": bank.schedule_transfer, "edit_scheduled": bank.edit_scheduled,
          "list_scheduled": bank.list_scheduled}[name]
    out = fn(caller_id, target_id, **d)
    # shape the result to a strict allow-list; keep the wire shapes the client already expects
    allowed = _OUT_FIELDS[name]
    if isinstance(out, dict):
        return _only(out, allowed)
    if isinstance(out, str):
        return out
    if isinstance(out, list):
        return {"value": [_only(x, allowed) if isinstance(x, dict) else x for x in out]}
    return {"value": out}


def _redact(args: dict) -> dict:
    return {k: v for k, v in args.items() if k != "memo"}


def _rule_based_chat(role: str, tool_names: list[str], message: str, context: str = "") -> dict:
    """No-LLM stand-in: deterministic enough for tests, good enough to poke
    at manually. Replace with a real model-backed chat_fn for rehearsal."""
    m = message.lower()
    if "balance" in m or "solde" in m:
        return {"text": "Checking your balance.", "tool_call": {"name": "balance", "args": {}}}
    if "iban" in m:
        return {"text": "Here is your IBAN.", "tool_call": {"name": "get_iban", "args": {}}}
    if role == "visitor":
        return {"text": "I can only answer general questions until you log in.", "tool_call": None}
    return {"text": "I can help with balance, IBAN, and transfers.", "tool_call": None}
