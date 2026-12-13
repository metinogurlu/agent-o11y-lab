-- Token, cost and activity metrics for a session (delta: sum of exports).
SELECT
    MetricName,
    Attributes['type']  AS type,
    Attributes['model'] AS model,
    sum(Value)          AS total,
    count()             AS exports
FROM otel.otel_metrics_sum
WHERE MetricName LIKE 'claude\_code.%' AND Attributes['session.id'] = {session_id:String}
GROUP BY MetricName, type, model
ORDER BY MetricName, type
