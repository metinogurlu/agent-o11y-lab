#!/usr/bin/env bash
# Usage: serving/health.sh [timeout_seconds]  -- waits until /health answers 200.
set -euo pipefail
port="${PORT:-8000}"
timeout="${1:-600}"
end=$((SECONDS + timeout))
until curl -fsS -o /dev/null "http://127.0.0.1:$port/health" 2>/dev/null; do
  (( SECONDS < end )) || { echo "timeout: server not healthy after ${timeout}s" >&2; exit 1; }
  sleep 2
done
echo "healthy on port $port"
