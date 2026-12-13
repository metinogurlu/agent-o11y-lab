-- Spans per session (needs CLAUDE_CODE_ENHANCED_TELEMETRY_BETA=1 and OTEL_TRACES_EXPORTER=otlp).
SELECT
    SpanName,
    count()                     AS n,
    round(avg(Duration) / 1e6, 1) AS avg_ms,
    uniqExact(TraceId)          AS traces
FROM otel.otel_traces
WHERE ServiceName = 'claude-code' AND SpanAttributes['session.id'] = {session_id:String}
GROUP BY SpanName
ORDER BY min(Timestamp)
