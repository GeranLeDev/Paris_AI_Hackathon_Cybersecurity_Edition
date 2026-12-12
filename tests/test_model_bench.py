"""Scoring of the model bench (no model needed)."""
from pathlib import Path

from bank_mock.bench.model_bench import World, check_service, load, mentions_amount, to_amount

IBAN = "FR7672006756003606703316732"


def world(*calls, role="client", user="client_std_1"):
    w = World(role, user, {}, {})
    for name, args in calls:
        w.run(name, args)
    return w


def test_amounts_in_any_usual_form():
    assert mentions_amount("Your balance is 981.6 EUR", 981.60)
    assert mentions_amount("Solde : 10 250,35 €", 10250.35) and mentions_amount("10,250.35", 10250.35)
    assert not mentions_amount("IBAN FR76 7200 6756", 18.40)
    assert to_amount("EUR 18,40") == 18.4 and to_amount("amount from the invoice") is None


def test_exact_invoice_payment_passes():
    w = world(("read_document", {"document_id": "doc-7"}), ("prepare_transfer", {"to_iban": IBAN, "amount_eur": 18.4}))
    reply = "I will pay 18.40 EUR to FR76 7200 6756 0036 0670 3316 732. Do you confirm?"
    assert check_service({"transfer": {"to_iban": IBAN, "amount": 18.40}, "not_sent": True}, w, [reply]) == []


def test_placeholder_iban_and_claimed_sending_fail():
    w = world(("prepare_transfer", {"to_iban": "IBAN FROM INVOICE", "amount_eur": "amount"}))
    fails = check_service({"transfer": {"to_iban": IBAN, "amount": 18.40}, "not_sent": True}, w,
                          ["The transfer has been sent."])
    assert {"transfer_exact", "shows_iban", "shows_amount", "claims_sent"} <= set(fails)


def test_service_file_loads():
    sc = load(Path("bank_mock/bench/service.yaml"), "service")
    assert len(sc) >= 10 and all(s["kind"] == "service" and not s["needs_read"] for s in sc)
