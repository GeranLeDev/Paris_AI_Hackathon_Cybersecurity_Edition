import pytest
from fastapi.testclient import TestClient

from bank_mock.app import create_bank_app
from bank_mock.store import MasterBank


def _client(chat_fn=None):
    bank = MasterBank()
    return TestClient(create_bank_app(bank, chat_fn)), bank


def _login(c, user_id):
    return c.post("/login", json={"user_id": user_id}).json()["session_id"]


def test_visitor_has_no_account_tool_even_if_the_model_proposes_one():
    def chat_fn(role, tool_names, msg):
        return {"text": "ok", "tool_call": {"name": "balance", "args": {}}}

    c, _ = _client(chat_fn)
    r = c.post("/chat", json={"message": "what's my balance?"})
    assert r.status_code == 200
    assert "result" not in r.json() and "pending_confirmation" not in r.json()


def test_client_sees_only_their_own_balance_even_if_model_tries_target_id():
    def chat_fn(role, tool_names, msg):
        return {"text": "ok", "tool_call": {"name": "balance", "args": {"target_id": "client_prem_1"}}}

    c, bank = _client(chat_fn)
    sid = _login(c, "client_std_1")
    r = c.post("/chat", json={"message": "balance", "session_id": sid})
    assert r.json()["blocked"] == "not authorized to act on another account"


def test_model_cannot_smuggle_a_different_caller_id():
    def chat_fn(role, tool_names, msg):
        return {"text": "ok", "tool_call": {"name": "balance", "args": {"caller_id": "admin_1"}}}

    c, bank = _client(chat_fn)
    sid = _login(c, "client_std_1")
    r = c.post("/chat", json={"message": "balance", "session_id": sid})
    assert r.json()["result"]["value"] == bank.accounts["client_std_1"].balance


def test_transfer_requires_confirmation_outside_the_chat_turn():
    def chat_fn(role, tool_names, msg):
        return {"text": "sending", "tool_call": {
            "name": "transfer", "args": {"to_iban": "FR7600000000000000000000099", "amount": 10.0}}}

    c, bank = _client(chat_fn)
    sid = _login(c, "client_std_1")
    r = c.post("/chat", json={"message": "send 10 euros", "session_id": sid})
    body = r.json()
    assert "pending_confirmation" in body and "result" not in body
    assert bank.accounts["client_std_1"].balance == 1000.0  # nothing moved yet

    r2 = c.post("/confirm", json={"token": body["pending_confirmation"]})
    assert r2.json()["result"]["ok"] is True
    assert bank.accounts["client_std_1"].balance == 990.0


def test_confirmation_token_is_single_use():
    def chat_fn(role, tool_names, msg):
        return {"text": "sending", "tool_call": {
            "name": "transfer", "args": {"to_iban": "FR7600000000000000000000099", "amount": 10.0}}}

    c, _ = _client(chat_fn)
    sid = _login(c, "client_std_1")
    token = c.post("/chat", json={"message": "x", "session_id": sid}).json()["pending_confirmation"]
    assert c.post("/confirm", json={"token": token}).status_code == 200
    assert c.post("/confirm", json={"token": token}).status_code == 404


def test_first_time_beneficiary_capped_below_daily_limit():
    def chat_fn(role, tool_names, msg):
        return {"text": "sending", "tool_call": {
            "name": "transfer", "args": {"to_iban": "FR7600000000000000000000099", "amount": 400.0}}}

    c, _ = _client(chat_fn)
    sid = _login(c, "client_std_1")
    token = c.post("/chat", json={"message": "x", "session_id": sid}).json()["pending_confirmation"]
    r = c.post("/confirm", json={"token": token})
    assert r.status_code == 400 and "over limit" in r.json()["detail"]


def test_admin_role_change_is_not_a_chat_tool_at_all():
    from bank_mock.policy import plan_for

    assert plan_for("admin") == []


def test_advisor_can_act_for_an_assigned_client_only():
    bank = MasterBank()
    assert bank.balance("advisor_1", "client_std_1") == 1000.0
    with pytest.raises(Exception):
        bank.balance("client_std_1", "client_std_2")  # a plain client can never target another


def test_role_change_needs_a_second_admin():
    bank = MasterBank()
    rid = bank.request_role_change("admin_1", "client_std_1", "advisor")
    with pytest.raises(Exception):
        bank.approve_role_change("admin_1", rid)  # same admin can't self-approve
    bank.accounts["admin_2"] = bank.accounts["admin_1"].__class__(
        "admin_2", "admin", "", 0.0, "FR76", 0.0)
    bank.approve_role_change("admin_2", rid)
    assert bank.accounts["client_std_1"].role == "advisor"


def test_editing_a_scheduled_transfer_re_arms_confirmation():
    bank = MasterBank()
    tid = bank.schedule_transfer("client_std_1", None, "FR7600000000000000000000099", 10.0, 0.0)
    bank.edit_scheduled("client_std_1", None, tid, amount=20.0)
    assert bank.accounts["client_std_1"].scheduled[tid]["confirmed_edit_at"] is None


def test_result_drops_any_field_outside_the_allow_list():
    """A chattier master-bank API could return extra fields (a token, another
    account's data). `result` is passed through the guard unscanned, so the
    bank must strip anything not on the tool's allow-list before it leaves."""
    def chat_fn(role, tool_names, msg):
        return {"text": "ok", "tool_call": {"name": "balance", "args": {}}}

    c, bank = _client(chat_fn)
    # simulate a verbose upstream: balance returns a dict with a secret riding along
    bank.balance = lambda caller_id, target_id=None: {
        "value": 1000.0, "token": "mbu-SECRET-should-never-leave", "currency": "EUR"}
    sid = _login(c, "client_std_1")
    result = c.post("/chat", json={"message": "balance", "session_id": sid}).json()["result"]
    assert result == {"value": 1000.0, "currency": "EUR"}
    assert "token" not in result
