-- Trace continuity: spans of the traces that contain this Claude Code session, by service.
-- Lab profile with CLAUDE_CODE_PROPAGATE_TRACEPARENT=1: claude-code and litellm share a TraceId.
SELECT
    ServiceName,
    SpanName,
    count()            AS n,
    uniqExact(TraceId) AS traces
FROM otel.otel_traces
WHERE TraceId IN (
    SELECT TraceId FROM otel.otel_traces
    WHERE ServiceName = 'claude-code' AND SpanAttributes['session.id'] = {session_id:String})
  AND SpanName NOT IN ('auth', 'proxy_pre_call', 'self')
GROUP BY ServiceName, SpanName
ORDER BY ServiceName, SpanName;

-- LiteLLM cost and tokens for the session (session.id is set by the Collector from the request
-- metadata). Local models are priced 0 in litellm/config.yaml, so cost is 0 there.
SELECT
    SpanAttributes['session.id']                                  AS session_id,
    any(SpanAttributes['variant.id'])                             AS variant,
    count()                                                       AS requests,
    sum(toFloat64OrZero(SpanAttributes['gen_ai.usage.input_tokens']))  AS input_tokens,
    sum(toFloat64OrZero(SpanAttributes['gen_ai.usage.output_tokens'])) AS output_tokens,
    sum(toFloat64OrZero(SpanAttributes['gen_ai.cost.total_cost']))     AS cost_usd
FROM otel.otel_traces
WHERE ServiceName = 'litellm' AND SpanName = 'litellm_request'
  AND SpanAttributes['session.id'] = {session_id:String}
GROUP BY session_id;

-- Same, from LiteLLM OTLP metrics. They are cumulative histograms re-exported every interval,
-- and each request is its own series (per-request attributes), so take the last value per
-- series (max) and then sum over series. gen_ai.client.token.usage splits input/output.
SELECT
    MetricName,
    token_type,
    sum(cnt)             AS observations,
    round(sum(total), 3) AS total
FROM (
    SELECT
        MetricName,
        Attributes['gen_ai.token.type'] AS token_type,
        max(Count)                      AS cnt,
        max(Sum)                        AS total
    FROM otel.otel_metrics_histogram
    WHERE ServiceName = 'litellm' AND Attributes['session.id'] = {session_id:String}
    GROUP BY MetricName, token_type, Attributes
)
GROUP BY MetricName, token_type
ORDER BY MetricName, token_type;
