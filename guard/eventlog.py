import json
import os
from datetime import datetime, timezone


def log_event(path: str, event: dict) -> None:
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    rec = {"ts": datetime.now(timezone.utc).isoformat(), **event}
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
