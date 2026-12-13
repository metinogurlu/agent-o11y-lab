#!/usr/bin/env bash
# Usage: scripts/verify-session.sh <session-id|latest>
# Runs deploy/compose/clickhouse/queries/*.sql against the local ClickHouse (make up) for one
# Claude Code session. "latest" = the newest session.count row.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
dir=deploy/compose
set -a; . "$dir/.env"; set +a
ch() { docker compose -f "$dir/docker-compose.yml" --env-file "$dir/.env" exec -T clickhouse \
  clickhouse-client --user "$CLICKHOUSE_USER" --password "$CLICKHOUSE_PASSWORD" "$@"; }

sid="${1:-latest}"
if [ "$sid" = latest ]; then
  sid="$(ch --format TSVRaw -q "SELECT Attributes['session.id'] FROM otel.otel_metrics_sum \
WHERE MetricName='claude_code.session.count' ORDER BY TimeUnix DESC LIMIT 1")"
  [ -n "$sid" ] || { echo "no claude_code.session.count rows yet" >&2; exit 1; }
fi
echo "session.id=$sid"
for f in deploy/compose/clickhouse/queries/*.sql; do
  echo; echo "== $(basename "$f")"
  ch --format PrettyCompactMonoBlock --param_session_id="$sid" --multiquery <"$f"
done
