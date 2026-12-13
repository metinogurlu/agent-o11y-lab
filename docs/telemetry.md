# Telemetry

## Stack

`make up` starts OpenTelemetry Collector, ClickHouse and Grafana with Docker Compose
(`deploy/compose/docker-compose.yml`). Copy `deploy/compose/.env.example` to
`deploy/compose/.env` and set the passwords first; compose refuses to start if a required variable is
missing. `make status` prints health and memory, `make logs` tails logs, `make down` stops the
stack, and `make selftest` runs an end-to-end check (see below).

| Service | Image (pinned by digest) | Ports (127.0.0.1 only) | `mem_limit` | Measured idle |
|---|---|---|---|---|
| `otel-collector` | `otel/opentelemetry-collector-contrib:0.167.0` | 4317 OTLP gRPC, 4318 OTLP HTTP, 13133 health | 512 MB | about 45 MiB |
| `clickhouse` | `clickhouse/clickhouse-server:26.11.19.9` | 8123 HTTP, 9000 native | 1.5 GB | 300-410 MiB |
| `grafana` | `grafana/grafana:13.4.0` | 3000 | 512 MB | 345-395 MiB |

Total idle is under 1 GB. Grafana downloads the `grafana-clickhouse-datasource` plugin (pinned to
4.25.0) on first start, so the first start needs network access.

### Configuration

| Variable (`deploy/compose/.env`) | Meaning |
|---|---|
| `CLICKHOUSE_USER`, `CLICKHOUSE_PASSWORD` | Non-default ClickHouse user, created on first start. Used by the Collector and Grafana. |
| `GRAFANA_ADMIN_USER`, `GRAFANA_ADMIN_PASSWORD` | Grafana admin. Anonymous access is off. |
| `TELEMETRY_TTL` | Retention for all telemetry tables, a Go duration. Default `720h` (30 days). |

Data lives in `data/clickhouse` and `data/grafana` under the repository root (git-ignored). It survives
`make down`. To wipe it, delete those directories.

### Pipelines

`deploy/compose/otel-collector/config.yaml`: traces, metrics and logs go from the `otlp` receiver
(gRPC and HTTP) through `memory_limiter` and `batch` into the `clickhouse` exporter. Metrics
additionally come from a `prometheus` receiver that scrapes the natively running vLLM server at
`host.docker.internal:8000/metrics` (job `vllm`, every 15 s). If vLLM is not running, the scrape
logs a warning and records `up = 0`; the Collector stays healthy.

The Collector image is distroless (no shell, no `wget`), so Compose has no in-container healthcheck
for it. The `health_check` extension is published on `127.0.0.1:13133` and `make status` probes it from
the host.

### Schema and TTL

The exporter creates the tables (`create_schema: true`) in database `otel`. This keeps the schema
matched to the pinned exporter version instead of drifting from a hand-written copy. The TTL
comes from `TELEMETRY_TTL`; verify with `SHOW CREATE TABLE otel.otel_traces` (`TTL
toDateTime(Timestamp) + toIntervalDay(30)`). The TTL is applied when a table is created. To change it on
an existing install, `ALTER TABLE ... MODIFY TTL` each table, or delete `data/clickhouse`.

Stability: the exporter's traces and logs support is beta, metrics support is **alpha**. That is why
the Collector image is pinned; upgrade deliberately and re-run `make selftest`.

Tables: `otel_traces`, `otel_logs`, `otel_metrics_gauge`, `otel_metrics_sum`, `otel_metrics_histogram`,
`otel_metrics_exponential_histogram`, `otel_metrics_summary` (plus `otel_traces_trace_id_ts` and its
materialized view).

- `otel_traces`: `Timestamp, TraceId, SpanId, ParentSpanId, TraceState, SpanName, SpanKind, ServiceName,
  ResourceAttributes, ScopeName, ScopeVersion, ScopeAttributes, SpanAttributes, Duration (ns),
  StatusCode, StatusMessage, Events.*, Links.*`
- `otel_logs`: `Timestamp, TraceId, SpanId, TraceFlags, SeverityText, SeverityNumber, ServiceName, Body,
  ResourceAttributes, ScopeName, ScopeVersion, ScopeAttributes, LogAttributes, EventName`
- `otel_metrics_gauge`: `ResourceAttributes, ScopeName, ScopeVersion, ScopeAttributes, ServiceName,
  MetricName, MetricDescription, MetricUnit, Attributes, StartTimeUnix, TimeUnix, Value, Flags,
  Exemplars.*`
- `otel_metrics_sum`: the gauge columns plus `AggregationTemporality, IsMonotonic`
- `otel_metrics_histogram`: gauge columns with `Count, Sum, BucketCounts, ExplicitBounds, Min, Max,
  AggregationTemporality` in place of `Value`

### vLLM metric mapping

Prometheus names are kept verbatim, colons included, in `MetricName`. The scrape job name becomes
`ServiceName` (`vllm`), and the Prometheus labels become `Attributes`
(`{'engine':'0','model_name':'...'}`).

| Prometheus type | Table | Example |
|---|---|---|
| gauge | `otel_metrics_gauge` | `vllm:num_requests_running`, `vllm:kv_cache_usage_perc`, `up` |
| counter | `otel_metrics_sum` | `vllm:prompt_tokens_total`, `vllm:generation_tokens_total` |
| histogram | `otel_metrics_histogram` | `vllm:time_to_first_token_seconds` (`Count`, `Sum`, buckets) |

The `*_created` series that the Prometheus client exposes also land in the gauge table; filter them out
with `MetricName NOT LIKE '%\_created'`.

### Self-test

`make selftest` (`scripts/telemetry-selftest.sh`) sends traces, logs and gauge, sum and histogram metrics
with a pinned `telemetrygen`, asserts the rows in ClickHouse and the TTL, restarts the stack to confirm
persistence, and checks the Grafana datasource health and plugin version.
