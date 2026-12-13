-- histogram_quantile(q, increase(hist_bucket[step])) for otel.otel_metrics_histogram.
-- Handles cumulative rows (AggregationTemporality = 2, vLLM) and delta rows (= 1).
--
-- Parameters:
--   {metric:String}     MetricName, e.g. 'vllm:time_to_first_token_seconds'
--   {model:String}      Attributes['model_name'] filter; '' = all
--   {q:Float64}         quantile in (0, 1), e.g. 0.95
--   {from:DateTime}, {to:DateTime}   time range (Grafana: $__fromTime / $__toTime)
--   {step:UInt32}       bucket width in seconds (Grafana: $__interval_s)
-- Output: t, value (same unit as the metric; NaN where the bucket saw no observations),
--         count (observations in the bucket).
--
-- How: BucketCounts are per-bucket (not cumulative) counts, one more than ExplicitBounds (the last
-- one is the +Inf bucket). Per series (distinct Attributes), the increment per row is the array
-- difference to the previous row; Count dropping means a reset, so the row itself is the increment.
-- Increments are summed element-wise per time bucket and across series, then interpolated linearly
-- inside the bucket that holds rank q*total, like PromQL histogram_quantile. The first bucket starts
-- at 0; a rank in the +Inf bucket returns the highest finite bound. Series merged in one query must
-- share bucket bounds (true within one metric/server).
SELECT
    t,
    if(total = 0, nan, multiIf(
        idx > length(bounds), bounds[length(bounds)],
        bounds[idx - 1] + (bounds[idx] - bounds[idx - 1]) * (rank - (cums[idx] - arr[idx])) / arr[idx]
    )) AS value,
    total AS count
FROM
(
    SELECT
        t, bounds, arr, total,
        arrayCumSum(arr) AS cums,
        {q:Float64} * total AS rank,
        arrayFirstIndex(c -> c >= {q:Float64} * total, arrayCumSum(arr)) AS idx
    FROM
    (
        SELECT
            t,
            any(ExplicitBounds) AS bounds,
            sumForEach(delta_arr) AS arr,
            sum(delta_cnt) AS total
        FROM
        (
            SELECT
                toStartOfInterval(TimeUnix, INTERVAL {step:UInt32} SECOND) AS t,
                TimeUnix,
                ExplicitBounds,
                multiIf(
                    AggregationTemporality = 1, CAST(BucketCounts AS Array(Int64)),
                    Count >= lagInFrame(Count, 1, Count) OVER w,
                        arrayMap((a, b) -> toInt64(a) - toInt64(b), BucketCounts, lagInFrame(BucketCounts, 1, BucketCounts) OVER w),
                    CAST(BucketCounts AS Array(Int64))
                ) AS delta_arr,
                multiIf(
                    AggregationTemporality = 1, toInt64(Count),
                    Count >= lagInFrame(Count, 1, Count) OVER w, toInt64(Count) - toInt64(lagInFrame(Count, 1, Count) OVER w),
                    toInt64(Count)
                ) AS delta_cnt
            FROM otel.otel_metrics_histogram
            WHERE MetricName = {metric:String}
              AND ({model:String} = '' OR Attributes['model_name'] = {model:String})
              AND TimeUnix >= {from:DateTime} - INTERVAL greatest({step:UInt32}, 60) SECOND
              AND TimeUnix <= {to:DateTime}
            WINDOW w AS (
                PARTITION BY toString(Attributes) ORDER BY TimeUnix
                ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
            )
        )
        WHERE TimeUnix >= {from:DateTime}
        GROUP BY t
    )
)
ORDER BY t
