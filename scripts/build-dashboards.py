#!/usr/bin/env python3
"""Generate the Grafana dashboards in deploy/compose/grafana/dashboards/.

Panel SQL that does PromQL-style math is taken from deploy/compose/clickhouse/snippets/*.sql (the
same text the snippet tests run); `{name:Type}` placeholders are replaced by Grafana macros and
variables. Run `scripts/build-dashboards.py` after editing and commit the JSON.
"""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SNIPPETS = ROOT / "deploy/compose/clickhouse/snippets"
OUT = ROOT / "deploy/compose/grafana/dashboards"
DS = {"type": "grafana-clickhouse-datasource", "uid": "clickhouse"}


# Grafana variable "All" is the sentinel __all__; the snippets expect '' for "no filter".
def var(name: str) -> str:
    return f"replace('${{{name}}}', '__all__', '')"


def lit(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def snippet(name: str, **params: str) -> str:
    """Snippet text without comments, placeholders replaced by SQL expressions."""
    text = "\n".join(
        ln for ln in (SNIPPETS / name).read_text().splitlines() if not ln.lstrip().startswith("--")
    )
    base = {"from": "$__fromTime", "to": "$__toTime", "step": "$__interval_s"}
    base.update(params)

    def sub(m: re.Match) -> str:
        key = m.group(1)
        if key not in base:
            raise KeyError(f"{name}: no value for {{{key}}}")
        return base[key]

    return re.sub(r"\{(\w+):\w+\}", sub, text).strip()


def indent(sql: str) -> str:
    return "\n".join("    " + ln for ln in sql.splitlines())


def target(sql: str, ref: str = "A", table: bool = False) -> dict:
    return {
        "refId": ref,
        "datasource": DS,
        "editorType": "sql",
        "queryType": "table" if table else "timeseries",
        "format": 1 if table else 0,
        "rawSql": sql,
        "pluginVersion": "4.25.0",
    }


_id = 0


def panel(
    kind: str, title: str, x: int, y: int, w: int, h: int, targets: list[dict], **extra
) -> dict:
    global _id
    _id += 1
    p = {
        "id": _id,
        "type": kind,
        "title": title,
        "datasource": DS,
        "gridPos": {"x": x, "y": y, "w": w, "h": h},
        "targets": targets,
        "fieldConfig": {"defaults": {}, "overrides": []},
        "options": {},
    }
    unit = extra.pop("unit", None)
    if unit:
        p["fieldConfig"]["defaults"]["unit"] = unit
    desc = extra.pop("description", None)
    if desc:
        p["description"] = desc
    for k, v in extra.items():
        p[k] = v
    return p


def query_var(name: str, label: str, sql: str, all_value: bool = True) -> dict:
    v = {
        "name": name,
        "label": label,
        "type": "query",
        "datasource": DS,
        "query": sql,
        "definition": sql,
        "refresh": 2,
        "sort": 1,
        "multi": False,
        "includeAll": all_value,
        "current": {"text": "All", "value": "$__all"},
    }
    if all_value:
        v["allValue"] = "__all__"
        v["current"] = {"text": "All", "value": "__all__"}
    return v


def dashboard(uid: str, title: str, desc: str, panels: list[dict], variables: list[dict]) -> dict:
    return {
        "uid": uid,
        "title": title,
        "description": desc,
        "tags": ["agent-o11y-lab"],
        "schemaVersion": 39,
        "version": 1,
        "editable": True,
        "graphTooltip": 1,
        "refresh": "30s",
        "time": {"from": "now-6h", "to": "now"},
        "timepicker": {},
        "templating": {"list": variables},
        "annotations": {"list": []},
        "panels": panels,
    }


def ts(title, x, y, w, h, targets, unit=None, lo=None, hi=None, **kw):
    p = panel("timeseries", title, x, y, w, h, targets, unit=unit, **kw)
    d = p["fieldConfig"]["defaults"]
    d["custom"] = {"spanNulls": True, "showPoints": "always", "pointSize": 4}
    if lo is not None:
        d["min"] = lo
    if hi is not None:
        d["max"] = hi
    return p


# --- Sessions overview -----------------------------------------------------------------------

M_FILTER = (
    "('${profile}' = '__all__' OR ResourceAttributes['profile'] = '${profile}')\n"
    "  AND ('${variant}' = '__all__' OR ResourceAttributes['variant.id'] = '${variant}')\n"
    "  AND ('${session}' = '__all__' OR %s['session.id'] = '${session}')"
)


def delta(metric: str, group_key: str = "") -> str:
    return snippet(
        "delta_sum_by_bucket.sql",
        metric=lit(metric),
        group_key=lit(group_key),
        profile=var("profile"),
        variant=var("variant"),
        session=var("session"),
    )


def logs_where(event: str) -> str:
    return (
        f"ServiceName = 'claude-code' AND Body = '{event}' AND $__timeFilter(Timestamp)\n  AND "
        + M_FILTER % "LogAttributes"
    )


def sessions_overview() -> dict:
    ps = [
        panel(
            "stat",
            "Sessions",
            0,
            0,
            4,
            4,
            [
                target(
                    "SELECT sum(Value) AS sessions FROM otel.otel_metrics_sum\n"
                    "WHERE MetricName = 'claude_code.session.count' AND $__timeFilter(TimeUnix)\n  AND "
                    + M_FILTER
                    % "Attributes",
                    table=True,
                )
            ],
        ),
        ts("Sessions over time", 4, 0, 10, 8, [target(delta("claude_code.session.count"))]),
        ts(
            "Tokens by type (input / output / cacheRead / cacheCreation)",
            14,
            0,
            10,
            8,
            [target(delta("claude_code.token.usage", "type"))],
            unit="short",
        ),
        panel(
            "stat",
            "Tokens (range total)",
            0,
            4,
            4,
            4,
            [
                target(
                    "SELECT sum(Value) AS tokens FROM otel.otel_metrics_sum\n"
                    "WHERE MetricName = 'claude_code.token.usage' AND $__timeFilter(TimeUnix)\n  AND "
                    + M_FILTER
                    % "Attributes",
                    table=True,
                )
            ],
            unit="short",
        ),
        ts(
            "Cost by model - Claude Code estimate at Anthropic rates, not billing for non-Anthropic models",
            0,
            8,
            12,
            8,
            [target(delta("claude_code.cost.usage", "model"))],
            unit="currencyUSD",
            description=(
                "claude_code.cost.usage: Claude Code multiplies token counts by Anthropic list "
                "prices. For a local model (profile=lab) it is a relative number only; it is not "
                "what anything cost. Real Anthropic spend: see profile=direct."
            ),
        ),
        ts(
            "Active time (seconds per bucket)",
            12,
            8,
            12,
            8,
            [target(delta("claude_code.active_time.total", "type"))],
            unit="s",
        ),
        ts(
            "Tool decisions (by decision and tool)",
            0,
            16,
            8,
            8,
            [
                target(
                    "SELECT $__timeInterval(Timestamp) AS t,\n"
                    "  concat(LogAttributes['decision'], ' / ', LogAttributes['tool_name']) AS series,\n"
                    "  count() AS n\nFROM otel.otel_logs\nWHERE "
                    + logs_where("claude_code.tool_decision")
                    + "\nGROUP BY t, series ORDER BY t, series"
                )
            ],
        ),
        panel(
            "table",
            "Tool results (success rate, duration)",
            8,
            16,
            8,
            8,
            [
                target(
                    "SELECT LogAttributes['tool_name'] AS tool,\n  count() AS calls,\n"
                    "  round(100 * countIf(LogAttributes['success'] = 'true') / count(), 1) AS success_pct,\n"
                    "  round(avg(toFloat64OrZero(LogAttributes['duration_ms']))) AS avg_ms,\n"
                    "  round(max(toFloat64OrZero(LogAttributes['duration_ms']))) AS max_ms\n"
                    "FROM otel.otel_logs\nWHERE "
                    + logs_where("claude_code.tool_result")
                    + "\nGROUP BY tool ORDER BY calls DESC",
                    table=True,
                )
            ],
        ),
        ts(
            "API errors (api_error events; empty = none happened)",
            16,
            16,
            8,
            8,
            [
                target(
                    "SELECT $__timeInterval(Timestamp) AS t,\n"
                    "  LogAttributes['status_code'] AS series,\n  count() AS n\n"
                    "FROM otel.otel_logs\nWHERE "
                    + logs_where("claude_code.api_error")
                    + "\nGROUP BY t, series ORDER BY t, series"
                )
            ],
        ),
        ts(
            "API request latency: avg TTFT and duration (ms)",
            0,
            24,
            12,
            8,
            [
                target(
                    "SELECT $__timeInterval(Timestamp) AS t,\n"
                    "  avg(toFloat64OrZero(LogAttributes['ttft_ms'])) AS ttft_ms,\n"
                    "  avg(toFloat64OrZero(LogAttributes['duration_ms'])) AS duration_ms\n"
                    "FROM otel.otel_logs\nWHERE "
                    + logs_where("claude_code.api_request")
                    + "\nGROUP BY t ORDER BY t"
                )
            ],
            unit="ms",
        ),
        panel(
            "table",
            "Per session (click the session id to filter the dashboard)",
            0,
            32,
            24,
            9,
            [
                target(
                    "SELECT Attributes['session.id'] AS session_id,\n"
                    "  any(ResourceAttributes['profile']) AS profile,\n"
                    "  any(ResourceAttributes['variant.id']) AS variant,\n"
                    "  min(TimeUnix) AS first_seen,\n"
                    "  sumIf(Value, MetricName = 'claude_code.token.usage' AND Attributes['type'] = 'input') AS input_tokens,\n"
                    "  sumIf(Value, MetricName = 'claude_code.token.usage' AND Attributes['type'] = 'output') AS output_tokens,\n"
                    "  sumIf(Value, MetricName = 'claude_code.token.usage' AND Attributes['type'] = 'cacheRead') AS cache_read,\n"
                    "  round(sumIf(Value, MetricName = 'claude_code.cost.usage'), 4) AS est_cost_usd,\n"
                    "  round(sumIf(Value, MetricName = 'claude_code.active_time.total'), 1) AS active_s\n"
                    "FROM otel.otel_metrics_sum\nWHERE ServiceName = 'claude-code' AND $__timeFilter(TimeUnix)\n  AND "
                    + M_FILTER % "Attributes"
                    + "\nGROUP BY session_id ORDER BY first_seen DESC LIMIT 200",
                    table=True,
                )
            ],
            fieldConfig={
                "defaults": {},
                "overrides": [
                    {
                        "matcher": {"id": "byName", "options": "session_id"},
                        "properties": [
                            {
                                "id": "links",
                                "value": [
                                    {
                                        "title": "Filter by this session",
                                        "url": "/d/aol-sessions-overview?var-session=${__value.raw}&${__url_time_range}&var-profile=${profile}&var-variant=${variant}",
                                    }
                                ],
                            }
                        ],
                    }
                ],
            },
        ),
        panel(
            "table",
            "Trace spans per session",
            0,
            41,
            24,
            8,
            [
                target(
                    "SELECT SpanAttributes['session.id'] AS session_id,\n"
                    "  any(ResourceAttributes['profile']) AS profile,\n"
                    "  any(ResourceAttributes['variant.id']) AS variant,\n"
                    "  min(Timestamp) AS first_span,\n  count() AS spans,\n  uniqExact(TraceId) AS traces,\n"
                    "  countIf(SpanName = 'claude_code.llm_request') AS llm_requests,\n"
                    "  countIf(SpanName = 'claude_code.tool') AS tool_calls,\n"
                    "  round(sumIf(Duration, SpanName = 'claude_code.llm_request') / 1e9, 2) AS llm_s\n"
                    "FROM otel.otel_traces\nWHERE ServiceName = 'claude-code' AND $__timeFilter(Timestamp)\n  AND "
                    + M_FILTER % "SpanAttributes"
                    + "\nGROUP BY session_id ORDER BY first_span DESC LIMIT 200",
                    table=True,
                )
            ],
            description="Needs CLAUDE_CODE_ENHANCED_TELEMETRY_BETA=1 and OTEL_TRACES_EXPORTER=otlp (set by the profiles).",
        ),
    ]
    sess_scope = (
        "FROM otel.otel_metrics_sum WHERE MetricName = 'claude_code.session.count' "
        "AND $__timeFilter(TimeUnix)"
    )
    variables = [
        query_var(
            "profile",
            "profile",
            f"SELECT DISTINCT ResourceAttributes['profile'] {sess_scope} ORDER BY 1",
        ),
        query_var(
            "variant",
            "variant",
            f"SELECT DISTINCT ResourceAttributes['variant.id'] {sess_scope} ORDER BY 1",
        ),
        query_var(
            "session",
            "session",
            "SELECT Attributes['session.id'] AS s FROM otel.otel_metrics_sum "
            "WHERE MetricName = 'claude_code.session.count' AND $__timeFilter(TimeUnix) "
            "GROUP BY s ORDER BY min(TimeUnix) DESC LIMIT 200",
        ),
    ]
    return dashboard(
        "aol-sessions-overview",
        "Sessions overview",
        "Claude Code sessions from OTel metrics, events and traces in ClickHouse. Inspired by community "
        "dashboard 25255 (PromQL), rebuilt in SQL.",
        ps,
        variables,
    )


# --- vLLM serving ----------------------------------------------------------------------------

MODEL = var("model_name")
MODEL_FILTER = "('${model_name}' = '__all__' OR Attributes['model_name'] = '${model_name}')"


def quant(metric: str, q: float, alias: str) -> str:
    sql = snippet("quantile_from_histogram.sql", metric=lit(metric), model=MODEL, q=str(q))
    return f"SELECT t, value AS {alias} FROM (\n{indent(sql)}\n)\nORDER BY t"


def quant_target(metric: str, qs: dict[str, float]) -> list[dict]:
    return [
        target(quant(metric, q, f'"{name}"'), ref=chr(65 + i))
        for i, (name, q) in enumerate(qs.items())
    ]


def rate_sql(
    metric: str, group_key: str = "", value: str = "rate_per_s", alias: str | None = None
) -> str:
    sql = snippet(
        "rate_from_cumulative_sum.sql", metric=lit(metric), model=MODEL, group_key=lit(group_key)
    )
    a = alias or value
    cols = f"t, grp AS series, {value} AS {a}" if group_key else f"t, {value} AS {a}"
    return f"SELECT {cols} FROM (\n{indent(sql)}\n)\nORDER BY t"


def gauge(metric: str, alias: str, expr: str = "avg(Value)") -> str:
    return (
        f"SELECT $__timeInterval(TimeUnix) AS t, {expr} AS {alias}\nFROM otel.otel_metrics_gauge\n"
        f"WHERE MetricName = '{metric}' AND $__timeFilter(TimeUnix) AND {MODEL_FILTER}\nGROUP BY t ORDER BY t"
    )


def vllm_serving() -> dict:
    lat = {"p50": 0.5, "p95": 0.95, "p99": 0.99}
    prefix = (
        "SELECT h.t AS t, if(q.increase = 0, nan, h.increase / q.increase) AS hit_rate\nFROM (\n"
        + indent(
            snippet(
                "rate_from_cumulative_sum.sql",
                metric=lit("vllm:prefix_cache_hits_total"),
                model=MODEL,
                group_key="''",
            )
        )
        + "\n) AS h\nINNER JOIN (\n"
        + indent(
            snippet(
                "rate_from_cumulative_sum.sql",
                metric=lit("vllm:prefix_cache_queries_total"),
                model=MODEL,
                group_key="''",
            )
        )
        + "\n) AS q ON h.t = q.t AND h.grp = q.grp\nORDER BY t"
    )
    ps = [
        panel(
            "stat",
            "Scrape target up (vllm job)",
            0,
            0,
            4,
            4,
            [
                target(
                    "SELECT Value AS up FROM otel.otel_metrics_gauge\nWHERE MetricName = 'up' AND ServiceName = 'vllm'\n"
                    "  AND $__timeFilter(TimeUnix)\nORDER BY TimeUnix DESC LIMIT 1",
                    table=True,
                )
            ],
            description="1 while Prometheus scrape of host.docker.internal:8000/metrics succeeds; 0 when vLLM is not running.",
            fieldConfig={
                "defaults": {
                    "mappings": [
                        {
                            "type": "value",
                            "options": {
                                "0": {"text": "DOWN", "color": "red"},
                                "1": {"text": "UP", "color": "green"},
                            },
                        }
                    ]
                },
                "overrides": [],
            },
        ),
        ts(
            "Scrape up over time",
            4,
            0,
            4,
            4,
            [
                target(
                    "SELECT $__timeInterval(TimeUnix) AS t, min(Value) AS up FROM otel.otel_metrics_gauge\nWHERE MetricName = 'up' AND ServiceName = 'vllm' AND $__timeFilter(TimeUnix)\nGROUP BY t ORDER BY t"
                )
            ],
        ),
        ts(
            "Time to first token (p50 / p95 / p99)",
            0,
            4,
            12,
            8,
            quant_target("vllm:time_to_first_token_seconds", lat),
            unit="s",
        ),
        ts(
            "Inter-token latency (p50 / p95 / p99)",
            12,
            4,
            12,
            8,
            quant_target("vllm:inter_token_latency_seconds", lat),
            unit="s",
        ),
        ts(
            "End-to-end request latency (p50 / p95 / p99)",
            0,
            12,
            12,
            8,
            quant_target("vllm:e2e_request_latency_seconds", lat),
            unit="s",
        ),
        ts(
            "Queue time (p50 / p95 / p99)",
            12,
            12,
            12,
            8,
            quant_target("vllm:request_queue_time_seconds", lat),
            unit="s",
        ),
        ts(
            "Requests running / waiting",
            0,
            20,
            12,
            8,
            [
                target(gauge("vllm:num_requests_running", "running", "max(Value)"), "A"),
                target(gauge("vllm:num_requests_waiting", "waiting", "max(Value)"), "B"),
            ],
        ),
        ts(
            "KV cache usage",
            12,
            20,
            6,
            8,
            [target(gauge("vllm:kv_cache_usage_perc", "kv_cache_usage", "max(Value)"))],
            unit="percentunit",
            lo=0,
            hi=1,
            description="Fraction of KV cache blocks in use (0-1).",
        ),
        ts(
            "Prefix-cache hit rate (increase(hits) / increase(queries))",
            18,
            20,
            6,
            8,
            [target(prefix)],
            unit="percentunit",
            description="Empty (NaN) buckets had no prefix-cache queries.",
        ),
        ts(
            "Prompt / generation tokens per second",
            0,
            28,
            12,
            8,
            [
                target(rate_sql("vllm:prompt_tokens_total", alias="prompt_tokens_per_s"), "A"),
                target(
                    rate_sql("vllm:generation_tokens_total", alias="generation_tokens_per_s"), "B"
                ),
            ],
            unit="short",
        ),
        ts(
            "Preemptions (increase per bucket)",
            12,
            28,
            6,
            8,
            [target(rate_sql("vllm:num_preemptions_total", value="increase", alias="preemptions"))],
            description="vllm:num_preemptions_total; 0 unless the KV cache ran out.",
        ),
        ts(
            "Requests finished (increase per bucket, by reason)",
            18,
            28,
            6,
            8,
            [
                target(
                    rate_sql(
                        "vllm:request_success_total",
                        "finished_reason",
                        value="increase",
                        alias="requests",
                    )
                )
            ],
        ),
    ]
    variables = [
        query_var(
            "model_name",
            "model_name",
            "SELECT DISTINCT Attributes['model_name'] FROM otel.otel_metrics_gauge "
            "WHERE MetricName = 'vllm:num_requests_running' AND $__timeFilter(TimeUnix) ORDER BY 1",
        )
    ]
    return dashboard(
        "aol-vllm-serving",
        "vLLM serving",
        "vLLM /metrics scraped by the Collector into ClickHouse. PromQL-style rate and "
        "histogram_quantile are SQL snippets (deploy/compose/clickhouse/snippets).",
        ps,
        variables,
    )


# --- Gateway (LiteLLM spans) -------------------------------------------------------------------

G_WHERE = "ServiceName = 'litellm' AND SpanName = 'litellm_request' AND $__timeFilter(Timestamp)"
G_MODEL = "('${model}' = '__all__' OR SpanAttributes['litellm.model_group'] = '${model}')"


def gateway() -> dict:
    where = f"{G_WHERE}\n  AND {G_MODEL}"
    bucket = "$__timeInterval(Timestamp) AS t"
    ps = [
        ts(
            "Requests per minute by model group",
            0,
            0,
            12,
            8,
            [
                target(
                    f"SELECT {bucket},\n  SpanAttributes['litellm.model_group'] AS series,\n"
                    f"  count() * 60 / $__interval_s AS requests_per_min\nFROM otel.otel_traces\n"
                    f"WHERE {where}\nGROUP BY t, series ORDER BY t, series"
                )
            ],
            description="One litellm_request span per upstream attempt, so a fallback counts "
            "once for the failed model and once for the model that answered.",
        ),
        ts(
            "Latency p50 / p95 of successful requests (ms)",
            12,
            0,
            12,
            8,
            [
                target(
                    f"SELECT {bucket},\n  quantile(0.5)(Duration) / 1e6 AS p50_ms,\n"
                    f"  quantile(0.95)(Duration) / 1e6 AS p95_ms\nFROM otel.otel_traces\n"
                    f"WHERE {where} AND StatusCode != 'Error'\nGROUP BY t ORDER BY t"
                )
            ],
            unit="ms",
        ),
        panel(
            "stat",
            "Error rate (failed attempts / attempts)",
            0,
            8,
            4,
            4,
            [
                target(
                    "SELECT countIf(StatusCode = 'Error') / greatest(count(), 1) AS error_rate\n"
                    f"FROM otel.otel_traces\nWHERE {where}",
                    table=True,
                )
            ],
            unit="percentunit",
        ),
        panel(
            "stat",
            "Fallbacks (traces with a failed and a successful attempt)",
            4,
            8,
            4,
            4,
            [
                target(
                    "SELECT countIf(failed > 0 AND ok > 0) AS fallbacks FROM (\n"
                    "  SELECT TraceId, countIf(StatusCode = 'Error') AS failed,"
                    " countIf(StatusCode != 'Error') AS ok\n  FROM otel.otel_traces\n"
                    f"  WHERE {where}\n  GROUP BY TraceId)",
                    table=True,
                )
            ],
            description="LiteLLM exports no fallback attribute; a fallback shows up as an Error "
            "litellm_request followed by an Ok one for another model group in the same trace.",
        ),
        ts(
            "Errors and fallbacks per bucket",
            8,
            8,
            16,
            8,
            [
                target(
                    f"SELECT {bucket},\n  countIf(StatusCode = 'Error') AS failed_attempts,\n"
                    "  countIf(StatusCode = 'Error' AND TraceId IN (\n"
                    "    SELECT TraceId FROM otel.otel_traces\n"
                    "    WHERE ServiceName = 'litellm' AND SpanName = 'litellm_request'\n"
                    "      AND StatusCode != 'Error' AND $__timeFilter(Timestamp))) AS rescued_by_fallback\n"
                    f"FROM otel.otel_traces\nWHERE {where}\nGROUP BY t ORDER BY t"
                )
            ],
        ),
        ts(
            "Tokens per bucket (input / output, from LiteLLM spans)",
            0,
            16,
            12,
            8,
            [
                target(
                    f"SELECT {bucket},\n"
                    "  sum(toFloat64OrZero(SpanAttributes['gen_ai.usage.input_tokens'])) AS input_tokens,\n"
                    "  sum(toFloat64OrZero(SpanAttributes['gen_ai.usage.output_tokens'])) AS output_tokens\n"
                    f"FROM otel.otel_traces\nWHERE {where}\nGROUP BY t ORDER BY t"
                )
            ],
            unit="short",
        ),
        ts(
            "Cost per bucket (LiteLLM, USD; 0 for local models)",
            12,
            16,
            12,
            8,
            [
                target(
                    f"SELECT {bucket},\n"
                    "  sum(toFloat64OrZero(SpanAttributes['gen_ai.cost.total_cost'])) AS cost_usd\n"
                    f"FROM otel.otel_traces\nWHERE {where}\nGROUP BY t ORDER BY t"
                )
            ],
            unit="currencyUSD",
            description="gen_ai.cost.total_cost. The local tier has price 0 in "
            "deploy/compose/litellm/config.yaml, so this stays 0 until a priced model is routed.",
        ),
        panel(
            "table",
            "Cost per session (LiteLLM)",
            0,
            24,
            10,
            8,
            [
                target(
                    "SELECT SpanAttributes['session.id'] AS session_id,\n"
                    "  any(SpanAttributes['variant.id']) AS variant,\n  count() AS requests,\n"
                    "  sum(toFloat64OrZero(SpanAttributes['gen_ai.usage.total_tokens'])) AS tokens,\n"
                    "  sum(toFloat64OrZero(SpanAttributes['gen_ai.cost.total_cost'])) AS cost_usd\n"
                    f"FROM otel.otel_traces\nWHERE {where} AND SpanAttributes['session.id'] != ''\n"
                    "GROUP BY session_id ORDER BY min(Timestamp) DESC LIMIT 100",
                    table=True,
                )
            ],
        ),
        panel(
            "table",
            "Recent gateway requests (trace id joins to claude_code.llm_request)",
            10,
            24,
            14,
            8,
            [
                target(
                    "SELECT Timestamp, TraceId, SpanAttributes['litellm.model_group'] AS model,\n"
                    "  StatusCode AS status, round(Duration / 1e6) AS ms,\n"
                    "  SpanAttributes['gen_ai.usage.total_tokens'] AS tokens,\n"
                    "  SpanAttributes['session.id'] AS session_id,\n"
                    "  SpanAttributes['variant.id'] AS variant\n"
                    f"FROM otel.otel_traces\nWHERE {where}\nORDER BY Timestamp DESC LIMIT 50",
                    table=True,
                )
            ],
        ),
    ]
    variables = [
        query_var(
            "model",
            "model group",
            "SELECT DISTINCT SpanAttributes['litellm.model_group'] FROM otel.otel_traces "
            "WHERE ServiceName = 'litellm' AND SpanName = 'litellm_request' "
            "AND $__timeFilter(Timestamp) ORDER BY 1",
        )
    ]
    return dashboard(
        "aol-gateway",
        "Gateway (LiteLLM)",
        "LiteLLM spans (service litellm) in ClickHouse: one litellm_request span per upstream "
        "attempt. Latency and error rate come from spans; cost and tokens from span attributes.",
        ps,
        variables,
    )


# --- Eval scoreboard -------------------------------------------------------------------------

BOOTSTRAP = 1000  # resamples in SQL (aol eval report uses 10000 with a Python RNG)


def eval_latest() -> str:
    """CTE: the latest ingested run per variant (and dataset), optionally of one dataset."""
    ds = var("dataset")
    return (
        "WITH latest AS (\n"
        "  SELECT variant_id, dataset, argMax(run_id, created_at) AS run_id\n"
        "  FROM otel.eval_runs FINAL WHERE ({ds} = '' OR dataset = {ds})\n"
        "  GROUP BY variant_id, dataset\n), "
        "per_task AS (\n"
        "  SELECT r.variant_id AS variant_id, r.task AS task, avg(r.passed) AS rate,\n"
        "    sum(r.agent_s + r.verifier_s) AS secs, sum(r.input_tokens + r.output_tokens) AS tokens,\n"
        "    sum(r.passed) AS solved, count() AS trials\n"
        "  FROM otel.eval_results AS r FINAL INNER JOIN latest AS l ON r.run_id = l.run_id\n"
        "  GROUP BY variant_id, task\n), "
        "per_variant AS (\n"
        "  SELECT variant_id, arraySort(groupArray(rate)) AS rates, length(rates) AS n,\n"
        "    sum(solved) AS solved, sum(trials) AS trials, sum(secs) AS secs, sum(tokens) AS tokens\n"
        "  FROM per_task GROUP BY variant_id\n)\n"
    ).replace("{ds}", ds)


EVAL_NAME = "coalesce(nullIf(v.name, ''), p.variant_id)"
EVAL_FROM = (
    "FROM per_variant AS p LEFT JOIN otel.variants AS v FINAL ON v.variant_id = p.variant_id"
)
EVAL_BOOT = (
    f"arraySort(arrayMap(b -> arraySum(arrayMap(i -> p.rates[1 + cityHash64(b, i) % p.n], "
    f"range(p.n))) / p.n, range({BOOTSTRAP})))"
)


def eval_scoreboard() -> dict:
    lo, hi = int(0.025 * BOOTSTRAP), int(0.975 * BOOTSTRAP)
    pass_sql = (
        eval_latest().rstrip("\n")
        + f",\n boot AS (SELECT p.variant_id AS variant_id, {EVAL_BOOT} AS b {EVAL_FROM})\n"
        f"SELECT {EVAL_NAME} AS variant,\n"
        "  round(100 * arrayAvg(p.rates), 1) AS pass_at_1,\n"
        f"  round(100 * boot.b[{lo + 1}], 1) AS ci_low,\n"
        f"  round(100 * boot.b[{hi}], 1) AS ci_high\n"
        f"{EVAL_FROM}\nINNER JOIN boot ON boot.variant_id = p.variant_id\nORDER BY variant"
    )
    table_sql = (
        eval_latest().rstrip("\n")
        + f",\n boot AS (SELECT p.variant_id AS variant_id, {EVAL_BOOT} AS b {EVAL_FROM})\n"
        f"SELECT {EVAL_NAME} AS variant, p.n AS tasks, p.trials AS trials, p.solved AS solved,\n"
        "  round(100 * arrayAvg(p.rates), 1) AS `pass@1 %`,\n"
        f"  concat(toString(round(100 * boot.b[{lo + 1}])), ' to ', "
        f"toString(round(100 * boot.b[{hi}]))) AS `95% CI (bootstrap over tasks)`\n"
        f"{EVAL_FROM}\nINNER JOIN boot ON boot.variant_id = p.variant_id\nORDER BY variant"
    )
    time_sql = (
        eval_latest().rstrip("\n") + f"\nSELECT {EVAL_NAME} AS variant,\n"
        "  if(p.solved = 0, NULL, round(p.secs / p.solved / 60, 1)) AS minutes_per_solved_task\n"
        f"{EVAL_FROM}\nORDER BY variant"
    )
    tokens_sql = (
        eval_latest().rstrip("\n") + f"\nSELECT {EVAL_NAME} AS variant,\n"
        "  if(p.solved = 0, NULL, round(p.tokens / p.solved)) AS tokens_per_solved_task\n"
        f"{EVAL_FROM}\nORDER BY variant"
    )
    bars = {"options": {"xField": "variant", "showValue": "auto", "legend": {"showLegend": True}}}
    ps = [
        panel(
            "barchart",
            "pass@1 per variant with 95% CI (bars: estimate, low, high)",
            0,
            0,
            10,
            9,
            [target(pass_sql, table=True)],
            unit="percent",
            description="pass@1 = mean over tasks of the per-task pass rate. The CI is a "
            "percentile bootstrap over TASKS (1000 resamples, hash-seeded so it is stable); "
            "`aol eval report` uses 10000 resamples, so the last digit can differ. Latest run "
            "per variant. With few tasks the interval is wide: that is the point.",
            **bars,
        ),
        panel(
            "table",
            "Scoreboard (latest run per variant)",
            10,
            0,
            14,
            9,
            [target(table_sql, table=True)],
        ),
        panel(
            "barchart",
            "Wall-clock per solved task (agent + verifier, minutes)",
            0,
            9,
            12,
            8,
            [target(time_sql, table=True)],
            unit="m",
            description="Agent plus verifier time of all trials (failures and timeouts "
            "included) divided by solved trials. Agent install and container start excluded.",
            **bars,
        ),
        panel(
            "barchart",
            "Tokens per solved task (input + output)",
            12,
            9,
            12,
            8,
            [target(tokens_sql, table=True)],
            unit="short",
            description="Tokens of all trials divided by solved trials. Local models cost 0 "
            "USD, so tokens stand in for cost. Input tokens count every turn of the context.",
            **bars,
        ),
    ]
    variables = [
        query_var("dataset", "dataset", "SELECT DISTINCT dataset FROM otel.eval_runs ORDER BY 1")
    ]
    return dashboard(
        "aol-eval-scoreboard",
        "Eval scoreboard",
        "Ingested eval runs (aol eval ingest): pass@1 with bootstrap CI, time and tokens per "
        "solved task. Not tied to the time picker. Small task counts are underpowered: see "
        "docs/evals.md.",
        ps,
        variables,
    )


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, d in (
        ("sessions-overview", sessions_overview()),
        ("vllm-serving", vllm_serving()),
        ("gateway", gateway()),
        ("eval-scoreboard", eval_scoreboard()),
    ):
        (OUT / f"{name}.json").write_text(json.dumps(d, indent=2) + "\n")
        print("wrote", OUT / f"{name}.json")


if __name__ == "__main__":
    main()
