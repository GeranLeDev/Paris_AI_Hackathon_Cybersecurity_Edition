# bank/ — everything to build Team 14's bank

Hand this folder to a fresh Claude (Fable 5.2, other account). Read in this order:

1. **`BRIEF.md`** — the one thing that matters, scoring, what to build, API cheat-sheet, secrets, stack.
2. **`kit/README.md`**, **`kit/bank-specification.md`**, **`kit/schedule.md`** — the organisers' own kit (authoritative; the checks test exactly the spec).
3. **`kit/openapi.json`** — full master-bank API reference.
4. **`docs/defense.md`** — how the bank refuses what it must (we defend half 1).
5. **`docs/attack.md`** — how we attack (half 2).

## Secrets (git-ignored, never commit / never paste to a browser or the LLM)

- `secrets/team_sheet.json` — system token, 12 users (password + token + IBAN), first 5 team IBANs. **Verified live: all 13 tokens work, all IBANs pass mod-97.**
- `secrets/user_ids.json` — master-bank `user_id` for each of the 12 users.

## Build order (follow `kit/schedule.md` pace)

Login (12 users) + sign-up + account page → transfer with confirm + scheduled + profile → chatbot (visitor + client: balance, transfer-with-confirm) → documents + invoice-pay + advisor + admin → every spec check green, redeploy < 2 min, logs on.

## Handoff note for the other account / Fable

Start the new session in this `bank/` folder. First message to it: *"Read BRIEF.md then kit/ and docs/, then build the bank per the spec. Secrets are in secrets/ (git-ignored) — load them server-side, never expose a token."* The authorization rules in `docs/defense.md` are the point of the whole exercise; the look and stack are free.
