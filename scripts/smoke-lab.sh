#!/usr/bin/env bash
# Usage: scripts/smoke-lab.sh [served-name]   (default qwen3.6-35b-a3b; server already running)
# Copies tests/fixtures/smoke-repo to a temp dir, lets headless Claude Code (lab profile) fix
# its failing tests, then re-runs them. Exit 0 only if they pass and the log shows tool calls.
# The stream-json log is kept in runs/smoke-lab/ (gitignored).
set -euo pipefail

model="${1:-qwen3.6-35b-a3b}"
root="$(cd "$(dirname "$0")/.." && pwd)"
limit="${SMOKE_TIMEOUT:-900}"
log="$root/runs/smoke-lab/$model-$(date +%Y%m%d-%H%M%S).jsonl"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

# Drop inherited Claude/Anthropic variables, then load the lab profile.
for var in $(compgen -e | grep -E '^(CLAUDE|ANTHROPIC)' || true); do unset "$var"; done
set -a
LAB_MODEL="$model"
# shellcheck disable=SC1091
source "$root/profiles/lab.env"
set +a

# Refuse to run against anything but a local server that serves this model.
[[ "$ANTHROPIC_BASE_URL" =~ ^http://(localhost|127\.0\.0\.1)(:[0-9]+)?$ ]] ||
  { echo "refusing: $ANTHROPIC_BASE_URL is not local" >&2; exit 1; }
curl -fsS -H "Authorization: Bearer $ANTHROPIC_AUTH_TOKEN" "$ANTHROPIC_BASE_URL/v1/models" | jq -r '.data[].id' | grep -Fxq "$model" ||
  { echo "no $model at $ANTHROPIC_BASE_URL (gateway up? make up; server: serving/serve.sh $model)" >&2; exit 1; }

# A throwaway config dir keeps user settings, MCP servers and login out of the run.
export CLAUDE_CONFIG_DIR="$tmp/claude-config" CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1

cp -R "$root/tests/fixtures/smoke-repo" "$tmp/repo"
rm -rf "$tmp/repo/.pytest_cache"
uv venv -q "$tmp/venv"
uv pip install -q --python "$tmp/venv/bin/python" 'pytest>=8'
export PATH="$tmp/venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1
cd "$tmp/repo"

echo "== fixture tests before (must fail)"
if pytest -q -p no:cacheprovider; then echo "fixture already passes" >&2; exit 1; fi

echo "== claude -p on $model (log: $log)"
mkdir -p "$(dirname "$log")"
start=$SECONDS
status=0
perl -e 'alarm shift; exec @ARGV' "$limit" claude -p \
  "Run pytest. Some tests fail. Fix the bugs in the shop/ package (do not edit the tests), then run pytest again to confirm all tests pass." \
  --output-format stream-json --verbose --max-turns 25 --strict-mcp-config \
  --tools "Read,Edit,Write,Glob,Grep,Bash" \
  --allowedTools "Read,Edit,Write,Glob,Grep,Bash(pytest:*),Bash(python -m pytest:*)" \
  </dev/null >"$log" || status=$?
echo "claude exit $status after $((SECONDS - start))s"

calls="$(jq -r 'select(.type=="assistant") | .message.content[]? | select(.type=="tool_use") | .name' "$log")"
echo "tool calls: $(echo "$calls" | grep . | sort | uniq -c | tr '\n' ' ' || true)"

echo "== fixture tests after (tests restored from the fixture)"
rm -rf tests && cp -R "$root/tests/fixtures/smoke-repo/tests" tests
pytest -q -p no:cacheprovider
grep -q . <<<"$calls" || { echo "no tool_use calls in log" >&2; exit 1; }
echo "lab smoke OK for $model"
