"""Switchable LLM backends for structured classification (local Ollama or Anthropic)."""
import json
import logging
from typing import Protocol

import anthropic
import httpx

log = logging.getLogger(__name__)

_TOOL_NAME = "report"


class LLMBackend(Protocol):
    def classify(self, system: str, payload: dict, schema: dict) -> dict | None:
        """Return a dict matching `schema`, or None on error/refusal."""


class OllamaBackend:
    def __init__(self, model: str = "llama3.2:3b", base_url: str = "http://127.0.0.1:11434",
                 timeout_s: float = 30.0, client: httpx.Client | None = None):
        self.model = model
        self.base_url = base_url.rstrip("/")
        self._client = client or httpx.Client(timeout=timeout_s)

    def classify(self, system: str, payload: dict, schema: dict) -> dict | None:
        body = {
            "model": self.model,
            "stream": False,
            "format": schema,
            "options": {"temperature": 0},
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": json.dumps(payload)}],
        }
        try:
            r = self._client.post(f"{self.base_url}/api/chat", json=body)
            r.raise_for_status()
            out = json.loads(r.json()["message"]["content"])
        except Exception as e:
            log.warning("Ollama backend unavailable: %s", e)
            return None
        return out if isinstance(out, dict) else None


class AnthropicBackend:
    def __init__(self, model: str = "claude-haiku-5-5", timeout_s: float = 5.0,
                 max_retries: int = 1, client=None):
        self.model = model
        self.timeout_s = timeout_s
        self.max_retries = max_retries
        self._client = client

    def classify(self, system: str, payload: dict, schema: dict) -> dict | None:
        try:
            if self._client is None:
                self._client = anthropic.Anthropic(timeout=self.timeout_s, max_retries=self.max_retries)
            resp = self._client.messages.create(
                model=self.model,
                max_tokens=300,
                system=f"{system} You must answer by calling the `{_TOOL_NAME}` tool.",
                tools=[{"name": _TOOL_NAME, "description": "Report the classification.",
                        "strict": True, "input_schema": schema}],
                tool_choice={"type": "auto"},  # Haiku 5.5 rejects a forced tool_choice
                messages=[{"role": "user", "content": json.dumps(payload)}],
            )
        except Exception as e:
            log.warning("Anthropic backend unavailable: %s", e)
            return None
        if resp.stop_reason == "refusal":
            return None
        for b in resp.content:
            if getattr(b, "type", None) == "tool_use" and isinstance(b.input, dict):
                return dict(b.input)
        return None


def make_backend(kind: str, model: str | None = None, timeout_s: float | None = None, **kw) -> LLMBackend:
    if kind == "ollama":
        if model:
            kw["model"] = model
        if timeout_s is not None:
            kw["timeout_s"] = timeout_s
        return OllamaBackend(**kw)
    if kind == "anthropic":
        if model:
            kw["model"] = model
        if timeout_s is not None:
            kw["timeout_s"] = timeout_s
        return AnthropicBackend(**kw)
    raise ValueError(f"unknown backend: {kind}")
