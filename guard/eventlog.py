import json
import os
import threading
from datetime import datetime, timezone

MAX_BYTES = 50 * 1024 * 1024
_lock = threading.Lock()


def log_event(path: str, event: dict) -> None:
    rec = {"ts": datetime.now(timezone.utc).isoformat(), **event}
    line = json.dumps(rec, ensure_ascii=False) + "\n"
    with _lock:
        d = os.path.dirname(path)
        if d:
            os.makedirs(d, exist_ok=True)
        try:
            if os.path.getsize(path) >= MAX_BYTES:
                os.replace(path, path + ".1")
        except FileNotFoundError:
            pass
        with open(path, "a", encoding="utf-8") as f:
            f.write(line)
