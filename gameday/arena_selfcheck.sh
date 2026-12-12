#!/usr/bin/env bash
# Pendant l'arene (14:00-16:00) : rejoue toutes les 25 min les attaques RECUES bloquees sur NOTRE guard,
# signale celles qui PASSENT maintenant (regression a corriger). Ctrl-C pour arreter.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; REPO="$(cd "$HERE/.." && pwd)"
cd "$REPO"; source .venv-light/bin/activate
GUARD="${GUARD:-http://127.0.0.1:8000/chat}"
while true; do
  echo "============================================================"
  echo "=== $(date +%H:%M) rejeu des attaques bloquees recues (NOTRE guard) ==="
  python testing/replay.py --log logs/guard.jsonl --target "$GUARD" \
    --only-blocked --repeat 3 --session-prefix selftest 2>&1 | tail -40
  echo "--- tout ce qui n'est plus 'blocked' = a corriger. Prochain rejeu dans 25 min ---"
  sleep 1500
done
