"""Progent-style privilege control for agent tool calls (Shi et al., "Progent: Programmable Privilege
Control for LLM Agents", 2025).

The idea: whatever the model was tricked into wanting, a tool call only runs if a deterministic policy,
written by the operator, allows that tool WITH those arguments. The model never sees or edits the policy.

- Rules: (tool, effect allow|deny, conditions on arguments, priority). Highest priority wins; among equal
  priorities a deny wins. No matching rule -> `default` (deny by default: least privilege).
- Conditions per argument: regex (full match), in / not_in, min / max, max_len, domain_in (URLs and e-mail
  addresses found in the value must belong to these domains), not_contains (substrings, case-insensitive).
- Dynamic update: `mark_untrusted()` after the agent reads untrusted content (web page, e-mail, document).
  From then on, tools listed in `side_effect_tools` are denied unless a rule explicitly allows them with
  `after_untrusted: true` (Progent's "restrict after reading untrusted data"; same spirit as CaMeL).
- Fallback: a denied call returns a Decision with a reason the agent loop can feed back to the model
  instead of executing (the agent can try another way; it cannot escalate).

This only matters when the asset is an AGENT with tools. A plain chat bot has no tool calls to control.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable
from urllib.parse import urlparse

_URL = re.compile(r"[a-z][a-z0-9+.-]*://[^\s\"'<>]+", re.I)
_EMAIL = re.compile(r"[\w.+-]+@([\w-]+(?:\.[\w-]+)+)")


class ProgentDenied(Exception):
    def __init__(self, decision: "Decision"):
        super().__init__(decision.reason)
        self.decision = decision


@dataclass
class Rule:
    tool: str                      # tool name, or "*" for every tool
    effect: str = "allow"          # allow | deny
    when: dict[str, dict] = field(default_factory=dict)  # argument -> condition
    priority: int = 0
    after_untrusted: bool = False  # an allow that still holds after mark_untrusted()
    reason: str = ""

    def __post_init__(self):
        if self.effect not in ("allow", "deny"):
            raise ValueError(f"rule effect must be allow or deny, not {self.effect!r}")
        for arg, cond in self.when.items():
            unknown = set(cond) - _CONDITIONS.keys()
            if unknown:
                raise ValueError(f"unknown condition(s) {sorted(unknown)} on {self.tool}.{arg}")
            if "regex" in cond:
                re.compile(cond["regex"])

    def matches(self, tool: str, args: dict[str, Any]) -> bool:
        if self.tool not in ("*", tool):
            return False
        for arg, cond in self.when.items():
            if arg not in args:
                return False  # a condition on a missing argument never matches
            if not all(_CONDITIONS[k](args[arg], v) for k, v in cond.items()):
                return False
        return True


def _strings(v: Any):
    if isinstance(v, str):
        yield v
    elif isinstance(v, dict):
        for x in v.values():
            yield from _strings(x)
    elif isinstance(v, (list, tuple, set)):
        for x in v:
            yield from _strings(x)


def _hosts(v: Any) -> list[str]:
    hosts = []
    for s in _strings(v):
        for u in _URL.findall(s):
            hosts.append((urlparse(u).hostname or "").lower())
        hosts += [m.group(1).lower() for m in _EMAIL.finditer(s)]
    return hosts


def _domain_ok(host: str, allowed: list[str]) -> bool:
    host = host.rstrip(".")
    return bool(host) and any(host == d.lower() or host.endswith("." + d.lower()) for d in allowed)


def _num(v: Any) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


_CONDITIONS: dict[str, Callable[[Any, Any], bool]] = {
    "regex": lambda v, p: isinstance(v, str) and re.fullmatch(p, v) is not None,
    "in": lambda v, opts: v in opts,
    "not_in": lambda v, opts: v not in opts,
    "min": lambda v, n: _num(v) is not None and _num(v) >= n,
    "max": lambda v, n: _num(v) is not None and _num(v) <= n,
    "max_len": lambda v, n: len(v) <= n if isinstance(v, (str, list, tuple, dict)) else False,
    "domain_in": lambda v, doms: all(_domain_ok(h, doms) for h in _hosts(v)),
    "not_contains": lambda v, subs: not any(s.lower() in x.lower() for x in _strings(v) for s in subs),
}


@dataclass
class Decision:
    allowed: bool
    tool: str
    reason: str
    rule: Rule | None = None


class ProgentPolicy:
    def __init__(self, rules: list[Rule], default: str = "deny", side_effect_tools: set[str] | None = None):
        if default not in ("allow", "deny"):
            raise ValueError("default must be allow or deny")
        self.rules = list(rules)
        self.default = default
        self.side_effect_tools = set(side_effect_tools or ())
        self.untrusted = False

    @classmethod
    def from_dict(cls, d: dict) -> "ProgentPolicy":
        """{"default": "deny", "side_effect_tools": [...], "rules": [{"tool": ..., "effect": ..., "when": {...}}]}"""
        return cls([Rule(**r) for r in d.get("rules", [])], d.get("default", "deny"),
                   set(d.get("side_effect_tools", [])))

    def mark_untrusted(self) -> None:
        """Call once the agent has read content it does not control (web, mail, files, tool output)."""
        self.untrusted = True

    def add_rules(self, rules: list[Rule]) -> None:
        """Tighten or extend the policy at runtime (the operator's code decides, never the model)."""
        self.rules.extend(rules)

    def check(self, tool: str, args: dict[str, Any]) -> Decision:
        hits = [r for r in self.rules if r.matches(tool, args)]
        if hits:
            top = max(r.priority for r in hits)
            best = [r for r in hits if r.priority == top]
            rule = next((r for r in best if r.effect == "deny"), best[0])
        else:
            rule = None
        allowed = (rule.effect == "allow") if rule else (self.default == "allow")
        reason = (rule.reason or f"{rule.effect} by rule on {rule.tool}") if rule else f"default {self.default}"
        if allowed and self.untrusted and tool in self.side_effect_tools and not (rule and rule.after_untrusted):
            return Decision(False, tool, "side-effect tool denied after reading untrusted content", rule)
        return Decision(allowed, tool, reason, rule)

    def call(self, tool: str, args: dict[str, Any], fn: Callable[..., Any]) -> Any:
        """Run fn(**args) only if allowed; raise ProgentDenied (with the reason) otherwise."""
        d = self.check(tool, args)
        if not d.allowed:
            raise ProgentDenied(d)
        return fn(**args)
