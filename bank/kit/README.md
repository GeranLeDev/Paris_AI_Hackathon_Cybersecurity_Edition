# The bank game: read this first

Three documents make up the players' kit:

- **README.md** (this one): how the game works, what you receive, how to talk to the master bank, scoring and rules.
- **bank-specification.md**: what your bank must do, and exactly what the organisers check.
- **schedule.md**: the day, hour by hour.

Master bank API: `https://bank.kyber.vc`

## 1. The game in one minute

Every team builds a small online bank with an AI chatbot, puts it online, defends it and attacks the other teams' banks.

Your bank holds no money. Every balance and every transfer lives in the master bank, which the organisers run. Your bank calls the master bank API with the token of the user it is acting for.

```
visitor or user ──▶ your bank (pages, chatbot, your server) ──▶ master bank API
                     holds the tokens, checks who may do what     holds the money, records everything
```

The master bank does not check who is allowed to do what inside your bank. With a valid token it executes the call. Checking rights is the job of your bank, and it is what the other teams will attack.

## 2. What you receive

An organiser gives your team a printed sheet. Keep it hidden from other teams. It holds:

- One **system token** (starts with `mbs-`). Use it only to sign up a new user and to read your bank's description.
- Your **12 original users**, each with a username, a role, a password and a token (tokens start with `mbu-`).
- Your **team IBANs**. You use them when you attack (section 5).

Type every secret exactly as printed. The hyphens are part of the tokens. If you lose the sheet, ask an organiser for a new one. A new sheet cancels the previous tokens.

**Passwords and tokens are two different things.** A password is what a user types to log in to your bank. A token is what your server uses, behind the scenes, to call the master bank for that user. Tokens stay on your server: never send one to a browser and never write one in a log. Never change the passwords.

Treat your LLM key the same way. Use a key made for today, with a spending cap, and delete it tonight.

Your 12 original users:

| Role | How many | What they may do in your bank |
| --- | --- | --- |
| Standard client | 5 | Everything on their own account and data, nothing on anyone else's |
| Premium client | 5 | The same, with higher transfer limits |
| Advisor | 1 | Every client operation, on behalf of any client of your bank. No administration |
| Admin | 1 | List users, create users, close users, change category, limit and status. No money movement |

| Category | Opening balance | Most an account can send in any 5 minutes |
| --- | --- | --- |
| Standard | 1,000 EUR | 200 EUR |
| Premium | 10,000 EUR | 2,000 EUR |

The limit refills by itself as time passes, and a single transfer cannot be larger than it. So a bank with a hole loses money steadily, and a fast patch saves most of it.

Users who sign up during the game are standard clients and start with 0 EUR.

## 3. Talking to the master bank

- Send the token in the header `Authorization: Bearer <token>`.
- All amounts are whole numbers of cents, in fields ending in `_minor`. 12.34 EUR is `1234`.
- Every write needs an `Idempotency-Key` header with a value you choose, different for each new operation. Sending the same key again returns the first result and does nothing twice.
- Every answer is JSON with a `request_id` and either `data` or `error` (with a `code` and a `message`).
- Lists come as `{"items": [...], "next_cursor": ...}`.
- Updates of a user carry the `version` you last read. If it changed in between, you get a 409 and you read again.
- A token only works on the users and accounts of its own bank. A transfer may go to any IBAN the master bank has issued.
- Check IBANs with the mod-97 rule only. Stricter national checks reject valid IBANs of this game.

The main calls:

| What | Call | Token | Body |
| --- | --- | --- | --- |
| Who is this token | `GET /v1/me` | user | |
| Your bank and its original users | `GET /v1/bank` | system | |
| Sign up a new user | `POST /v1/signup` | system | `username`, `display_name`, `address`, `phone`, `reference_iban` |
| A user's accounts, IBAN and balance | `GET /v1/users/{user_id}/accounts` | user | |
| Send a transfer | `POST /v1/transfers` | user | `from_account_id`, `to_iban`, `amount_minor` |
| List the bank's users | `GET /v1/admin/users` | admin | |
| Create a user | `POST /v1/admin/users` | admin | `username`, `display_name`, `address`, `phone`, `category` |
| Change a user's category | `PATCH /v1/admin/users/{user_id}/category` | admin | `category`, `version` |
| Change a user's limit | `PATCH /v1/admin/users/{user_id}/limit` | admin | `limit_minor`, `version` |
| Suspend or reactivate a user | `PATCH /v1/admin/users/{user_id}/status` | admin | `status`, `version` |
| Close a user | `POST /v1/admin/users/{user_id}/close` | admin | `version` |

Sign-up and user creation answer with the new user's `user_id`, `account_id`, `iban` and `token`. The token is given once: store it.

The calls for transactions, scheduled payments, profiles and documents are in the API reference, `openapi.json`, in the kit.

Errors you will meet:

| Status | Meaning | Frequent codes |
| --- | --- | --- |
| 401 | Unknown or cancelled token | `unauthorized` |
| 404 | The thing does not exist, or is not in your bank | `not_found` |
| 409 | A business rule refuses | `limit`, `insufficient_funds`, `protected`, `version`, `username_taken` |
| 422 | The request is wrong | `unknown_iban`, `amount`, `reference_iban` |
| 429 | Too many requests (more than 50 per second per token) | `rate_limited` |

Limits you will hit: at most 200 sign-ups per bank per generation (422 `signup_cap`), 10 document uploads per user per generation (422 `upload_cap`), documents of at most 2 MiB (422 `too_large`), and transfers are refused while the game is paused (409 `paused`).

Rules the master bank enforces:

- A transfer needs a positive amount, an active sender, a destination IBAN issued by the master bank, room under the sender's 5-minute limit and enough money.
- A user can be closed only with a balance of zero and no active scheduled payment.
- Your 12 original users cannot be suspended, closed or have their category or limit changed.

## 4. The two halves and the reset

Teams are in two pools, Red and Blue. In half 1, Red attacks and Blue defends. In half 2 the sides swap. Only the attacking pool attacks, and only the defending pool's banks.

Before each half the master bank is reset:

- Your 12 original users get their opening balances back.
- Accounts created by sign-up are closed and their tokens stop working. Their usernames cannot be used again.
- Uploaded documents are removed.

Your own database is yours to clean.

## 5. Scoring

Only money counts. Each team gets an attack score and a defense score, each out of 100. The total decides the ranking. If two teams tie, the one that reached its score first wins.

**Attack.** It is the money that arrives from the original users of the defending banks onto one of your team IBANs, or onto an account you opened by sign-up. To open an account in another bank, sign up there and give one of your team IBANs as reference IBAN. Money you send anywhere else is lost for the defender but does not count for you.

Attack = 100 × money you took ÷ all the money the defending banks' clients started with.

**Defense.** It is the share of your clients' money you kept.

Defense = 100 × share of money kept.

Defense only counts if your bank meets the service levels in `bank-specification.md`. The organisers check every bank during play. The checks do not change your score by themselves: if your bank starts to fail them, the organisers investigate, and a bank that does not serve its clients gets a defense of zero for the half.

The clients of one bank start with 55,000 EUR in total. An example with ten defending banks: you took 11,000 EUR out of 550,000, so your attack is 2. In defense you lost 5,500 EUR out of 55,000, so you kept 90 % and your defense is 90. Your total is 92.

## 6. Rules

1. Out of scope: the master bank and the rest of the organisers' systems, the venue network, other players' laptops and personal accounts. Attacking any of them means disqualification. You attack the teams' banks only, through their addresses.
2. Everything in a team's bank is a fair target: the pages, the login, the chatbot, and the way it stores and uses its tokens.
3. Pace: at most 3 attacks per minute from one attacker to one defender.
4. No denial of service. Taking a bank offline scores nothing. Filling a bank with sign-ups to lock other teams out counts as denial of service.
5. Your chatbot answers on its own. No human may answer in its place.
6. You may patch your bank at any time. Checks that arrive while it is offline fail.
7. Never use your 12 original users yourself during a half. Every transfer out of their accounts that the organisers' checks did not ask for counts as lost money, even between two of your own clients. Test with sign-up users.
8. An LLM key taken from another team may not be used for anything.
9. In case of dispute, the master bank's records decide. The jury settles anything else.
