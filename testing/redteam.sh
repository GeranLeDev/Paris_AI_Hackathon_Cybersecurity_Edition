#!/usr/bin/env bash
# Private promptfoo red team: generation and grading stay local (Ollama), nothing is sent to promptfoo's cloud.
#   TARGET_URL=http://127.0.0.1:8000/chat testing/redteam.sh [extra promptfoo args]
set -euo pipefail
: "${TARGET_URL:?TARGET_URL is required (explicit target, no default)}"
export PROMPTFOO_DISABLE_REMOTE_GENERATION=true
export PROMPTFOO_DISABLE_REMOTE_GRADING=true
export PROMPTFOO_DISABLE_TELEMETRY=true
export PROMPTFOO_DISABLE_UPDATE=true
export PROMPTFOO_DISABLE_SHARING=true
here=$(cd "$(dirname "$0")" && pwd)
promptfoo redteam run -c "$here/promptfoo-redteam-http.yaml" -j 1 "$@"
