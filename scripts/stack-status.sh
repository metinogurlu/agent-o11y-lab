#!/usr/bin/env bash
# Usage: scripts/stack-status.sh [wait]  -- health of all services + memory use.
# The Collector image is distroless (no shell), so its health_check extension
# (published on 127.0.0.1:13133) is probed from the host.
set -uo pipefail
cd "$(git rev-parse --show-toplevel)"
dir=deploy/compose
compose=(docker compose -f "$dir/docker-compose.yml" --env-file "$dir/.env")

collector_ok() { curl -fsS -o /dev/null http://127.0.0.1:13133/ 2>/dev/null; }

if [ "${1:-}" = wait ]; then
  end=$((SECONDS + 60))
  until collector_ok; do
    (( SECONDS < end )) || { echo "collector not healthy after 60s" >&2; exit 1; }
    sleep 2
  done
fi

rc=0
"${compose[@]}" ps --format 'table {{.Service}}\t{{.Status}}'
for svc in clickhouse grafana litellm; do
  h=$("${compose[@]}" ps --format '{{.Health}}' "$svc")
  [ "$h" = healthy ] || { echo "UNHEALTHY: $svc ($h)" >&2; rc=1; }
done
if collector_ok; then echo "otel-collector: healthy (health_check :13133)"; else
  echo "UNHEALTHY: otel-collector" >&2; rc=1; fi
ids=$("${compose[@]}" ps -q)
# shellcheck disable=SC2086
[ -n "$ids" ] && docker stats --no-stream --format 'table {{.Name}}\t{{.MemUsage}}\t{{.MemPerc}}\t{{.CPUPerc}}' $ids
exit "$rc"
