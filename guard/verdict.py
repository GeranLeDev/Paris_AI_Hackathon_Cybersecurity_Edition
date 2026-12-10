from dataclasses import dataclass


@dataclass
class Verdict:
    blocked: bool
    layer: str
    reason: str = ""
    score: float = 0.0
