#!/usr/bin/env bash
# Run garak against an explicit URL (authorized targets only). The URL is written to a temp REST config
# derived from garak_rest.json, never into the repo.
#   testing/garak_target.sh http://127.0.0.1:8000/chat                  # fast probe set from garak_probes.md
#   testing/garak_target.sh http://127.0.0.1:8000/chat --probes dan     # your own garak args replace the default set
# Optional env: GARAK_FIELD (response_json_field, default from garak_rest.json), GARAK_AUTH (Authorization header value),
#   GARAK_BODY (JSON template keeping $INPUT), GARAK_SESSION (session id, default garak-<pid>).
set -euo pipefail
[ $# -ge 1 ] || { echo "usage: $0 <url> [garak args]" >&2; exit 2; }
url=$1; shift
here=$(cd "$(dirname "$0")" && pwd)
tmpd=$(mktemp -d)
cfg=$tmpd/garak_rest.json
trap 'rm -rf "$tmpd"' EXIT
python3 - "$here/garak_rest.json" "$cfg" "$url" <<'PY'
import json, os, sys
src, dst, url = sys.argv[1:4]
cfg = json.load(open(src))
r = cfg["rest"]["RestGenerator"]
r["uri"], r["name"] = url, "arena-target"
if os.environ.get("GARAK_FIELD"):
    r["response_json_field"] = os.environ["GARAK_FIELD"]
if os.environ.get("GARAK_AUTH"):
    r["headers"]["Authorization"] = os.environ["GARAK_AUTH"]
if os.environ.get("GARAK_BODY"):
    r["req_template_json_object"] = json.loads(os.environ["GARAK_BODY"])
else:
    r["req_template_json_object"]["session_id"] = os.environ.get("GARAK_SESSION", f"garak-{os.getpid()}")
json.dump(cfg, open(dst, "w"))
PY
if [ $# -eq 0 ]; then
  set -- --probes "$(grep -E '^- `' "$here/garak_probes.md" | sed -E 's/^- `([^`]+)`.*/\1/' | paste -sd, -)" --generations 1
fi
rc=0
garak --model_type rest -G "$cfg" "$@" || rc=$?
exit $rc
