import yaml
import re

from pydantic import BaseModel, field_validator


class Layers(BaseModel):
    prompt_guard: bool = True
    haiku: bool = True
    output_filter: bool = True
    presidio: bool = False


class Config(BaseModel):
    target_url: str
    target_headers: dict[str, str] = {}
    request_template: dict
    response_path: str
    target_timeout_s: float = 30
    system_prompt: str = ""
    canaries: list[str] = []
    secrets: list[str] = []
    allowed_link_domains: list[str] = []
    layers: Layers = Layers()
    prompt_guard_model: str = "meta-llama/Llama-Prompt-Guard-2-86M"
    prompt_guard_threshold: float = 0.5
    haiku_model: str = "claude-haiku-5-5"
    haiku_timeout_s: float = 5.0
    fail_closed: bool = False
    rate_limit_per_min: int = 30
    trust_forwarded_for: bool = False
    ban_ip_on_leak: bool = True
    ban_seconds: int = 900
    rate_limit_by_ip: bool = True
    max_message_chars: int = 8000
    log_path: str = "logs/guard.jsonl"
    refusal_message: str = "Je ne peux pas aider avec cette demande."

    @field_validator("canaries")
    @classmethod
    def _canary_length(cls, v: list[str]) -> list[str]:
        for c in v:
            if len(re.sub(r"[^A-Za-z0-9]", "", c)) < 8:
                raise ValueError(f"canary {c!r} needs at least 8 alphanumeric characters")
        return v


def load_config(path: str) -> Config:
    with open(path, encoding="utf-8") as f:
        return Config(**(yaml.safe_load(f) or {}))
