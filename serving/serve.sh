#!/usr/bin/env bash
# Usage: serving/serve.sh <model>   (e.g. qwen3.6-35b-a3b | qwen3.8-27b)
# Starts vllm-metal on 127.0.0.1:${PORT:-8000} using the manifest in serving/models/.
set -euo pipefail

model="${1:?usage: serve.sh <model> (see serving/models/*.yaml)}"
root="$(cd "$(dirname "$0")/.." && pwd)"
venv="${VLLM_METAL_VENV:-$HOME/.venv-vllm-metal}"
port="${PORT:-8000}"

[[ -x "$venv/bin/vllm" ]] || { echo "vllm not installed; run serving/install.sh" >&2; exit 1; }

# One server at a time (memory): refuse if the port is taken.
if lsof -nP -iTCP:"$port" -sTCP:LISTEN >/dev/null 2>&1; then
  echo "port $port already in use; stop the running server first" >&2
  exit 1
fi

aol() { (cd "$root" && uv run --locked aol "$@"); }
repo="$(aol serve-cmd "$model" --field hf_repo)"
rev="$(aol serve-cmd "$model" --field revision)"

# Resolve the pinned snapshot (downloads on first use, then served from the HF cache).
path="$("$venv/bin/python" -c 'import sys; from huggingface_hub import snapshot_download as s; print(s(sys.argv[1], revision=sys.argv[2]))' "$repo" "$rev" | tail -1)"

args=()
while IFS= read -r line; do args+=("$line"); done < <(aol serve-cmd "$model" --model-path "$path" --port "$port")
# Opt-in tracing: SERVE_OTLP=1 exports vLLM spans to the local Collector (HTTP, /v1/traces).
# vLLM needs the http/protobuf protocol explicitly; spans carry no prompt text by default.
if [[ "${SERVE_OTLP:-0}" == 1 ]]; then
  args+=(--otlp-traces-endpoint "${SERVE_OTLP_ENDPOINT:-http://127.0.0.1:4318/v1/traces}")
  export OTEL_EXPORTER_OTLP_TRACES_PROTOCOL=http/protobuf OTEL_SERVICE_NAME=vllm
fi
echo "starting: vllm ${args[*]}" >&2
exec "$venv/bin/vllm" "${args[@]}"
