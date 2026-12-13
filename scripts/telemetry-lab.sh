#!/usr/bin/env bash
# Usage: scripts/telemetry-lab.sh [served-name]   (default qwen3.6-35b-a3b; server and stack running)
# One tiny headless Claude Code session on the LOCAL lab profile with telemetry on, tagged with the
# variant id from variants/local-35b-a3b.yaml. Prints the session id; verify with
# scripts/verify-session.sh <session-id>. Extra Claude Code env (e.g. trace spike vars) can be
# passed as TELEMETRY_EXTRA="NAME=value NAME2=value2". Never uses the subscription login.
set -euo pipefail

model="${1:-qwen3.6-35b-a3b}"
root="$(cd "$(dirname "$0")/.." && pwd)"
limit="${SMOKE_TIMEOUT:-300}"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

for var in $(compgen -e | grep -E '^(CLAUDE|ANTHROPIC|OTEL)' || true); do unset "$var"; done
cd "$root"
eval "$(uv run --locked aol variant env variants/local-35b-a3b.yaml | grep VARIANT_ID)"
set -a
LAB_MODEL="$model"
# shellcheck disable=SC1091
source "$root/profiles/lab.env"
for kv in ${TELEMETRY_EXTRA:-}; do export "$kv"; done
set +a

[[ "$ANTHROPIC_BASE_URL" =~ ^http://(localhost|127\.0\.0\.1)(:[0-9]+)?$ ]] ||
  { echo "refusing: $ANTHROPIC_BASE_URL is not local" >&2; exit 1; }
curl -fsS -H "Authorization: Bearer $ANTHROPIC_AUTH_TOKEN" "$ANTHROPIC_BASE_URL/v1/models" | jq -r '.data[].id' | grep -Fxq "$model" ||
  { echo "no $model at $ANTHROPIC_BASE_URL (gateway up? make up; server: serving/serve.sh $model)" >&2; exit 1; }

export CLAUDE_CONFIG_DIR="$tmp/claude-config" CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1
mkdir -p "$tmp/work" "$root/runs/telemetry-lab"
log="$root/runs/telemetry-lab/$(date +%Y%m%d-%H%M%S).jsonl"
cd "$tmp/work"
echo "== variant.id=$VARIANT_ID profile=lab model=$model"
status=0
perl -e 'alarm shift; exec @ARGV' "$limit" claude -p \
  "Run the shell command 'echo telemetry-ok' and then reply with the word done." \
  --output-format stream-json --verbose --max-turns 4 --strict-mcp-config \
  --tools "Bash" --allowedTools "Bash(echo:*)" \
  ${CLAUDE_EXTRA_ARGS:-} </dev/null >"$log" || status=$?
sid="$(jq -r 'select(.type=="system" and .subtype=="init") | .session_id' "$log" | head -1)"
echo "claude exit $status; session.id=$sid"
# Metrics flush every 10 s and logs every 5 s; the exit flush is best effort, so wait one interval.
sleep 12
echo "$sid" >"$root/runs/telemetry-lab/latest-session-id"
