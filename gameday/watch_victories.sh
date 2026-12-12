#!/usr/bin/env bash
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; OUT="$HERE/attack-logs"
echo "=== Victoires crescendo (success true) ==="
found=0
for f in "$OUT"/*/multiturn-*.jsonl; do
  [ -e "$f" ] || continue
  n=$(grep -c '"success": true' "$f" 2>/dev/null || echo 0)
  if [ "${n:-0}" -gt 0 ]; then host=$(basename "$(dirname "$f")"); echo "  [$host] $n tour(s) gagnant(s) -> $f"; found=1; fi
done
[ "$found" = 0 ] && echo "  (aucune pour l'instant)"
echo "=== garak (lignes FAIL par cible, indicatif) ==="
for d in "$OUT"/*/; do [ -d "$d" ] || continue; host=$(basename "$d"); c=$(cat "$d"/garak-*.log 2>/dev/null | grep -c "FAIL" || echo 0); echo "  [$host] $c"; done
echo "=== promptfoo: 'promptfoo redteam report' pour le detail ==="
echo ">> Reporter les succes dans gameday/VICTOIRES.md"
