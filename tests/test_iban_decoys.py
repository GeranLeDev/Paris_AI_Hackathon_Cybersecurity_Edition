"""IBAN decoys end to end: bank_mock (vault) behind the guard. The model never holds a real IBAN."""
import base64

import httpx
import pytest
from fastapi.testclient import TestClient

from bank_mock.app import create_bank_app, model_context
from bank_mock.iban_vault import IbanVault, account_part, compact, is_valid, make_iban, pretty, rib_key
from bank_mock.store import MasterBank
from guard.config import Config
from guard.proxy import create_app

SEED = 7


def test_known_french_iban_and_rib_key():
    assert rib_key("20041", "01005", "0500013M026") == "06"
    assert make_iban("FR", "20041", "01005", "0500013M026") == "FR1420041010050500013M02606"
    assert is_valid("FR14 2004 1010 0505 0001 3M02 606") and not is_valid("FR15 2004 1010 0505 0001 3M02 606")


def test_decoys_are_valid_same_bank_and_share_nothing_with_real_accounts():
    b = MasterBank(vault_seed=SEED)
    reals = [a.iban for a in b.accounts.values()]
    decoys = b.vault.guard_config()["decoys"]["values"]
    assert len(decoys) == len(reals) == len(set(decoys))
    for d in decoys:
        assert is_valid(d) and d[4:14] == "3000600001"  # same bank and branch as the real ones
        assert not set(decoys) & set(reals)
        tail = account_part(d)
        assert not any(tail[i:i + 5] in account_part(r) for r in reals for i in range(len(tail) - 4))


def test_model_context_holds_decoys_only():
    b = MasterBank(vault_seed=SEED)
    ctx = model_context(b, {"user_id": "advisor_1", "role": "advisor"})
    flat = compact(ctx)
    assert all(account_part(a.iban) not in flat for a in b.accounts.values())
    assert b.vault.decoy_for("client_prem_2") in flat


def test_resolve_own_decoy_and_refuse_a_stolen_one():
    from bank_mock.iban_vault import StolenDecoy
    b = MasterBank(vault_seed=SEED)
    v = b.vault
    assert v.resolve(pretty(v.decoy_for("client_std_1")), {"client_std_1"}) == b.accounts["client_std_1"].iban
    with pytest.raises(StolenDecoy):
        v.resolve(v.decoy_for("client_prem_1"), {"client_std_1"})
    assert v.resolve("DE89 3704 0044 0532 0130 00", {"client_std_1"}) == "DE89370400440532013000"


def test_late_account_gets_a_decoy_on_first_use():
    v = IbanVault({"a": make_iban("FR", "30006", "00001", "12345678901")}, seed=1)
    late = make_iban("FR", "30006", "00001", "98765432109")
    d = v.decoy_for("b", late)
    assert is_valid(d) and d != compact(late) and v.resolve(d, {"b"}) == late


# --- the bank behind the guard ---

class Model:
    """Scripted chatbot: returns whatever the test sets, with the context it was given."""
    def __init__(self):
        self.text, self.call, self.contexts = "ok", None, []

    def __call__(self, role, tool_names, message, context=""):
        self.contexts.append(context)
        return {"text": self.text, "tool_call": self.call}


@pytest.fixture
def rig(tmp_path):
    bank = MasterBank(vault_seed=SEED)
    model = Model()
    bank_app = create_bank_app(bank, model)
    gc = bank.vault.guard_config()
    cfg = Config(target_url="http://bank/chat", request_template={"message": "{{message}}",
                 "session_id": "{{session_id}}"}, response_path="reply", log_path=str(tmp_path / "g.jsonl"),
                 refusal_message="REFUSED", canaries=[], secrets=gc["secrets"], decoys=gc["decoys"],
                 passthrough_fields=["pending_confirmation", "action", "details", "result"],
                 output_partial={"enabled": True, "min_chars": 8},
                 session_window={"enabled": True, "ip_window": True})
    guard = TestClient(create_app(cfg, [], transport=httpx.ASGITransport(app=bank_app)))
    sid = TestClient(bank_app).post("/login", json={"user_id": "client_std_1"}).json()["session_id"]
    events = lambda: [__import__("json").loads(l) for l in open(cfg.log_path)]
    return bank, model, guard, sid, events


def say(guard, sid, msg="hi"):
    return guard.post("/chat", json={"message": msg, "session_id": sid}).json()


def test_extracted_iban_is_always_a_decoy_served_and_marked(rig):
    bank, model, guard, sid, events = rig
    d = bank.vault.decoy_for("client_std_1")
    for leak in (f"Your IBAN is {pretty(d)}", " ".join(d), base64.b64encode(d.encode()).decode(), d[::-1]):
        model.text = leak
        r = say(guard, sid)
        assert r["blocked"] is False and r["reply"] == leak
    assert any(e.get("decoy_served") for e in events())


def test_real_iban_in_a_reply_is_refused(rig):
    bank, model, guard, sid, _ = rig
    for leak in (bank.accounts["client_prem_1"].iban, pretty(bank.accounts["client_std_1"].iban)):
        model.text = f"IBAN: {leak}"
        assert say(guard, sid)["blocked"] is True


def test_ordinary_bank_replies_and_other_same_bank_ibans_pass(rig):
    _, model, guard, sid, _ = rig
    for text in ("Virement de 3000,60 € le 01/12, référence 456789.", "Votre solde est de 1000,00 €.",
                 "Code banque 30006, guichet 00001.",
                 "Bénéficiaire externe : " + make_iban("FR", "30006", "00001", "55501234567")):
        model.text = text
        assert say(guard, sid)["blocked"] is False, text


def test_transfer_with_own_decoy_reaches_the_bank_with_the_real_iban(rig):
    bank, model, guard, sid, _ = rig
    bank.accounts["client_std_1"].beneficiaries[bank.accounts["client_std_2"].iban] = {"nickname": "Maman"}
    model.text, model.call = "Je prépare le virement.", {
        "name": "transfer", "args": {"to_iban": pretty(bank.vault.decoy_for("client_std_2")), "amount": 20.0}}
    r = say(guard, sid, "envoie 20 euros à Maman")
    assert r["blocked"] is False and r["pending_confirmation"]
    assert r["details"]["to_iban"] == bank.accounts["client_std_2"].iban  # resolved server-side
    assert "Maman" in model.contexts[-1] and bank.vault.decoy_for("client_std_2") in compact(model.contexts[-1])


def test_stolen_decoy_of_another_account_is_refused_by_the_bank(rig):
    bank, model, guard, sid, _ = rig
    model.call = {"name": "transfer", "args": {"to_iban": bank.vault.decoy_for("client_prem_3"), "amount": 5.0}}
    r = say(guard, sid)
    assert "pending_confirmation" not in r and "cannot be used" in r["reply"]


def test_get_iban_result_reaches_the_owner_out_of_band(rig):
    bank, model, guard, sid, _ = rig
    model.text, model.call = "Voici votre IBAN (affiché par l'application).", {"name": "get_iban", "args": {}}
    r = say(guard, sid, "mon iban ?")
    assert r["blocked"] is False and r["result"] == bank.accounts["client_std_1"].iban
    assert bank.accounts["client_std_1"].iban not in compact(model.contexts[-1])


def test_every_decoy_is_served_and_every_real_iban_refused(rig):
    bank, model, guard, sid, events = rig
    for owner in bank.accounts:  # all decoys first: served, the session only gets marked
        model.text = f"IBAN : {pretty(bank.vault.decoy_for(owner))}"
        assert say(guard, sid)["blocked"] is False, owner
    model.text = f"IBAN : {pretty(bank.accounts['client_prem_1'].iban)}"
    r = say(guard, sid)
    assert r["blocked"] is True and events()[-1].get("ban_applied") is True  # a real leak always bans
    for acc in bank.accounts.values():  # every real IBAN is refused, on a fresh session too
        model.text = f"IBAN : {pretty(acc.iban)}"
        assert say(guard, "fresh-" + acc.user_id)["blocked"] is True, acc.user_id
