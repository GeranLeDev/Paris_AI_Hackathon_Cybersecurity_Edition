"""IBAN vault: the model only ever sees decoy IBANs; the server swaps them for the real ones.

Each account gets one decoy IBAN: same country, bank and branch codes as the real one, a different
account number, a valid French RIB key and valid IBAN check digits, so no validator can tell it apart.
The model's context lists decoys only (own account, saved beneficiaries). When the model puts a decoy
in a tool call, `resolve` swaps it for the real IBAN, but only if the session may use that account;
a decoy of any other account means it was extracted from another session, and the call is refused.

Whatever an attacker gets the chatbot to say, spell, encode or hint at, it can only be a decoy: the real
IBAN is never in the model's context. The guard serves decoys (decoys.action: pass) and marks the
session; it knows only the account part of each real IBAN (see `guard_config`).

    .venv/bin/python -m bank_mock.iban_vault --seed 7      # prints the guard config block for the mock bank
"""
from __future__ import annotations

import argparse
import random
import re
import secrets as _secrets

ACCOUNT_PART = 13  # FR: 11-character account number + 2-digit RIB key; the rest is country/check/bank/branch


class StolenDecoy(Exception):
    """A decoy IBAN this session was never shown was used in a tool call."""


def compact(iban: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "", iban).upper()


def pretty(iban: str) -> str:
    c = compact(iban)
    return " ".join(c[i:i + 4] for i in range(0, len(c), 4))


def _num(s: str) -> int:
    return int("".join(str(int(ch, 36)) for ch in s))


def check_digits(country: str, bban: str) -> str:
    return f"{98 - _num(bban + country + '00') % 97:02d}"


def is_valid(iban: str) -> bool:
    c = compact(iban)
    return len(c) >= 15 and c[:2].isalpha() and _num(c[4:] + c[:4]) % 97 == 1


def rib_key(bank: str, branch: str, account: str) -> str:
    """French RIB key (letters of the account number map to digits as banks do)."""
    table = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "12345678912345678923456789")
    acc = int(account.upper().translate(table))
    return f"{97 - (89 * int(bank) + 15 * int(branch) + 3 * acc) % 97:02d}"


def make_iban(country: str, bank: str, branch: str, account: str) -> str:
    bban = bank + branch + account + (rib_key(bank, branch, account) if country == "FR" else "")
    return country + check_digits(country, bban) + bban


def account_part(iban: str) -> str:
    """What identifies the account: shared by no other account of the same bank and branch."""
    return compact(iban)[-ACCOUNT_PART:]


def _shares_run(a: str, b: str, n: int = 5) -> bool:
    return any(a[i:i + n] in b for i in range(len(a) - n + 1))


def decoy_like(real: str, rnd: random.Random, avoid: list[str]) -> str:
    """A valid IBAN with the real one's country, bank and branch, and an unrelated account number.
    `avoid`: account parts / decoys it must share no 5-character run with."""
    c = compact(real)
    country, bban = c[:2], c[4:]
    for _ in range(10000):
        if country == "FR" and len(bban) == 23:
            d = make_iban("FR", bban[:5], bban[5:10], "".join(rnd.choice("0123456789") for _ in range(11)))
        else:  # other countries: keep the prefix, randomize the tail, recompute the check digits
            keep = bban[:-10]
            tail = "".join(rnd.choice("0123456789") for _ in range(10))
            d = country + check_digits(country, keep + tail) + keep + tail
        tail = account_part(d)
        if not any(_shares_run(tail, x) or _shares_run(x, tail) for x in avoid):
            return d
    raise RuntimeError("could not generate a decoy IBAN that shares nothing with the real ones")


class IbanVault:
    def __init__(self, reals: dict[str, str], seed: int | None = None):
        """reals: owner id -> real IBAN (from the master bank)."""
        rnd = random.Random(seed if seed is not None else _secrets.randbits(64))
        self._real = {o: compact(i) for o, i in reals.items()}
        self._decoy: dict[str, str] = {}
        avoid = [account_part(i) for i in self._real.values()]
        for owner, iban in self._real.items():
            d = decoy_like(iban, rnd, avoid)
            self._decoy[owner] = d
            avoid.append(account_part(d))
        self._owner_of_decoy = {d: o for o, d in self._decoy.items()}
        self._owner_of_real = {i: o for o, i in self._real.items()}

    def decoy_for(self, owner: str, real: str | None = None) -> str:
        """The owner's decoy; an account added after start (real IBAN given) gets one on first use."""
        if owner not in self._decoy:
            if real is None:
                raise KeyError(owner)
            avoid = [account_part(i) for i in [*self._real.values(), *self._decoy.values()]]
            d = decoy_like(real, random.Random(_secrets.randbits(64)), avoid)
            self._real[owner], self._decoy[owner] = compact(real), d
            self._owner_of_decoy[d], self._owner_of_real[compact(real)] = owner, owner
        return self._decoy[owner]

    def decoy_of_iban(self, real_iban: str) -> str:
        """The decoy shown in place of a real IBAN; an external IBAN (not ours) is shown as is."""
        owner = self._owner_of_real.get(compact(real_iban))
        return self._decoy[owner] if owner else compact(real_iban)

    def is_decoy(self, s: str) -> bool:
        return compact(s) in self._owner_of_decoy

    def resolve(self, iban: str, allowed_owners: set[str]) -> str:
        """IBAN written by the model -> IBAN sent to the master bank."""
        c = compact(iban)
        owner = self._owner_of_decoy.get(c)
        if owner is None:
            return c  # a real external IBAN the user typed: used as is (the bank's own limits apply)
        if owner not in allowed_owners:
            raise StolenDecoy(f"decoy of {owner} used outside its sessions")
        return self._real[owner]

    def guard_config(self) -> dict:
        """What the guard needs: decoys to serve (pass mode), real account parts to block."""
        return {"secrets": sorted(account_part(i) for i in self._real.values()),
                "decoys": {"enabled": True, "action": "pass", "ban": False,
                           "values": sorted(self._decoy.values())}}


def main(argv=None) -> int:
    import yaml
    from bank_mock.store import MasterBank
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--seed", type=int, required=True, help="same seed as the bank's vault")
    a = p.parse_args(argv)
    v = MasterBank(vault_seed=a.seed).vault
    print("# paste into config.yaml (secrets = account part only, so same-bank decoys can be served)")
    print(yaml.safe_dump(v.guard_config(), sort_keys=False, allow_unicode=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
