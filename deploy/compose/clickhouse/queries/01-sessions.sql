-- Sessions by profile and variant (metric session.count; delta temporality, so sum).
SELECT
    ResourceAttributes['profile']    AS profile,
    ResourceAttributes['variant.id'] AS variant_id,
    Attributes['session.id']         AS session_id,
    min(TimeUnix)                    AS first_seen,
    sum(Value)                       AS session_count
FROM otel.otel_metrics_sum
WHERE MetricName = 'claude_code.session.count'
  AND ({session_id:String} IN ('', 'latest') OR Attributes['session.id'] = {session_id:String})
GROUP BY profile, variant_id, session_id
ORDER BY first_seen DESC
LIMIT 10
