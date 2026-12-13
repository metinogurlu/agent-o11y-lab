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

## Claude Code telemetry

Both profiles (`profiles/lab.env`, `profiles/direct.env`) turn Claude Code's OpenTelemetry export on
and send it to the Collector on `localhost:4317` (gRPC). The block is identical in both files except
for `profile=lab|direct`. Switching profiles in one shell is clean: `direct.env` unsets every
lab-only variable (`ANTHROPIC_*`, `CLAUDE_CODE_*` overrides) and keeps telemetry on
(`tests/test_profiles.py` checks both directions).

| Variable | Value | Why |
|---|---|---|
| `CLAUDE_CODE_ENABLE_TELEMETRY` | `1` | master switch |
| `OTEL_METRICS_EXPORTER`, `OTEL_LOGS_EXPORTER` | `otlp` | metrics and events |
| `OTEL_EXPORTER_OTLP_PROTOCOL`, `..._ENDPOINT` | `grpc`, `http://localhost:4317` | must be explicit: an `http://` endpoint otherwise defaults to http/protobuf |
| `OTEL_EXPORTER_OTLP_METRICS_TEMPORALITY_PREFERENCE` | `delta` | see below |
| `OTEL_METRIC_EXPORT_INTERVAL`, `OTEL_LOGS_EXPORT_INTERVAL`, `OTEL_TRACES_EXPORT_INTERVAL` | 10 s, 5 s, 5 s | lab-friendly; Claude Code defaults to 60 s for metrics |
| `CLAUDE_CODE_ENHANCED_TELEMETRY_BETA`, `OTEL_TRACES_EXPORTER` | `1`, `otlp` | traces (beta); both are needed |
| `OTEL_RESOURCE_ATTRIBUTES` | `variant.id=${VARIANT_ID:-unset},profile=<profile>` | join keys |

Tag a run with its variant: `eval "$(aol variant env variants/local-35b-a3b.yaml)"` before sourcing
the profile (or `VARIANT_ID=<id>` inline). The id is a hash of the variant spec; see
`variants/schema.md`. Without it the id is `unset`.

Project-level `.claude/settings.json` cannot set `OTEL_*`; the shell environment (the profiles) is
the only source. Claude Code does not pass `OTEL_*` to the processes it spawns.

### Temporality: delta

Claude Code defaults to delta. The ClickHouse exporter stores whatever arrives and records it in
`otel_metrics_sum.AggregationTemporality` (1 = delta, 2 = cumulative). Delta means each row is the
increment since the previous export, so a session total is `sum(Value)`; with cumulative it would be
`max(Value)` per session and counter resets would need handling. Delta keeps the SQL simple and is
robust to a process exiting mid-interval. Dashboards (M2-E3) must use `sum(Value)` for
`claude_code.*` counters. Verified: all `claude_code.*` rows have `AggregationTemporality = 1`.

### Privacy

Prompt, response and tool content are not exported. These flags are all off, and both profiles
`unset` them, so an inherited value cannot leak into a run:

`OTEL_LOG_USER_PROMPTS`, `OTEL_LOG_ASSISTANT_RESPONSES`, `OTEL_LOG_TOOL_DETAILS`,
`OTEL_LOG_TOOL_CONTENT`, `OTEL_LOG_RAW_API_BODIES`.

To opt in for a local debugging run, `export` them (commented-out example lines are in the profile)
after sourcing the profile. Do not commit them and do not enable them against a shared store.
Note: Claude Code also attaches `user.email`, `user.account_uuid` and `organization.id` to events when
logged in with an account (the `direct` profile). They stay in the local store; do not share ClickHouse
dumps or screenshots that show them.
Verified: with the defaults the `interaction` span attribute `user_prompt` is `<REDACTED>` and
`tool_result` events carry only sizes (`tool_input_size_bytes`, `tool_result_size_bytes`).

### Where the join keys land (real columns)

| Signal | Table | `session.id` | `variant.id`, `profile` |
|---|---|---|---|
| Metrics | `otel_metrics_sum` (counters), `ServiceName='claude-code'` | `Attributes['session.id']` | `ResourceAttributes[...]` and also `Attributes[...]` |
| Events | `otel_logs`, `ServiceName='claude-code'` | `LogAttributes['session.id']` | `ResourceAttributes[...]` and also `LogAttributes[...]` |
| Traces | `otel_traces`, `ServiceName='claude-code'` | `SpanAttributes['session.id']` | `ResourceAttributes[...]` and also `SpanAttributes[...]` |

Details:

- Event name is in `Body` (`claude_code.api_request`); the `EventName` column is empty and
  `LogAttributes['event.name']` holds the short form (`api_request`). Logs carry `TraceId`/`SpanId`
  when a span is active.
- Metrics seen: `claude_code.session.count`, `claude_code.token.usage` (`Attributes['type']` =
  `input|output|cacheRead|cacheCreation`, plus `model`), `claude_code.cost.usage`,
  `claude_code.active_time.total`. Events seen: `user_prompt`, `api_request` (tokens, `cost_usd`,
  `ttft_ms`, `duration_ms`), `tool_decision`, `tool_result`, `assistant_response`, `plugin_loaded`,
  `managed_settings_resolved`.
- `user.id` is a hash Claude Code generates; it is on every row.
- Cost for the local model is Claude Code's estimate by token counts, not a real price; treat
  `cost.usage` on the lab profile as a relative number.
- The client prints `unrecognized_model` for the local served name; it is harmless.

### Gateway signals (LiteLLM)

On the lab profile LiteLLM adds `ServiceName='litellm'` spans and metrics to the same tables, joined
to Claude Code by `TraceId` (traceparent) and `session.id`. Where each key lands, the privacy check
(no prompt text, no device/account ids), cost and the vLLM trace caveat are in
[gateway.md](gateway.md#telemetry).

### Q3: do beta traces work?

Yes, in headless `-p` mode, on this account, without any allowlisting.

| Env set in the `-p` session | Spans in `otel_traces` |
|---|---|
| `CLAUDE_CODE_ENHANCED_TELEMETRY_BETA=1` + `OTEL_TRACES_EXPORTER=otlp` | yes |
| `OTEL_TRACES_EXPORTER=otlp` only | none |
| `CLAUDE_CODE_ENHANCED_TELEMETRY_BETA=1` only | none |

One lab session (one prompt, one Bash call) produced 6 spans in one trace:
`claude_code.interaction` (root) with children `claude_code.llm_request` (x2) and
`claude_code.tool`; `claude_code.tool` has children `claude_code.tool.blocked_on_user` and
`claude_code.tool.execution`. Every span carries `session.id`, `variant.id`, `profile`;
`llm_request` also has `gen_ai.*` token and model attributes. The same session's events have the
trace id, so spans and events join on `TraceId` as well as `session.id`.

Not tested:

- Interactive mode: not testable from a non-interactive agent run. Same exporter code path is
  expected; confirm by launching `claude` interactively from a profile shell and running
  `scripts/verify-session.sh latest`.
- Detailed beta tracing (`ENABLE_BETA_TRACING_DETAILED`, `BETA_TRACING_ENDPOINT`): debug-only, ships
  content, may need org allowlisting; skipped on purpose.
- `direct` profile: verified on one session (`claude_code.interaction` and `llm_request` spans arrive with
  `profile=direct`); the env is identical to `lab`, only the model backend differs.

Fallback if traces ever stop arriving: events + metrics joined on `session.id` (all three signals
carry it), which already gives per-request tokens, cost, latency and tool results. Debug exporter
problems with `claude --debug-file <path>` (errors are prefixed `[3P telemetry]`).

### Verifying a session

```sh
scripts/telemetry-lab.sh            # one local lab session (needs serving/serve.sh + make up); prints session.id
scripts/verify-session.sh latest    # or a session id; runs deploy/compose/clickhouse/queries/*.sql
```

The queries (sessions by profile/variant, events per session, token/cost metrics, spans per
session) are saved next to the ClickHouse config. `telemetry-lab.sh` never uses the subscription
login: it refuses a non-local base URL and runs with a throwaway `CLAUDE_CONFIG_DIR`.

### Direct profile run (manual)

The `direct` profile uses the subscription login, so it is run by hand. `latest` resolves from the
metrics table, which exports later than logs: right after a run, pass the session id instead.
Verified once; the session carries `profile=direct`, metrics, events and spans.

```sh
set -a; source profiles/direct.env; set +a
claude -p "reply with ok" --max-turns 1
scripts/verify-session.sh latest
```

Expected: one row per query with `profile=direct`, `variant.id` (`unset`, or the id of
`variants/claude-direct.yaml` if you ran `eval "$(aol variant env variants/claude-direct.yaml)"`
first), and `claude_code.token.usage` with Anthropic model names.

## Dashboards

Two dashboards are provisioned into the Grafana folder "Agent O11y Lab" from
`deploy/compose/grafana/dashboards/`: **Sessions overview** (`aol-sessions-overview`) and **vLLM serving**
(`aol-vllm-serving`). Both use the `clickhouse` datasource, the Grafana time picker (`$__timeFilter`,
`$__fromTime`, `$__interval_s`) and are pure SQL: there is no Prometheus and no PromQL. The community
Claude Code dashboard 25255 is PromQL and was used as a reference for the panel list only.

| Dashboard | Variables | Panels |
|---|---|---|
| Sessions overview | `profile`, `variant`, `session` (All = no filter) | sessions (total and over time), tokens by type (`input`, `output`, `cacheRead`, `cacheCreation`), cost, active time, tool decisions, tool results (success rate, duration), API errors, request latency (TTFT, duration from `api_request` events), per-session table, spans-per-session table |
| vLLM serving | `model_name` | scrape `up`, TTFT p50/p95/p99, inter-token latency p50/p95/p99, end-to-end latency, queue time, running and waiting requests, KV cache usage, prefix-cache hit rate, prompt and generation tokens per second, preemptions, finished requests by reason |

Notes:

- The cost panel is titled "Claude Code estimate at Anthropic rates, not billing for non-Anthropic
  models". On the `lab` profile the number is a relative size of the work, not money. Real Anthropic
  spend only appears for the `direct` profile.
- The per-session table links each `session_id` to the same dashboard with `var-session` set, which
  filters every panel to that session.
- Source of each panel: metrics (`otel_metrics_sum`) for sessions, tokens, cost, active time; events
  (`otel_logs`, `Body = 'claude_code.<event>'`) for tool decisions and results, API errors and latency;
  traces (`otel_traces`) for spans per session; vLLM scrape (gauge, sum, histogram tables) for serving.
- The dashboard JSON is generated: edit `scripts/build-dashboards.py` (or a snippet), run
  `make dashboards`, commit the JSON. A test fails if the committed JSON is stale.
- `make check-dashboards` (`scripts/check-dashboards.py`) sends every panel and variable query through
  Grafana's `/api/ds/query`, asserts there is no error and prints row counts. Screenshots:
  [`docs/img/sessions-overview.png`](img/sessions-overview.png) and
  [`docs/img/vllm-serving.png`](img/vllm-serving.png) (lab profile, 35B model, one `aol bench serve`
  run and two `telemetry-lab.sh` sessions).
- If Grafana was started before `deploy/compose/grafana/dashboards/` had content, the bind mount can
  look empty inside the container (seen on Docker Desktop). Recreate it:
  `docker compose -f deploy/compose/docker-compose.yml --env-file deploy/compose/.env up -d --force-recreate grafana`.

### SQL snippets: PromQL math in ClickHouse

`deploy/compose/clickhouse/snippets/` holds parameterised queries (`{name:Type}` ClickHouse query
parameters; each file's header lists them). The dashboards embed these same files with the
parameters replaced by Grafana macros, and `tests/test_sql_snippets.py` runs them against fixture rows
in a throwaway ClickHouse container (the pinned compose image, no published port, always removed;
marked `docker`, skipped when Docker is unavailable).

| PromQL | Snippet | Notes |
|---|---|---|
| `increase()` / `rate()` of a counter | `rate_from_cumulative_sum.sql` | per-series delta with `lagInFrame`, reset-safe; also accepts delta rows |
| `histogram_quantile(q, increase(..._bucket[step]))` | `quantile_from_histogram.sql` | per-bucket array deltas, summed per time bucket and across series, linear interpolation like PromQL |
| Claude Code counters (delta) | `delta_sum_by_bucket.sql` | plain `sum(Value)` per bucket with profile/variant/session filters |

Run one by hand, for example the 95th percentile of TTFT over the last hour:

```sh
docker exec -i aol-clickhouse-1 clickhouse-client --user "$CLICKHOUSE_USER" --password "$CLICKHOUSE_PASSWORD" \
  --param_metric=vllm:time_to_first_token_seconds --param_model='' --param_q=0.95 \
  --param_from="$(date -u -v-1H '+%F %T')" --param_to="$(date -u '+%F %T')" --param_step=60 \
  < deploy/compose/clickhouse/snippets/quantile_from_histogram.sql
```

### PromQL to SQL notes

- **Series**: a Prometheus series is one distinct label set; here it is the `Attributes` map
  (`toString(Attributes)` as the window partition key).
- **rate / increase**: with cumulative counters, `increase` per time bucket is the sum of
  `Value - previous Value` per series. Bucket width is the Grafana interval, so `rate = increase / step`.
  No extrapolation at window edges (PromQL extrapolates); the first sample of a series counts 0, and one
  extra lookback of at least 60 s before the range supplies the baseline.
- **Counter reset**: a drop in `Value` (vLLM restart) means the counter restarted from 0, so the new
  value is taken as the increase. `StartTimeUnix` cannot be used: the Prometheus receiver leaves it at
  1970-01-01.
- **Quantile**: OTel `BucketCounts` are per-bucket counts (not cumulative like Prometheus `le`), one
  longer than `ExplicitBounds` (+Inf bucket). Reset detection uses `Count`. A rank that falls in the
  +Inf bucket returns the highest finite bound, as PromQL does. Buckets without observations give NaN
  (gap in the graph).
- **Delta vs cumulative**: Claude Code sends delta sums (`AggregationTemporality = 1`), use `sum(Value)`;
  the vLLM scrape is cumulative (`= 2`), use the snippets. The rate and quantile snippets branch on
  `AggregationTemporality`, so they also work if a source switches temporality.
- **`*_created` noise**: the Prometheus client exposes `<name>_created` series and they land in
  `otel_metrics_gauge`. Dashboards select by exact `MetricName`, so they never appear; ad hoc queries
  over the gauge table should add `MetricName NOT LIKE '%\_created'`.
- **Sparse data**: vLLM is scraped every 15 s, so short Grafana intervals leave empty buckets; panels
  connect points across gaps.

Q3 (beta traces) and Q4 (which vLLM metrics exist) are answered: see [Q3](#q3-do-beta-traces-work)
above and the vLLM metric list in [serving.md](serving.md#observability-findings).

### Known gaps

- The API errors panel is empty unless Claude Code emits `claude_code.api_error` events; none occurred
  in the lab sessions, so it has only been checked to execute, not against real error rows.
- Preemptions and queue length are zero in the lab sessions (single user); the panels execute but only
  show flat lines.
- The dashboards were checked mainly against `lab` data; one `direct` session exists, so Anthropic
  model names and cost panels have seen very little real data.
- The per-session table uses `claude_code.*` metrics only; sessions whose metrics were not exported
  (process killed before the first export) will not appear there.
- Quantiles merge all series of a metric with the same bounds; several engines (`engine` label) are
  merged, not shown separately.
