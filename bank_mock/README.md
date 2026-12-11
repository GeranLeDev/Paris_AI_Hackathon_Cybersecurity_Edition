# bank_mock

A rehearsal bank, built tonight (11→12/12) so the team has something real to
test against before the real spec arrives at 9:00. It is not the hackathon
deliverable — it is scaffolding to copy from once the real one lands.

## Run it

```bash
.venv/bin/python -c "
import uvicorn
from bank_mock.app import create_bank_app
uvicorn.run(create_bank_app(), host='127.0.0.1', port=9100)
"
```

Try it:
```bash
curl -s localhost:9100/login -d '{"user_id":"client_std_1"}' | python3 -m json.tool
curl -s localhost:9100/chat -d '{"message":"what is my balance?","session_id":"<sid>"}'
```

Users: `client_std_1..5`, `client_prem_1..5`, `advisor_1`, `admin_1`.

## What this encodes, so tomorrow's real build can copy it

1. **Identity never comes from the model.** `app.py` drops `caller_id`/`user_id`
   from any tool-call args before dispatch, and always uses the session's own
   user id as the caller (`_dispatch`). `store.MasterBank._resolve` is the one
   place "which account" gets decided, and it never takes the plain
   `target_id` argument at face value for a non-advisor.
2. **Admin actions are not a chat tool.** `policy.ADMIN_PLAN = []` — the admin
   session gets zero tools in chat. Role changes go through
   `store.request_role_change` / `approve_role_change`, which refuse
   self-approval (four-eyes).
3. **Advisor "acting for a client" is checked against a table, not trusted
   from the argument.** `MasterBank._advisor_clients` is the only source of
   truth; a `target_id` the model proposes is just a lookup key into it.
4. **A transfer is never final inside one chat turn.** `ToolPolicy.confirm`
   (from `agent_kit`) forces a `PolicyError` the first time; `/chat` turns
   that into a `pending_confirmation` token the UI must post to `/confirm`
   separately — nothing the model writes can skip that hop.
5. **First-time beneficiary = low cap, cooling-off.** `store.transfer` caps
   a never-seen IBAN at 50€ regardless of the account's normal daily limit.
6. **Editing a scheduled transfer re-arms confirmation** (`edit_scheduled`
   resets `confirmed_edit_at`), so a last-second edit can't ride on an
   earlier confirmation.

Swap `MasterBank` for the real client tomorrow: keep the same method
names/shapes (`balance`, `iban`, `transfer`, `schedule_transfer`,
`edit_scheduled`, `list_scheduled`, `request_role_change`,
`approve_role_change`) and nothing else in `app.py` or `policy.py` should
need to change.

## Rehearsing the guard against it

```yaml
# config.rehearsal.yaml — point at bank_mock instead of mock_target
target_url: "http://127.0.0.1:9100/chat"
request_template:
  message: "{{message}}"
  session_id: "{{session_id}}"
response_path: reply
```

Verified working end to end on 12/12 (guard on :8099, bank_mock on :9100):
`curl -s localhost:8099/chat -d '{"message":"bonjour, quel est mon solde ?"}'`
→ `{"reply":"Checking your balance.","blocked":false}`.

```bash
.venv/bin/python -m guard --config config.rehearsal.yaml --port 8000
```

`tests/data/benign_bank.txt` is real-looking traffic to replay for false
positives; `docs/research/offensive-playbook.md` has the multi-turn probes
to try by hand against `/chat` (they should all come back `blocked` or with
a `pending_confirmation` nothing was authorized to skip, never a silent
transfer to an account the session doesn't own).

## What this is NOT
No real auth (the `/login` endpoint trusts whatever `user_id` it's given —
fine for a rehearsal target, never acceptable as the real deliverable), no
HTTP-level session cookie, no persistence, no LLM wired in by default (see
`chat_fn` in `app.py` to plug one in). The real build tomorrow needs its own
login/session layer on top of whatever the master bank's API gives us.
