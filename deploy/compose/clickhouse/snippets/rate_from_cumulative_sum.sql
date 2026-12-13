-- rate()/increase() for counters in otel.otel_metrics_sum, counter-reset safe (PromQL: increase(), rate()).
-- Works for cumulative rows (AggregationTemporality = 2, e.g. vLLM via Prometheus scrape) and for
-- delta rows (= 1, e.g. Claude Code): a delta row already is its own increment.
--
-- Parameters:
--   {metric:String}     MetricName, e.g. 'vllm:prompt_tokens_total'
--   {model:String}      Attributes['model_name'] filter; '' = all
--   {group_key:String}  Attributes key to split series by in the output; '' = one total series
--   {from:DateTime}, {to:DateTime}   time range (Grafana: $__fromTime / $__toTime)
--   {step:UInt32}       bucket width in seconds (Grafana: $__interval_s)
-- Output: t (bucket start), grp, increase (counter units per bucket), rate_per_s (increase / step).
--
-- How: one series = distinct Attributes map. Per series, ordered by time, delta = Value - previous Value;
-- if Value < previous Value the counter reset (process restart), so the new Value is the increase since
-- the reset (it restarted from 0), the same rule PromQL applies. The first sample of a series has no
-- baseline and counts 0. Rows from one extra lookback before {from} supply the baseline for the first
-- bucket. StartTimeUnix is not used: the Prometheus receiver leaves it at 1970.
-- Whole-range increase: wrap with `SELECT grp, sum(increase) FROM (...) GROUP BY grp`.
SELECT
    toStartOfInterval(ts, INTERVAL {step:UInt32} SECOND) AS t,
    grp,
    sum(delta) AS increase,
    increase / {step:UInt32} AS rate_per_s
FROM
(
    SELECT
        TimeUnix AS ts,
        Attributes[{group_key:String}] AS grp,
        multiIf(
            AggregationTemporality = 1, Value,
            Value >= lagInFrame(Value, 1, Value) OVER w, Value - lagInFrame(Value, 1, Value) OVER w,
            Value
        ) AS delta
    FROM otel.otel_metrics_sum
    WHERE MetricName = {metric:String}
      AND ({model:String} = '' OR Attributes['model_name'] = {model:String})
      AND TimeUnix >= {from:DateTime} - INTERVAL greatest({step:UInt32}, 60) SECOND
      AND TimeUnix <= {to:DateTime}
    WINDOW w AS (
        PARTITION BY toString(Attributes) ORDER BY TimeUnix
        ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    )
)
WHERE ts >= {from:DateTime}
GROUP BY t, grp
ORDER BY t, grp
