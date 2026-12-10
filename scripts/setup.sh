#!/usr/bin/env bash
# One-shot setup: venv, deps, testing tools, Prompt Guard model download.
set -euo pipefail
cd "$(dirname "$0")/.."

command -v uv >/dev/null || { echo "uv missing: brew install uv"; exit 1; }
[ -d .venv ] || uv venv --python 3.12
uv pip install -e ".[dev,pg,pii]"

command -v promptfoo >/dev/null || brew install promptfoo
command -v garak >/dev/null || uv tool install garak

# Prompt Guard 2 is gated: needs `hf auth login` (or HF_TOKEN) AND Meta's access grant
# on https://huggingface.co/meta-llama/Llama-Prompt-Guard-2-86M
download() {
  .venv/bin/python - "$1" <<'PY'
import sys
from huggingface_hub import snapshot_download
snapshot_download(sys.argv[1])
print("downloaded", sys.argv[1])
PY
}
if [ -z "${HF_TOKEN:-}" ] && [ ! -f "$HOME/.cache/huggingface/token" ] && [ ! -f "$HOME/.huggingface/token" ]; then
  echo "WARNING: no Hugging Face token found. Run: .venv/bin/hf auth login   (or export HF_TOKEN=...)"
  echo "         Then request access to meta-llama/Llama-Prompt-Guard-2-86M and re-run this script."
  echo "         Until then set layers.prompt_guard: false in config.yaml."
  exit 0
fi
download meta-llama/Llama-Prompt-Guard-2-86M \
  || download meta-llama/Llama-Prompt-Guard-2-22M \
  || echo "WARNING: Prompt Guard download failed (access not granted yet?). Use layers.prompt_guard: false meanwhile. If you use 22M, set prompt_guard_model accordingly."
du -sh ~/.cache/huggingface 2>/dev/null || true
echo "Setup done. Next: cp config.example.yaml config.yaml, edit it, then: .venv/bin/python -m guard"
