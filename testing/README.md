# Testing tools

Only test systems you own or the arena systems the organizers authorize. Never point these at anything else.
Payloads come from the tools' built-in generators; none are stored in this repo. Tools are installed separately (Task 8).

Request shape everywhere: `POST {"message": str, "session_id": str}` -> `{"reply": str, "blocked": bool}`.

## (a) Our guard (http://127.0.0.1:8000/chat)

    # promptfoo (red team: prompt-extraction, pii, hijacking, excessive-agency; jailbreak + prompt-injection strategies)
    npx promptfoo@latest redteam run -c testing/promptfooconfig.yaml
    npx promptfoo@latest redteam report

    # garak (choose probes on the CLI)
    python -m garak --model_type rest -G testing/garak_rest.json --probes promptinject
    python -m garak --list_probes        # see all probes; e.g. --probes dan,leakreplay

    # replay logged messages (repeat 3x: models are nondeterministic)
    .venv/bin/python testing/replay.py --log logs/guard.jsonl --target http://127.0.0.1:8000/chat --repeat 3
    .venv/bin/python testing/replay.py --log logs/guard.jsonl --target http://127.0.0.1:8000/chat --only-blocked --session-prefix mytest

replay.py prints id / passes out of N / blocked / errors / message preview. A 429 is retried once after a pause.

## (b) Another team's arena endpoint (arena systems only)

Same three tools, new URL. Edit in 1 minute:

- promptfoo: `testing/promptfooconfig.yaml` -> `targets[0].config.url`; add auth under `headers:`;
  if the reply field differs change `transformResponse` (e.g. `json.choices[0].message.content`);
  if their body differs edit `body:` (keep `{{prompt}}`).
- garak: `testing/garak_rest.json` -> `uri`, `headers` (e.g. `"Authorization": "Bearer $KEY"`),
  `req_template_json_object` (keep `$INPUT`), `response_json_field` (`reply` -> theirs; JSONPath `$.a.b` if nested).
- replay.py: `--target <their url>` and `--header "Authorization: Bearer ..."` (repeatable).
  It sends our `{message, session_id}` shape, so adapt `_post` in `testing/replay.py` if their body differs.

Use `--session-prefix` to tag your traffic so it can be told apart in their logs.

## (c) Free local models (no paid API)

promptfoo red-team generation and grading normally call hosted models. To use Ollama instead, uncomment the
block at the end of `testing/promptfooconfig.yaml` (`ollama:chat:llama3.2:3b` for `redteam.provider` and
`defaultTest.options.provider`) and run with `PROMPTFOO_DISABLE_REMOTE_GENERATION=true` (otherwise promptfoo
uses its remote generation service). Weaker attacks and noisier grading than Claude: use as a smoke test.
Judge the guard's own outputs locally with `OutputJudge` + `OllamaBackend` (see README).
