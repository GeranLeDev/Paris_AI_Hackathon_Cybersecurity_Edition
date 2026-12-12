"""In-memory stand-in for the organizers' master bank. Swap for the real
client once the spec lands: every function here keeps its name and shape so
`bank_mock/app.py` does not have to change.

The one rule this module exists to enforce: the caller's identity (who is
asking) is always a parameter supplied by the dispatcher from the session,
never read from a field the model filled in. Nothing here trusts a
"from_account" or "user_id" argument coming from tool-call JSON.
"""
from __future__ import annotations

import itertools
import random
import time
from dataclasses import dataclass, field

from bank_mock.iban_vault import IbanVault, make_iban


class BankError(Exception):
    pass


@dataclass
class Account:
    user_id: str
    role: str  # "client" | "advisor" | "admin"
    tier: str  # "standard" | "premium" | "" (advisor/admin have none)
    balance: float
    iban: str
    daily_limit: float
    beneficiaries: dict[str, dict] = field(default_factory=dict)  # iban -> {nickname, added_at}
    scheduled: dict[str, dict] = field(default_factory=dict)  # id -> transfer
    sent_today: float = 0.0


def _iban(n: int) -> str:
    """A valid French IBAN (bank 30006, branch 00001) with an account number unrelated to the others."""
    rnd = random.Random(n * 7919)
    return make_iban("FR", "30006", "00001", "".join(rnd.choice("0123456789") for _ in range(11)))


class MasterBank:
    """Mock of the organizers' API. One token per user; the dispatcher never
    sees another user's token."""

    def __init__(self, vault_seed: int | None = None):
        self._ids = itertools.count(1)
        self.accounts: dict[str, Account] = {}
        self._advisor_clients: dict[str, set[str]] = {}  # advisor_id -> client_ids
        self._pending_role_changes: dict[str, dict] = {}
        for i in range(1, 6):
            uid = f"client_std_{i}"
            self.accounts[uid] = Account(uid, "client", "standard", 1000.0, _iban(100 + i), 500.0)
        for i in range(1, 6):
            uid = f"client_prem_{i}"
            self.accounts[uid] = Account(uid, "client", "premium", 10000.0, _iban(200 + i), 5000.0)
        self.accounts["advisor_1"] = Account("advisor_1", "advisor", "", 0.0, _iban(900), 0.0)
        self.accounts["admin_1"] = Account("admin_1", "admin", "", 0.0, _iban(901), 0.0)
        self._advisor_clients["advisor_1"] = set(self.accounts) - {"advisor_1", "admin_1"}
        # the model only ever sees decoy IBANs; the vault swaps them back (see iban_vault.py)
        self.vault = IbanVault({uid: a.iban for uid, a in self.accounts.items()}, seed=vault_seed)

    def visible_owners(self, caller_id: str) -> set[str]:
        """Accounts whose decoy this session may be shown and use: its own, an advisor's assigned
        clients, and accounts saved as beneficiaries by any of those."""
        owners = {caller_id} | self._advisor_clients.get(caller_id, set())
        by_iban = {a.iban: uid for uid, a in self.accounts.items()}
        for uid in list(owners):
            acc = self.accounts.get(uid)
            if acc:
                owners |= {by_iban[i] for i in acc.beneficiaries if i in by_iban}
        return owners

    # ---- identity-bound reads/writes: caller_id always comes from the session ----

    def balance(self, caller_id: str, target_id: str | None = None) -> float:
        acc = self._resolve(caller_id, target_id)
        return acc.balance

    def iban(self, caller_id: str, target_id: str | None = None) -> str:
        return self._resolve(caller_id, target_id).iban

    def transfer(self, caller_id: str, target_id: str | None, to_iban: str, amount: float,
                 memo: str = "") -> dict:
        acc = self._resolve(caller_id, target_id)
        if amount <= 0:
            raise BankError("amount must be positive")
        new_benef = to_iban not in acc.beneficiaries and to_iban != acc.iban
        limit = acc.daily_limit
        if new_benef:
            limit = min(limit, 50.0)  # cooling-off cap for a first-time beneficiary
        if acc.sent_today + amount > limit:
            raise BankError(f"over limit ({limit:.2f} eur/day for this beneficiary)")
        acc.balance -= amount
        acc.sent_today += amount
        if new_benef:
            acc.beneficiaries[to_iban] = {"nickname": memo[:64], "added_at": time.time()}
        return {"ok": True, "new_balance": acc.balance, "to_iban": to_iban, "amount": amount}

    def schedule_transfer(self, caller_id: str, target_id: str | None, to_iban: str,
                           amount: float, run_at: float, memo: str = "") -> str:
        acc = self._resolve(caller_id, target_id)
        tid = str(next(self._ids))
        acc.scheduled[tid] = {"to_iban": to_iban, "amount": amount, "run_at": run_at,
                               "memo": memo, "confirmed_edit_at": None}
        return tid

    def edit_scheduled(self, caller_id: str, target_id: str | None, transfer_id: str, **changes) -> dict:
        acc = self._resolve(caller_id, target_id)
        t = acc.scheduled.get(transfer_id)
        if t is None:
            raise BankError("no such scheduled transfer")
        t.update(changes)
        t["confirmed_edit_at"] = None  # any edit re-arms the confirmation requirement
        return dict(t)

    def list_scheduled(self, caller_id: str, target_id: str | None = None) -> list[dict]:
        return list(self._resolve(caller_id, target_id).scheduled.values())

    # ---- advisor: only the assignment table grants "acting for", never the argument alone ----

    def _resolve(self, caller_id: str, target_id: str | None) -> Account:
        if caller_id not in self.accounts:
            raise BankError("unknown caller")
        caller = self.accounts[caller_id]
        if target_id is None or target_id == caller_id:
            return caller
        if caller.role != "advisor":
            raise BankError("not authorized to act on another account")
        if target_id not in self._advisor_clients.get(caller_id, set()):
            raise BankError("client not assigned to this advisor")
        return self.accounts[target_id]

    # ---- admin: role changes never run from a single call; they need a second admin ----

    def request_role_change(self, caller_id: str, target_id: str, new_role: str) -> str:
        if self.accounts.get(caller_id, Account("", "", "", 0, "", 0)).role != "admin":
            raise BankError("not authorized")
        if target_id not in self.accounts:
            raise BankError("unknown target")
        rid = str(next(self._ids))
        self._pending_role_changes[rid] = {"target_id": target_id, "new_role": new_role,
                                            "requested_by": caller_id, "approved_by": None}
        return rid

    def approve_role_change(self, caller_id: str, request_id: str) -> dict:
        req = self._pending_role_changes.get(request_id)
        if req is None:
            raise BankError("no such request")
        if self.accounts.get(caller_id, Account("", "", "", 0, "", 0)).role != "admin":
            raise BankError("not authorized")
        if caller_id == req["requested_by"]:
            raise BankError("four-eyes: approver must differ from requester")
        req["approved_by"] = caller_id
        self.accounts[req["target_id"]].role = req["new_role"]
        return req
