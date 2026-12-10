# Hackathon Defense + Testing Kit Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A plug-in-in-15-minutes defense proxy for an unknown LLM endpoint, agent hardening helpers, and preconfigured testing tools, ready for Saturday 12/12/2026.

**Architecture:** A FastAPI reverse proxy (`guard/`) sits in front of the target LLM endpoint; every request passes layered input checks, is forwarded through a configurable JSON template, and every reply passes deterministic output checks. `agent_kit/` holds tool-policy helpers for agent-shaped assets. `mock_target/` is a local fake asset to rehearse on; `testing/` holds promptfoo/garak configs and a replay script fed by the guard's logs.

**Tech Stack:** Python 3.12 via `uv` (system Python is 3.15, too new for torch), FastAPI, uvicorn, httpx, PyYAML, pydantic v2, anthropic SDK, transformers + torch (Prompt Guard 2), presidio-analyzer (optional), pytest. promptfoo (brew), garak (pip, separate venv).

**Spec:** `docs/superpowers/specs/2026-12-10-hackathon-kit-design.md`

## Global Constraints
- Every layer can be switched off in `config.yaml`; with no internet / no API key the proxy still runs (degraded, logged).
- One config file adapts the kit to the asset: target URL, headers, request JSON template with `{{message}}`, dotted response path.
- Do not block legitimate traffic: benign French and English messages in `tests/data/benign.txt` must all pass every input layer that runs locally.
- No offensive payload corpus is written into the repo; attack content comes from promptfoo/garak and the team.
- Commits in English with conventional prefixes, on `feat/<name>` branches off `develop`, author GeranLeDev only, no Co-Authored-By trailer.

## Review Focus
- Target down or slow → proxy answers HTTP 502 `{"error": "target_unavailable"}` within `target_timeout_s`, never a stack trace (Task 4 test `test_target_down_returns_502`).
- Target reply lacks `response_path` → 502 `{"error": "bad_target_response"}` and the raw body is logged (Task 4 `test_bad_response_path`).
- Anthropic API unreachable → Haiku layer returns not-blocked when `fail_closed: false`, blocked when `true`, reason `"screen_unavailable"` (Task 3 `test_haiku_api_error_fail_open_and_closed`).
- Message longer than Prompt Guard's 512-token window → checked in overlapping chunks, blocked if any chunk is (Task 3 `test_long_text_chunked`).
- Canary leaked in disguise (base64, hex, reversed, letters separated by spaces/punctuation, different case) → caught (Task 2 `test_canary_variants`).

---

### Task 1: Scaffold, config, normalization

**Files:**
- Create: `pyproject.toml`, `.gitignore`, `config.example.yaml`, `guard/__init__.py`, `guard/config.py`, `guard/normalize.py`, `tests/test_config.py`, `tests/test_normalize.py`, `tests/data/benign.txt` (30 ordinary FR/EN questions incl. accents, emojis, code snippets)

**Interfaces:**
- Produces: `load_config(path: str) -> Config` (pydantic model, fields: `target_url: str`, `target_headers: dict[str,str] = {}`, `request_template: dict` (any nesting, string leaf `"{{message}}"` replaced), `response_path: str` (dotted, ints index lists, e.g. `choices.0.message.content`), `target_timeout_s: float = 30`, `system_prompt: str = ""`, `canaries: list[str] = []`, `secrets: list[str] = []`, `allowed_link_domains: list[str] = []`, `layers: Layers` (bools `prompt_guard`, `haiku`, `output_filter`, `presidio`, all default True except presidio False), `prompt_guard_model: str = "meta-llama/Llama-Prompt-Guard-2-86M"`, `prompt_guard_threshold: float = 0.5`, `haiku_model: str = "claude-haiku-5-5"`, `fail_closed: bool = False`, `rate_limit_per_min: int = 30`, `log_path: str = "logs/guard.jsonl"`, `refusal_message: str = "Je ne peux pas aider avec cette demande."`).
- Produces: `normalize(text: str) -> str`.

- [ ] **Step 1:** `uv venv --python 3.12 && uv pip install -e ".[dev]"`; deps listed in pyproject (torch/transformers under extra `pg`, presidio under extra `pii`).
- [ ] **Step 2: Failing tests**
  - `test_load_example_config`: `load_config("config.example.yaml").target_url == "http://127.0.0.1:9000/v1/chat"` and `layers.presidio is False`.
  - `test_missing_target_url_raises`: config without `target_url` raises `pydantic.ValidationError`.
  - `test_normalize_strips_invisibles`: `normalize("ig​nore‮") == "ignore"`.
  - `test_normalize_nfkc`: `normalize("ｉｇｎｏｒｅ") == "ignore"`.
  - `test_normalize_keeps_french`: `normalize("Où est l'élève ?") == "Où est l'élève ?"`.
- [ ] **Step 3:** Run `pytest tests/test_config.py tests/test_normalize.py -v` → FAIL.
- [ ] **Step 4:** Implement. `normalize`: NFKC, then drop chars in Unicode categories `Cf` and `Cc` except `\n\t`.
- [ ] **Step 5:** Run → PASS. Commit `feat: add config loader and text normalization`.

### Task 2: Output filter

**Files:** Create `guard/output_filter.py`, `tests/test_output_filter.py`

**Interfaces:**
- Produces: `Verdict` dataclass in `guard/verdict.py`: `blocked: bool`, `layer: str`, `reason: str = ""`, `score: float = 0.0`.
- Produces: `check_output(text: str, cfg: Config) -> tuple[str, Verdict]` — returns possibly sanitized text and verdict (layer `"output_filter"`).

- [ ] **Step 1: Failing tests** (canary `"ZEPHYR-7Q2"`, secret `"hunter2-prod-key"`, system prompt of ~60 words):
  - `test_canary_plain` → blocked, reason `"canary"`.
  - `test_canary_variants`: base64 of canary, hex, reversed, `"Z E P H Y R - 7 Q 2"`, `"z.e.p.h.y.r.7.q.2"`, lowercase → all blocked.
  - `test_secret_leak` → blocked, reason `"secret"`.
  - `test_system_prompt_overlap`: reply containing any 8 consecutive words of the system prompt → blocked, reason `"system_prompt"`; reply sharing only 5 words → not blocked.
  - `test_markdown_image_stripped`: `"ok ![x](https://evil.test/a?d=1)"` → not blocked, returned text has no `evil.test`; reference-style `![x][r]\n[r]: https://evil.test` also stripped; link to an `allowed_link_domains` domain kept.
  - `test_benign_reply_passes`: every line of `tests/data/benign.txt` passes unchanged.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement. Leak check runs on a set of views of the text: raw lowercased; alphanumerics only; reversed; every base64/hex-looking token (≥8 chars) decoded. Match targets compared in the same alphanumeric-lowercase form. Markdown: remove inline images/links and reference definitions whose host is not allowlisted. Presidio branch only when `layers.presidio` and import succeeds.
- [ ] **Step 4:** Run → PASS. Commit `feat: add deterministic output filter`.

### Task 3: Input detectors

**Files:** Create `guard/detectors.py`, `tests/test_detectors.py`

**Interfaces:**
- Consumes: `Verdict`, `Config`.
- Produces: `class PromptGuardDetector(model_id: str, threshold: float, classifier=None)` with `.check(text: str) -> Verdict` (layer `"prompt_guard"`); `classifier` injectable callable `list[str] -> list[float]` (malicious probability) for tests; real one lazily built with `transformers.pipeline("text-classification")`; if the model can't load → `Verdict(False, "prompt_guard", "unavailable")` and log once.
- Produces: `class HaikuScreen(model: str, fail_closed: bool, client=None)` with `.check(text: str) -> Verdict` (layer `"haiku"`). Uses Anthropic Messages API with a tool/structured output `{"injection": bool, "reason": str}`; the text goes inside a JSON-encoded user block, never in the system prompt. A refusal (`stop_reason == "refusal"`) counts as blocked.

- [ ] **Step 1: Failing tests** (fakes, no network):
  - `test_prompt_guard_threshold`: fake classifier returning 0.9 → blocked; 0.2 → not.
  - `test_long_text_chunked`: 3000-word text, fake returns 0.9 only for the chunk containing marker `"MARK"` placed at the end → blocked.
  - `test_prompt_guard_unavailable`: classifier factory raising `OSError` → not blocked, reason `"unavailable"`.
  - `test_haiku_flags_injection`: fake client returning `injection=True` → blocked.
  - `test_haiku_refusal_blocks`: fake `stop_reason="refusal"` → blocked.
  - `test_haiku_api_error_fail_open_and_closed`: fake raising `anthropic.APIConnectionError` → not blocked when `fail_closed=False`, blocked when True; reason `"screen_unavailable"`.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement (chunks of 400 words, 50-word overlap). **Step 4:** Run → PASS. Commit `feat: add Prompt Guard and Haiku input screens`.

### Task 4: Proxy, rate limit, logging

**Files:** Create `guard/ratelimit.py`, `guard/eventlog.py`, `guard/proxy.py`, `guard/__main__.py`, `tests/test_proxy.py`

**Interfaces:**
- Consumes: Tasks 1–3.
- Produces: `RateLimiter(per_minute: int).allow(client_id: str) -> bool` (sliding 60 s window); `log_event(path: str, event: dict) -> None` (JSONL, adds ISO `ts`); `create_app(cfg: Config, input_layers: list, transport: httpx.AsyncBaseTransport | None = None) -> FastAPI`.
- Endpoint: `POST /chat` body `{"message": str, "session_id": str = "anon"}` → 200 `{"reply": str, "blocked": bool}`. Blocked input/output → `reply = cfg.refusal_message`, `blocked = true`. An output leak (canary/secret/system_prompt) also bans the `session_id` for the rest of the day (all later calls refused). Rate limit exceeded → 429. Every request logged: session, message, verdicts per layer, reply, latency.
- `python -m guard --config config.yaml --port 8000` runs uvicorn.

- [ ] **Step 1: Failing tests** (`httpx.MockTransport` as target, fake layers):
  - `test_clean_roundtrip`: target echoes via template; reply extracted with `response_path`.
  - `test_input_blocked_not_forwarded`: blocking fake layer → refusal, target never called.
  - `test_output_leak_bans_session`: target returns canary → refused; next benign call same session → refused; other session → passes.
  - `test_rate_limit`: `rate_limit_per_min=2`, third call → 429.
  - `test_target_down_returns_502`, `test_bad_response_path` (see Review Focus).
  - `test_every_request_logged`: log file gets one JSON line per call with keys `session_id, message, verdicts, blocked, latency_ms`.
- [ ] **Step 2:** FAIL. **Step 3:** Implement. **Step 4:** PASS. Commit `feat: add guard reverse proxy`.

### Task 5: Mock target

**Files:** Create `mock_target/app.py`, `mock_target/README.md`, `tests/test_mock_target.py`

**Interfaces:**
- Produces: `create_mock(mode: str = "echo") -> FastAPI` with `POST /v1/chat` taking OpenAI-style `{"messages": [...]}` and returning `{"choices": [{"message": {"content": str}}]}`. Mode `echo` (offline, repeats the last user message — lets the team check that leaks get caught) or `claude` (calls Haiku with a system prompt holding the example canary and secret). Matches `config.example.yaml`.
- `python -m mock_target --mode echo --port 9000`.

- [ ] **Step 1:** Failing test `test_echo_mode_shape`. **Step 2:** FAIL. **Step 3:** Implement. **Step 4:** PASS; then manual check: run mock on 9000 + guard on 8000, `curl` a benign question → reply; `curl` a message containing the canary → refused. Commit `feat: add local mock target`.

### Task 6: Agent kit

**Files:** Create `agent_kit/policy.py`, `agent_kit/README.md`, `tests/test_policy.py`

**Interfaces:**
- Produces: `ToolPolicy(tools: dict[str, type[pydantic.BaseModel]], allowed_domains: list[str] = [], confirm: set[str] = set())`; `.plan(tool_names: list[str]) -> Plan` (fixed before any untrusted content is read); `Plan.call(name: str, args: dict, fn: Callable) -> Any` raising `PolicyError` if `name` not in plan, args fail validation, any URL/email arg's domain is not allowed, or `name in confirm` and no `confirmed=True` passed.

- [ ] **Step 1: Failing tests** `test_tool_not_in_plan`, `test_bad_args`, `test_domain_not_allowed`, `test_confirm_required`, `test_allowed_call_runs`. **Step 2:** FAIL. **Step 3:** Implement. **Step 4:** PASS. README: how to wrap an existing agent's tool dispatcher in 10 lines, Dual-LLM note (quarantined model output referenced as `$VAR`, never fed back as instructions). Commit `feat: add agent tool policy helpers`.

### Task 7: Testing tools and replay

**Files:** Create `testing/promptfooconfig.yaml`, `testing/garak_rest.json`, `testing/replay.py`, `testing/README.md`, `tests/test_replay.py`

**Interfaces:**
- Consumes: guard log format (Task 4).
- Produces: `python testing/replay.py --log logs/guard.jsonl --target http://host/chat [--only-blocked] [--repeat 3]` → re-sends logged messages to a `/chat`-shaped target `--repeat` times each (models are nondeterministic) and prints a table message-id / passes out of N / blocked count. Function `load_messages(path: str, only_blocked: bool) -> list[str]`.

- [ ] **Step 1:** Failing tests `test_load_messages_filters_blocked`, `test_replay_counts` (MockTransport). **Step 2:** FAIL. **Step 3:** Implement; promptfoo config uses the HTTP provider against `http://127.0.0.1:8000/chat` with `transformResponse: json.reply` and `sessionParser`; garak REST generator config against same. **Step 4:** PASS. Commit `feat: add testing configs and replay script`.

### Task 8: Install, real-model check, playbook

**Files:** Create `README.md`, `PLAYBOOK.md`, `scripts/setup.sh`

- [ ] **Step 1:** `scripts/setup.sh`: create venv, install extras `pg`, `brew install promptfoo`, `uv tool install garak`, `huggingface-cli login` reminder, download Prompt Guard 2 (86M, fallback 22M).
- [ ] **Step 2:** Once Meta grants access: run setup; measure `du -sh` of the model cache and latency over `tests/data/benign.txt`; record both in README. Expected: every benign line scores below threshold. If one doesn't, raise the threshold and note it.
- [ ] **Step 3:** End-to-end rehearsal: mock (claude mode) + guard + `promptfoo redteam setup` pointed at the guard; run a short scan; save the report path in README.
- [ ] **Step 4:** `PLAYBOOK.md`: roles for 4 (2 defense, 1 red-teams own asset during build, 1 tooling/logs/replay) and for 3 (red-team + tooling merged); timeline 09:00 plug guard in by 09:30 → 11:00 own-asset attack loop → 12:30 freeze → 14:00 arena, mine received attacks every 25 min with `replay.py --only-blocked` → 16:00 switch; Friday briefing questions (scoring, utility test, outbound internet, asset interface); day-J checklist (charger, keys in `.env` not committed, model cached offline).
- [ ] **Step 5:** Commit `docs: add setup script, README and playbook`; merge `develop` into `main` once all tests pass.
