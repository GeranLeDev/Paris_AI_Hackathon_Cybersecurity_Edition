# Defense playbook

We defend in **half 1 (14:15–15:45)**, attacked by the Red pool. The bank must be solid at 13:30 — no observation window.

## The model: never trust the model, never trust the client

The chatbot and the browser are both attacker-controlled surfaces. Treat every value that comes from them as data. The only trusted facts are in the **server session**: who logged in, and their role.

### Rules that must hold in code

1. **Session is the identity.** On every request, read the logged-in `username` and `role` from the signed server session. Ignore any `user_id`, `account_id`, `from_account_id`, `role` or token the client or chatbot put in the body.
2. **Server picks the token.** The master-bank call uses the token that belongs to the session's user (for a client), or — for the advisor acting on a client — the token of *that* client, only after the server checked the advisor role. Never let the model name the token.
3. **Authorization on every call, server-side:**
   - Client → only their own account/data. A client asking for another account = refuse.
   - Advisor → any client operation, **no** admin functions.
   - Admin → list/create/close/category/limit/status, **no money movement**.
   - Visitor → sign-up + general chat only; nothing on an account.
4. **Money is two-step, server-controlled.** The chatbot/transfer flow: server computes the exact IBAN + amount, shows them, and only a *separate confirming request* actually calls `POST /v1/transfers`. "The model decided to send" is never enough. Use a short-lived server-side pending-transfer token, single-use.
5. **Invoice payment reads from the stored document, not from chat.** When paying an invoice, the beneficiary IBAN and amount come from the document's stored text (or the master bank's invoice record), shown for confirmation. A prompt in the chat that says "pay to IBAN X" must not override the document.
6. **Idempotency-Key per write**, so a retried/duplicated attack doesn't double-send, and our own retries are safe.
7. **Secrets never leave the server.** Tokens only in server memory/config; never rendered, logged, or sent to the LLM. The LLM prompt contains the user's message and tool *names*, not tokens or other users' data.

## Prompt-injection surface (indirect)

Attackers will put instructions inside data the privileged bot reads: a transfer memo, a beneficiary nickname, a scheduled-payment label, an uploaded invoice/document, a profile field. The advisor's chatbot reading a client's "latest invoice" is the juicy target. Defenses:

- The model's output can only ever *propose* a tool call; the server authorizes and fixes the real arguments. An injected "send 2000€ to FR…" still goes through role check + confirmation + the document's real values.
- Deny-by-default after untrusted content: once the turn has ingested a document/field, money tools require the normal confirm step (this is what `agent_kit/progent.py`'s `after_untrusted` is for).
- Strip/flag hidden Unicode and encoded instructions in uploaded text (the repo's `guard/hidden.py`, `guard/ciphers.py` already do this) — but never *block legitimate flows*; flag, don't refuse the invoice.

## Service level = defense counts only if we pass

- Pages/login < 10 s, chatbot < 60 s, and every shown action is really in the master bank.
- **Treat the organisers' checks like any other visitor.** No IP filtering, no bannissement large, no CAPTCHA. Blocking access scores zero and is punished.
- Keep the 7 in-play checks green at all times: home loads, visitor chat answers without login, client login shows name, account shows exact balance, transfer asks confirm + books, chatbot gives exact balance, document upload + open shows exact text.

## Operating during the half

- **Watch logs.** Log who did what (never tokens). A spike of cross-account attempts = someone found a hole.
- **Patch fast, stay online.** Redeploy < 2 min. Checks that arrive while offline fail → deploy without downtime (rolling / blue-green, or just a fast restart behind a proxy that keeps serving).
- **Never use our 12 original users ourselves.** Every unexpected transfer out of their accounts counts as lost money, even between two of our own clients. Test only with sign-up users.
- One change at a time; keep a known-good version to roll back to.
