-- Eval results store (M4-E2). Idempotent: every statement is CREATE ... IF NOT EXISTS.
-- Applied by the ClickHouse image on a fresh data dir (mounted into docker-entrypoint-initdb.d)
-- and by `aol eval ingest` on an existing stack. Keep statements free of semicolons in comments.
-- Rows are replaced per sort key (ReplacingMergeTree); `aol eval ingest` also deletes a run's rows
-- before inserting, so re-ingesting never duplicates. Read with FINAL.

CREATE TABLE IF NOT EXISTS otel.variants
(
    variant_id    String,
    name          String,
    agent         LowCardinality(String),
    agent_version String,
    model         String,
    profile       LowCardinality(String),
    ingested_at   DateTime64(3, 'UTC') DEFAULT now64(3)
)
ENGINE = ReplacingMergeTree(ingested_at)
ORDER BY variant_id;

CREATE TABLE IF NOT EXISTS otel.eval_runs
(
    run_id         String,
    variant_id     String,
    dataset        String,
    dataset_hash   String,
    config_hash    String,
    k              UInt16,
    harbor_version String,
    git_sha        String,
    git_dirty      UInt8,
    status         LowCardinality(String),
    created_at     DateTime64(3, 'UTC'),
    finished_at    Nullable(DateTime64(3, 'UTC')),
    n_trials       UInt32,
    n_errors       UInt32,
    run_dir        String,
    ingested_at    DateTime64(3, 'UTC') DEFAULT now64(3)
)
ENGINE = ReplacingMergeTree(ingested_at)
ORDER BY run_id;

-- One row per Harbor trial. session_id is the agent session (joins to telemetry session.id),
-- run_id and variant_id match the eval.run_id and variant.id resource attributes.
CREATE TABLE IF NOT EXISTS otel.eval_results
(
    run_id          String,
    variant_id      String,
    dataset         String,
    task            String,
    trial           UInt16,
    trial_name      String,
    reward          Float64,
    passed          UInt8,
    reward_valid    UInt8,
    error_type      LowCardinality(String),
    error_message   String,
    timed_out       UInt8,
    env_setup_s     Float64,
    install_s       Float64,
    agent_s         Float64,
    verifier_s      Float64,
    total_s         Float64,
    input_tokens    UInt64,
    output_tokens   UInt64,
    cache_tokens    UInt64,
    cost_usd        Nullable(Float64),
    session_id      String,
    trajectory_path String,
    started_at      Nullable(DateTime64(3, 'UTC')),
    finished_at     Nullable(DateTime64(3, 'UTC')),
    ingested_at     DateTime64(3, 'UTC') DEFAULT now64(3)
)
ENGINE = ReplacingMergeTree(ingested_at)
ORDER BY (run_id, task, trial);

-- Scores of any source. Verifier scores come from Harbor rewards. Judge scores carry the pinned
-- judge model and prompt version so runs scored by different judges are never mixed silently.
CREATE TABLE IF NOT EXISTS otel.scores
(
    run_id               String,
    variant_id           String,
    task                 String,
    trial                UInt16,
    session_id           String,
    source               Enum8('verifier' = 1, 'judge' = 2, 'human' = 3, 'online' = 4),
    name                 LowCardinality(String),
    value                Float64,
    comment              String,
    judge_model          String,
    judge_prompt_version String,
    created_at           DateTime64(3, 'UTC') DEFAULT now64(3),
    ingested_at          DateTime64(3, 'UTC') DEFAULT now64(3)
)
ENGINE = ReplacingMergeTree(ingested_at)
ORDER BY (run_id, task, trial, source, name, judge_model, judge_prompt_version);
