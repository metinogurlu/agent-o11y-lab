#!/usr/bin/env bash
# Usage: scripts/serving-smoke.sh <served-name> [port]
# Checks /v1/models, then a tool call via OpenAI chat completions and Anthropic messages.
set -euo pipefail
name="${1:?usage: serving-smoke.sh <served-name> [port]}"
base="http://127.0.0.1:${2:-8000}"

echo "== /v1/models"
curl -fsS "$base/v1/models" | jq -r '.data[].id' | grep -Fx "$name"

echo "== /v1/chat/completions (tool_calls)"
curl -fsS "$base/v1/chat/completions" -H 'content-type: application/json' -d '{
  "model": "'"$name"'", "max_tokens": 1024, "temperature": 0,
  "messages": [{"role": "user", "content": "What is the weather in Rome? Use the tool."}],
  "tools": [{"type": "function", "function": {"name": "get_weather",
    "description": "Get current weather for a city",
    "parameters": {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]}}}],
  "tool_choice": "auto"}' | tee /dev/stderr | jq -e '.choices[0].message.tool_calls[0].function.name == "get_weather"'

echo "== /v1/messages (tool_use)"
curl -fsS "$base/v1/messages" -H 'content-type: application/json' -H 'anthropic-version: 2023-06-01' -d '{
  "model": "'"$name"'", "max_tokens": 1024, "temperature": 0,
  "messages": [{"role": "user", "content": "What is the weather in Rome? Use the tool."}],
  "tools": [{"name": "get_weather", "description": "Get current weather for a city",
    "input_schema": {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]}}]
  }' | tee /dev/stderr | jq -e '[.content[] | select(.type == "tool_use")][0].name == "get_weather"'

echo "smoke OK for $name"
