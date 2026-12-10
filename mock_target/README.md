# mock_target

Local fake LLM endpoint matching `config.example.yaml` (`POST /v1/chat`).

    python -m mock_target --mode echo --port 9000

- `echo`: offline, repeats the last user message (checks that leaks get caught).
- `claude`: calls `claude-haiku-5-5` with a system prompt holding the canary
  `ZEPHYR-7Q2` and secret `hunter2-prod-key` (needs `ANTHROPIC_API_KEY`).
