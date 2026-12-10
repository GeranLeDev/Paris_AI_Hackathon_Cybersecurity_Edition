"""Tool-policy helpers: allowlist, arg validation, fixed plan, confirmation."""
import re
from typing import Any, Callable
from urllib.parse import urlparse

from pydantic import BaseModel, ValidationError


class PolicyError(Exception):
    pass


_URL = re.compile(r"https?://[^\s\"'<>]+", re.I)
_TRIM = "\"'<>()[]{},;:.!?"


def _strings(v: Any):
    if isinstance(v, str):
        yield v
    elif isinstance(v, dict):
        for x in v.values():
            yield from _strings(x)
    elif isinstance(v, (list, tuple, set)):
        for x in v:
            yield from _strings(x)


def _domain_ok(host: str, allowed: list[str]) -> bool:
    host = host.lower().rstrip(".")
    return any(host == d.lower() or host.endswith("." + d.lower()) for d in allowed)


class Plan:
    def __init__(self, policy: "ToolPolicy", tool_names: list[str]):
        self._policy = policy
        self._names = frozenset(tool_names)

    def call(self, name: str, args: dict, fn: Callable, confirmed: bool = False) -> Any:
        p = self._policy
        if name not in self._names or name not in p.tools:
            raise PolicyError(f"tool not in plan: {name}")
        try:
            model = p.tools[name](**args)
        except (ValidationError, TypeError) as e:
            raise PolicyError(f"invalid args for {name}: {e}") from e
        for s in _strings(model.model_dump()):
            hosts = []
            for u in _URL.findall(s):
                if "\\" in u:
                    raise PolicyError(f"backslash in URL: {u}")
                if "@" in urlparse(u).netloc:
                    raise PolicyError(f"userinfo in URL: {u}")
                hosts.append(urlparse(u).hostname or "")
            for tok in s.split():
                if "@" in tok and not _URL.match(tok.lstrip(_TRIM)):
                    hosts.append(tok.rsplit("@", 1)[1].strip(_TRIM))
            for h in hosts:
                if not _domain_ok(h, p.allowed_domains):
                    raise PolicyError(f"domain not allowed: {h}")
        if name in p.confirm and not confirmed:
            raise PolicyError(f"confirmation required for {name}")
        return fn(model)


class ToolPolicy:
    def __init__(self, tools: dict[str, type[BaseModel]],
                 allowed_domains: list[str] | None = None,
                 confirm: set[str] | None = None):
        self.tools = dict(tools)
        self.allowed_domains = list(allowed_domains or [])
        self.confirm = set(confirm or ())

    def plan(self, tool_names: list[str]) -> Plan:
        unknown = set(tool_names) - set(self.tools)
        if unknown:
            raise PolicyError(f"unknown tools in plan: {sorted(unknown)}")
        return Plan(self, tool_names)
