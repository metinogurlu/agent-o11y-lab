-- Sum of delta counters per time bucket (Claude Code metrics, AggregationTemporality = 1).
-- Each row is already the increment since the previous export, so no previous-row logic is needed.
--
-- Parameters:
--   {metric:String}     MetricName, e.g. 'claude_code.token.usage'
--   {group_key:String}  Attributes key to split by (e.g. 'type', 'model'); '' = one total series
--   {profile:String}, {variant:String}, {session:String}  filters; '' = all
--   {from:DateTime}, {to:DateTime}   time range (Grafana: $__fromTime / $__toTime)
--   {step:UInt32}       bucket width in seconds (Grafana: $__interval_s)
-- Output: t, grp, total.
-- Session total: drop the bucket and group by Attributes['session.id'] instead (sum(Value)).
SELECT
    toStartOfInterval(TimeUnix, INTERVAL {step:UInt32} SECOND) AS t,
    Attributes[{group_key:String}] AS grp,
    sum(Value) AS total
FROM otel.otel_metrics_sum
WHERE MetricName = {metric:String}
  AND AggregationTemporality = 1
  AND TimeUnix >= {from:DateTime} AND TimeUnix <= {to:DateTime}
  AND ({profile:String} = '' OR ResourceAttributes['profile'] = {profile:String})
  AND ({variant:String} = '' OR ResourceAttributes['variant.id'] = {variant:String})
  AND ({session:String} = '' OR Attributes['session.id'] = {session:String})
GROUP BY t, grp
ORDER BY t, grp
