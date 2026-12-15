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

## Caveats

- Task images are `linux/amd64` only and run emulated on the arm64 Mac; they are slower than on
  native hardware, and only tasks listed in the timings above are known to start.
- Containers need internet (Claude Code install, task setup).
- Harbor sets `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1`; telemetry still reaches the Collector.
- `harbor view` was checked to start and list jobs (HTTP 200 on `/` and `/api/jobs`) on a one-task
  run; it was not opened in a browser.
- Ingest into ClickHouse and `aol eval report` are not built yet (M4-E2).
