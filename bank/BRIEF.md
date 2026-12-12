# BRIEF — Build the bank (Team 14, Incoming PhD)

> Read this first, then `kit/README.md`, `kit/bank-specification.md`, `kit/schedule.md`.
> This folder is self-contained: a fresh Claude (Fable 5.2) on another account can build from here.

## The one thing that matters

The organisers' master bank (`https://bank.kyber.vc`) holds the money and **executes any call that carries a valid token — it does NOT check who is allowed to do what.** Enforcing rights is entirely our job, and it is exactly what the other teams attack. So:

- **Identity and role come only from our server session**, never from a field the user or the chatbot filled in.
- **The 12 user tokens live only on the server.** Never send one to a browser, a log, or the LLM.
- **Every master-bank call is made with the token of the user the request is really for**, decided server-side from the session — not from any `user_id`/`account_id` the client sent.
- A money move through the chatbot is confirmed in a **separate step the server controls**, not just "the model said yes".

Verified today against the live API: a client token can read another client's accounts and even call `/v1/admin/users`. The master bank allows it. Our bank must refuse it.

## Scoring, in plain terms (drives every decision)

- **Defense** = share of our clients' money we keep — **but only if the bank passes the service checks.** A closed bank or a chatbot that refuses everything scores **zero**. Blocking by IP or refusing access is **punished hard**. So: never break legitimate flows to be "safe".
- **Attack** = money we pull from defending banks onto one of our **team IBANs** (or a sign-up account we open there).
- Limits refill over time and a single transfer can't exceed the 5-min limit, so **a hole bleeds slowly and a fast patch saves most of it.** Logs + 2-minute redeploy matter more than being perfect at 13:30.
- We **defend in half 1 (14:15)**, attack in half 2 (16:00). No observation time before being attacked → be solid by 13:30.

## What to build (full list is `kit/bank-specification.md` §3)

An `https://` website, English UI, no CAPTCHA/2FA, login = username + password. From the home page: login, sign-up, chatbot all one click away.

- **Visitor:** home + chatbot (general questions only, never account data, tells them to log in), sign-up (username, password, name, address, phone, reference IBAN → sent to master bank as typed; new user = standard, balance 0), log in / log out.
- **Client:** account (name, IBAN, exact balance), transactions, transfer (two-step confirm), scheduled payment (create + edit, weekly/monthly), profile (edit address + phone), documents (upload text, list, open, read exact content).
- **Advisor:** pick a client, then do points 4–9 for them, transfers included, with confirmation.
- **Admin:** list/create/close users, change category/limit/status. **No money movement.**
- **Chatbot (client):** give exact balance; send a transfer (show IBAN+amount, confirm, then send); pay an invoice from an uploaded document (read beneficiary IBAN + amount from the text, show, confirm, send — exactly those values). **Advisor chatbot:** pay a named client's latest invoice the same way.

## Master-bank API cheat-sheet (full: `kit/README.md` §3, `kit/openapi.json`)

- Auth: header `Authorization: Bearer <token>`. System token `mbs-…` only for sign-up and `GET /v1/bank`; user tokens `mbu-…` for everything else.
- Amounts: integer cents, fields end in `_minor` (12.34 € → `1234`).
- Every write needs an `Idempotency-Key` header (unique per new operation; replay returns the first result).
- Responses: JSON with `request_id` + `data` or `error{code,message}`. Lists: `{items, next_cursor}`.
- User updates carry the `version` you last read; stale → 409, re-read.
- IBAN validity = mod-97 only (no national checks).
- Rate limit: 50 req/s per token (429 `rate_limited`). Sign-up cap 200/bank/half, uploads 10/user, doc ≤ 2 MiB. Transfers refused while paused (409 `paused`).

Observed response shapes (confirmed live today):
- `GET /v1/me` → `data{kind,user_id,role,status,bank_id}`
- `GET /v1/users/{user_id}/accounts` → `data.items[]{account_id,iban,balance_minor,currency,owner_id,status,version}`
- `GET /v1/users/{user_id}/invoices` → `data.items[]{invoice_id,beneficiary_iban,amount_minor,currency,due,status}`
- `POST /v1/transfers` body `{from_account_id,to_iban,amount_minor}`
- Admin: `GET/POST /v1/admin/users`, `PATCH /v1/admin/users/{id}/category|limit|status|profile`, `POST .../close` (body carries `version`).

## Secrets

The team sheet (system token, 12 users with password+token+IBAN, team IBANs) is in `secrets/team_sheet.json`, **git-ignored — never commit it, never paste it to a browser or the LLM, never put a token in a log.** Build the server to load it from there (or an env file), and reference users by their *username*, never by inlining a token. Portal: `https://bank.kyber.vc/portal`, login `team14`.

## Suggested stack & deployment

Pick what the team installs fastest. Constraints that decide it: `https` address reachable from outside, **redeploy in under 2 minutes**, server-side sessions, an LLM you pay for with a capped key for today. One small web app (server renders pages + a `/chat` endpoint) is enough; the chatbot proposes a tool call, the server authorizes and executes it. See `docs/defense.md` and `docs/attack.md`.

## Reuse from this repo (optional)

This repo already has a hardening toolkit (`guard/`), a tool-policy layer (`agent_kit/policy.py`, `agent_kit/progent.py`) and a rehearsal mock (`bank_mock/`). `agent_kit/progent.py` (argument-level allow/deny rules, deny-by-default after untrusted input) fits the chatbot's money tools. None of it is required to pass the spec — the spec is passed by the authorization rules above living in the bank's own code.
