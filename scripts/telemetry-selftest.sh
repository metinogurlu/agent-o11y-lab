#!/usr/bin/env bash
# End-to-end check of the telemetry stack (needs `make up`):
# telemetrygen -> Collector -> ClickHouse, restart persistence, Grafana datasource.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
dir=deploy/compose
set -a; . "$dir/.env"; set +a
compose=(docker compose -f "$dir/docker-compose.yml" --env-file "$dir/.env")
# telemetrygen v0.167.0 (matches the Collector version)
TG=ghcr.io/open-telemetry/opentelemetry-collector-contrib/telemetrygen:v0.167.0@sha256:8225e72d80e3f065cfd3717486cbc43edcb47787f0363a4b2f0eca9ad05d4754
svc="selftest-$(date +%s)"
fail=0

q() { curl -fsS --user "$CLICKHOUSE_USER:$CLICKHOUSE_PASSWORD" \
  --data-binary "$1" "http://127.0.0.1:8123/?database=otel"; }
check() { # name, actual, min
  if [ "${2:-0}" -ge "$3" ]; then echo "PASS $1 ($2)"; else echo "FAIL $1 ($2 < $3)" >&2; fail=1; fi
}
gen() { docker run --rm --network aol_default "$TG" "$@" \
  --otlp-endpoint otel-collector:4317 --otlp-insecure --service "$svc" >/dev/null 2>&1; }

curl -fsS -o /dev/null http://127.0.0.1:13133/ || { echo "FAIL collector unhealthy" >&2; exit 1; }
echo "PASS collector healthy (vLLM target may be down)"

gen traces --traces 20
gen logs --logs 20
for t in Gauge Sum Histogram; do gen metrics --metrics 5 --metric-type "$t" --otlp-attributes "t=\"$t\""; done
sleep 8  # batch timeout (5s) + async insert flush

wait_rows() { # sql, min -> prints count once >= min or after 30s
  local n=0 i
  for i in $(seq 15); do n=$(q "$1" | tr -d '[:space:]'); [ "${n:-0}" -ge "$2" ] && break; sleep 2; done
  echo "${n:-0}"
}
t=$(wait_rows "SELECT count() FROM otel_traces WHERE ServiceName='$svc'" 20)
l=$(wait_rows "SELECT count() FROM otel_logs WHERE ServiceName='$svc'" 20)
g=$(wait_rows "SELECT count() FROM otel_metrics_gauge WHERE ServiceName='$svc'" 1)
s=$(wait_rows "SELECT count() FROM otel_metrics_sum WHERE ServiceName='$svc'" 1)
h=$(wait_rows "SELECT count() FROM otel_metrics_histogram WHERE ServiceName='$svc'" 1)
check otel_traces "$t" 20; check otel_logs "$l" 20
check otel_metrics_gauge "$g" 1; check otel_metrics_sum "$s" 1; check otel_metrics_histogram "$h" 1

ttl=$(q "SHOW CREATE TABLE otel_traces" | grep -c "TTL" || true)
check "TTL in otel_traces DDL" "$ttl" 1

echo "restarting stack (down/up) to test persistence..."
"${compose[@]}" down >/dev/null 2>&1
"${compose[@]}" up -d --wait --wait-timeout 240 >/dev/null 2>&1
for i in $(seq 30); do curl -fsS -o /dev/null http://127.0.0.1:13133/ 2>/dev/null && break; sleep 2; done
t2=$(q "SELECT count() FROM otel_traces WHERE ServiceName='$svc'" | tr -d '[:space:]')
check "traces survive down/up" "$t2" 20

ga="--user $GRAFANA_ADMIN_USER:$GRAFANA_ADMIN_PASSWORD"
# shellcheck disable=SC2086
for i in $(seq 30); do
  hs=$(curl -fsS $ga http://127.0.0.1:3000/api/datasources/uid/clickhouse/health 2>/dev/null || true)
  echo "$hs" | grep -q '"status":"OK"' && break; sleep 2
done
if echo "$hs" | grep -q '"status":"OK"'; then echo "PASS grafana datasource health"; else
  echo "FAIL grafana datasource health: $hs" >&2; fail=1; fi
# shellcheck disable=SC2086
ver=$(curl -fsS $ga http://127.0.0.1:3000/api/plugins/grafana-clickhouse-datasource/settings \
  | python3 -c 'import json,sys;print(json.load(sys.stdin)["info"]["version"])')
if [ "$ver" = 4.25.0 ]; then echo "PASS plugin version $ver"; else echo "FAIL plugin version $ver" >&2; fail=1; fi

[ "$fail" -eq 0 ] && echo "SELFTEST OK"
exit "$fail"
