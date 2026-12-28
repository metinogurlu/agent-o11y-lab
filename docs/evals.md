# Evals (Harbor + Terminal-Bench)

[Harbor](https://pypi.org/project/harbor/) runs Claude Code inside Docker against Terminal-Bench
tasks; the agent talks to the local model through the LiteLLM gateway on the host. Only local
variants run (no hosted tier, no API credits).

## What is pinned

| | |
|---|---|
| Harbor | `harbor==0.28.0` in the `harbor` dependency group (`pyproject.toml`, `uv.lock`). Not in the default sync: it brings litellm, fastapi and about 110 more packages. |
| Agent | Claude Code `2.1.332`, installed in each container by Harbor (`--ak version=...`) |
| Dataset | `bench@v1`: 40 tasks of `terminal-bench/terminal-bench-2-1` at registry digest `sha256:7d7bdc1c...`, each task pinned by its own digest |
| Variants | the spec in `variants/` (model, quant, serving flags, effort); its `variant.id` tags every signal |

Harbor commands: `uv run --locked --group harbor harbor ...`.

## Variants

| Name | `variant.id` | Model |
|---|---|---|
| `local-35b-a3b` | `9babba7946` | Qwen3.6-35B-A3B, MLX 4-bit |
| `local-27b` | `fb81bd0271` | Qwen3.8-27B, MLX 4-bit |

Print one with `aol variant id variants/<name>.yaml`. Any edit to a spec changes its id; tests pin
both ids.

## Dataset bench@v1

`evals/datasets/bench@v1/manifest.yaml` lists the tasks (id, digest, difficulty, category, agent
timeout), the selection criteria and a `content_hash` over the whole manifest. Selection: agent
timeout up to 30 min, at most 2 CPUs and 4 GB, no GPU, text only (no image or video input), no qemu
or Windows installs, no multi-GB downloads or long source builds. Mix: 4 easy, 29 medium, 7 hard.

Published versions never change. `evals/datasets/published.txt` records each version's hash;
`make check-datasets` (part of `make verify`) fails if a manifest no longer matches its own hash,
the ledger, or the manifest on `main`. To change the dataset, add `bench@v2`.

## Run

```sh
make up                                    # gateway and telemetry stack (needs deploy/compose/.env)
serving/serve.sh qwen3.6-35b-a3b           # one model at a time, matching the variant
serving/health.sh
uv run aol eval run --dataset bench@v1 --variant local-35b-a3b --k 1 --limit 3
uv run --group harbor harbor view runs/<run_id>      # browse trajectories
```

`--variant` takes a name from `variants/` or a file path; `--limit N` runs the first N tasks of the
manifest; `--k` is trials per task. Tasks run one at a time (one model server).

`runs/<run_id>/` (git-ignored) holds `run.json` and the Harbor job in `job/`. `run.json` has the
config, `config_hash`, dataset hash, variant id, Harbor version, git sha and exit code. The config
hash covers dataset hash, task list, variant id, model, agent, `k`, `--limit` and the Harbor
version, so the same command twice gives two run ids with one config hash.

The agent environment comes from `profiles/lab.env`. In the container the gateway is
`http://host.docker.internal:4000`; the token is passed to Harbor by environment variable only (not
in argv, `run.json` or logs). `OTEL_RESOURCE_ATTRIBUTES` carries `variant.id`, `profile`,
`eval.run_id` and `eval.dataset`, and `X-Variant-Id` is sent to the gateway, so telemetry from the
containers lands in ClickHouse with those keys (checked: rows with `variant.id=9babba7946` and the
run id).

## Timings (35B-A3B, M5 Pro 48 GB, 2026-12-15)

Single task through the lab profile (`fix-git`, easy): passed, 178 s in total (container 10 s, agent
install 118 s, agent 39 s, verifier 7 s).

`aol eval run --dataset bench@v1 --variant local-35b-a3b --k 1 --limit 3` took 42 min:

| Task (difficulty) | Result | Container | Agent install | Agent | Verifier | Total | Tokens in / out |
|---|---|---|---|---|---|---|---|
| adaptive-rejection-sampler (medium) | fail, agent timeout | 5 s | 279 s | 900 s | 22 s | 1212 s | 295k / 49k |
| break-filter-js-from-html (medium) | fail | 32 s | 93 s | 229 s | 19 s | 377 s | 111k / 14k |
| build-cython-ext (medium) | pass | 28 s | 91 s | 556 s | 5 s | 684 s | 2.57M / 14k |

One run per task: pass rates here say nothing about the model. Agent install runs `curl | bash`
inside every container and costs 1.5 to 5 minutes (the first includes pulling the task image).
27B was not run; its decode is about 4x slower (see [benchmarks.md](benchmarks.md)), so expect
longer agent phases and more timeouts.

## Results: bench@v1, both local models (2026-12-26 to 28)

One trial per task (`k=1`), M5 Pro 48 GB, one task at a time. Runs
`20261226T172421-9babba7946-eff6c1` (35B, 9 h) and `20261227T210557-fb81bd0271-17444d` (27B,
12 h 40 min).

```text
dataset bench@v1
variant        tasks  pass@1 [95% CI]  pass@k   solved  vs local-27b (paired)    time/solved  tokens/solved  cost/solved
-------------  -----  ---------------  -------  ------  -----------------------  -----------  -------------  -----------
local-27b      40     25% [12%, 40%]   - (k=1)  10/40   baseline                 64.6 min     800k           0 (local)
local-35b-a3b  40     35% [20%, 50%]   - (k=1)  14/40   +10 pts [-8%, 28%] n=40  30.1 min     2294k          0 (local)
```

| | 35B-A3B | 27B |
|---|---|---|
| Solved: easy (4) / medium (29) / hard (7) | 2 / 11 / 1 | 0 / 9 / 1 |
| Solved within the time limit | 13 | 7 |
| Solved, but hit the time limit | 1 | 3 |
| Unsolved, hit the time limit | 14 | 30 |
| Unsolved, finished | 10 | 0 |
| Unsolved, output token limit | 2 | 0 |
| Tokens in / out, all trials | 31.1M / 1.06M | 7.6M / 0.42M |

How to read it:

- **The difference is not established.** The paired interval (-8 to +28 points) includes 0. Both
  solved 6 tasks, only the 35B solved 8, only the 27B solved 4.
- **The 27B result is mostly speed.** It hit the agent time limit on 33 of 40 tasks. Scores are for
  this model on this laptop with emulated `amd64` images, not for the model alone.
- **One trial per task.** Which tasks a model solves may change on a rerun; `k=3` (RFC) would take
  about three times as long.
- **The two runs did not have identical agent environments.** The 35B run also forwarded the
  launching Claude Code session's `CLAUDE_CODE_*` variables into the containers; this was fixed
  before the 27B run (only variables set by `profiles/lab.env` are forwarded now). Model settings
  came from the profile in both, but any effect of the extra variables was not measured.

All 40 tasks started on the arm64 Mac.

## Caveats

- Task images are `linux/amd64` only and run emulated on the arm64 Mac; they are slower than on
  native hardware.
- Containers need internet (Claude Code install, task setup).
- Harbor sets `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1`; telemetry still reaches the Collector.
- `harbor view` was checked to start and list jobs (HTTP 200 on `/` and `/api/jobs`) on a one-task
  run; it was not opened in a browser.

## Results in ClickHouse, report and scoreboard

```sh
uv run aol eval ingest runs/<run_id>            # idempotent: the run's rows are replaced
uv run aol eval report [--dataset bench@v1] [--variants a,b]   # first variant = baseline
```

Tables (`deploy/compose/clickhouse/init/10-eval-tables.sql`, `otel` database, ReplacingMergeTree,
read with `FINAL`): `variants`, `eval_runs`, `eval_results` (one row per Harbor trial: reward,
error, timeout flag, env/install/agent/verifier seconds, tokens, trajectory path, `session_id`) and
`scores` (`source` = verifier | judge | human | online, plus `judge_model` and
`judge_prompt_version`). Ingest fills `scores` with the verifier reward only; a re-ingest deletes the
run's verifier rows and leaves judge, human and online scores alone. `eval_results.session_id` is the
agent session and joins to telemetry `session.id` (checked on the sample: 286, 54 and 29 log rows).
A fresh stack creates the tables from the init directory; an existing stack gets them from the first
`aol eval ingest` (the statements are `CREATE ... IF NOT EXISTS`). Credentials come from
`deploy/compose/.env`; The URL is `http://127.0.0.1:8123`.

Statistics (`src/agent_o11y_lab/stats.py`): the task is the unit, trials of one task are
correlated. pass@1 is the mean over tasks of the per-task pass rate, with a percentile bootstrap
95 % CI that resamples tasks (10000 resamples, fixed seed). pass@k is the unbiased estimator of Chen
et al., `1 - C(n-c, k) / C(n, k)` per task, averaged. Differences between variants are paired on the
tasks both ran: per-task rate difference, bootstrap CI over those tasks. The report shows time per
solved task (agent + verifier seconds of all trials, failures included, divided by solved trials;
install excluded) and tokens per solved task. Local models cost 0, so tokens stand in for cost. It
warns when tasks are unpaired, `k` differs, judge versions differ, a variant has several runs (the
latest is used), and always when fewer than 30 tasks are shared ("underpowered").

Sample output. This is a **3-task sample of the 35B variant, one trial per task, not a result**: the
interval is 0 to 100 % because three tasks cannot say more.

```text
dataset bench@v1
variant        tasks  pass@1 [95% CI]  pass@k   solved  vs local-35b-a3b (paired)  time/solved  tokens/solved  cost/solved
-------------  -----  ---------------  -------  ------  -------------------------  -----------  -------------  -----------
local-35b-a3b  3      33% [0%, 100%]   - (k=1)  1/3     baseline                   28.9 min     3055k          0 (local)
time = agent + verifier seconds of all trials / solved trials (setup excluded)
warning: bench@v1: underpowered, only 3 shared tasks (want 30+): the CIs are wide, do not read a difference from these numbers
```

Grafana dashboard "Eval scoreboard" (`aol-eval-scoreboard`, generated by
`scripts/build-dashboards.py`): pass@1 per variant with CI bars, a scoreboard table, wall-clock and
tokens per solved task, latest run per variant. The CI is computed in SQL (1000 resamples, hashed
instead of random), so its last digit can differ from the CLI.

![Eval scoreboard, 3-task sample](img/eval-scoreboard.png)

The full two-model results are in [Results](#results-benchv1-both-local-models-2026-12-26-to-28).
