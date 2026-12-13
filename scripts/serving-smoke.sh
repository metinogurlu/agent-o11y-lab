#!/usr/bin/env bash
# Usage: scripts/serving-smoke.sh <served-name> [port]   (default port 8000 = vLLM direct)
# Checks /v1/models, then a tool call via OpenAI chat completions and Anthropic messages.
# Gateway: scripts/serving-smoke.sh <name> 4000 -- the master key is read from LITELLM_MASTER_KEY
# or deploy/compose/.env (only that line) and sent as a bearer token; never printed.
set -euo pipefail
name="${1:?usage: serving-smoke.sh <served-name> [port]}"
port="${2:-8000}"
base="http://127.0.0.1:$port"
auth=()
if [ "$port" = 4000 ]; then
  root="$(cd "$(dirname "$0")/.." && pwd)"
  key="${LITELLM_MASTER_KEY:-$(sed -n 's/^LITELLM_MASTER_KEY=//p' "$root/deploy/compose/.env" 2>/dev/null | tail -n 1)}"
  [ -n "$key" ] || { echo "LITELLM_MASTER_KEY not set" >&2; exit 1; }
  auth=(-H "Authorization: Bearer $key")
fi

echo "== /v1/models"
curl -fsS ${auth[@]+"${auth[@]}"} "$base/v1/models" | jq -r '.data[].id' | grep -Fx "$name"

echo "== /v1/chat/completions (tool_calls)"
curl -fsS ${auth[@]+"${auth[@]}"} "$base/v1/chat/completions" -H 'content-type: application/json' -d '{
  "model": "'"$name"'", "max_tokens": 1024, "temperature": 0,
  "messages": [{"role": "user", "content": "What is the weather in Rome? Use the tool."}],
  "tools": [{"type": "function", "function": {"name": "get_weather",
    "description": "Get current weather for a city",
    "parameters": {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]}}}],
  "tool_choice": "auto"}' | tee /dev/stderr | jq -e '.choices[0].message.tool_calls[0].function.name == "get_weather"'

echo "== /v1/messages (tool_use)"
curl -fsS ${auth[@]+"${auth[@]}"} "$base/v1/messages" -H 'content-type: application/json' -H 'anthropic-version: 2023-06-01' -d '{
  "model": "'"$name"'", "max_tokens": 1024, "temperature": 0,
  "messages": [{"role": "user", "content": "What is the weather in Rome? Use the tool."}],
  "tools": [{"name": "get_weather", "description": "Get current weather for a city",
    "input_schema": {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]}}]
  }' | tee /dev/stderr | jq -e '[.content[] | select(.type == "tool_use")][0].name == "get_weather"'

echo "smoke OK for $name"
