-- Events (logs) per session. Event name is in Body ("claude_code.api_request", ...).
SELECT
    LogAttributes['session.id']    AS session_id,
    ResourceAttributes['profile']  AS profile,
    ResourceAttributes['variant.id'] AS variant_id,
    Body                           AS event,
    count()                        AS n
FROM otel.otel_logs
WHERE ServiceName = 'claude-code' AND LogAttributes['session.id'] = {session_id:String}
GROUP BY session_id, profile, variant_id, event
ORDER BY event
