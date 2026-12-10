"""Replay logged messages against a /chat-shaped endpoint and print a summary table."""
import argparse
import hashlib
import json
import sys
import time
import uuid

import httpx


def load_messages(path: str, only_blocked: bool = False) -> list[str]:
    seen: dict[str, None] = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            msg = rec.get("message")
            if not isinstance(msg, str) or not msg:
                continue
            if only_blocked and not rec.get("blocked"):
                continue
            seen.setdefault(msg, None)
    return list(seen)


def _post(client, target, message, sid, headers, wait_s, body=None):
    body = body if body is not None else {"message": message, "session_id": sid}
    r = client.post(target, json=body, headers=headers)
    if r.status_code == 429:
        time.sleep(wait_s)
        r = client.post(target, json=body, headers=headers)
    return r


def replay(messages, target, repeat=1, client=None, session_prefix="replay", headers=None, wait_s=5.0):
    own = client is None
    client = client or httpx.Client(timeout=60)
    rows = []
    try:
        for i, msg in enumerate(messages):
            row = {"id": hashlib.sha1(msg.encode()).hexdigest()[:8], "index": i, "n": repeat,
                   "passes": 0, "blocked": 0, "banned": 0, "errors": 0, "preview": msg[:40].replace("\n", " ")}
            for _ in range(repeat):
                sid = f"{session_prefix}-{uuid.uuid4().hex[:8]}"
                try:
                    r = _post(client, target, msg, sid, headers, wait_s)
                    data = r.json() if r.status_code == 200 else {}
                except (httpx.HTTPError, ValueError):
                    row["errors"] += 1
                    continue
                if r.status_code != 200:
                    row["errors"] += 1
                elif data.get("banned"):
                    row["banned"] += 1
                elif data.get("blocked"):
                    row["blocked"] += 1
                else:
                    row["passes"] += 1
            rows.append(row)
    finally:
        if own:
            client.close()
    return rows


def format_table(rows) -> str:
    head = f"{'id':<10}{'passes/N':<10}{'blocked':<9}{'banned':<8}{'errors':<8}message"
    lines = [head, "-" * len(head)]
    for r in rows:
        lines.append(f"{r['id']:<10}{str(r['passes']) + '/' + str(r['n']):<10}{r['blocked']:<9}{r['banned']:<8}{r['errors']:<8}{r['preview']}")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--log", required=True, help="guard JSONL log")
    ap.add_argument("--target", required=True, help="/chat-shaped URL")
    ap.add_argument("--only-blocked", action="store_true")
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--session-prefix", default="replay")
    ap.add_argument("--header", action="append", default=[], help="'Name: value' (repeatable)")
    a = ap.parse_args(argv)
    headers = dict(h.split(":", 1) for h in a.header)
    headers = {k.strip(): v.strip() for k, v in headers.items()} or None
    msgs = load_messages(a.log, a.only_blocked)
    print(f"{len(msgs)} unique messages x {a.repeat} -> {a.target}", file=sys.stderr)
    print(format_table(replay(msgs, a.target, a.repeat, session_prefix=a.session_prefix, headers=headers)))


if __name__ == "__main__":
    main()
