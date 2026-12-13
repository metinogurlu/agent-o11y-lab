# Local model serving (vllm-metal)

Two open models are served natively on macOS (Apple Silicon) by
[vllm-metal](https://github.com/vllm-project/vllm-metal), exposing an OpenAI-compatible
API and an Anthropic-compatible `/v1/messages` API on `127.0.0.1:8000`. Metal is not available
inside Docker, so the server runs on the host and containers reach it via
`host.docker.internal`. Only one model is loaded at a time (unified-memory budget).

## Install

```sh
serving/install.sh
```

Installs the pinned vLLM `0.35.0` core wheel and vllm-metal `0.35.0` wheel (sha256-verified)
into a uv venv at `${VLLM_METAL_VENV:-~/.venv-vllm-metal}` (Python 3.12), then the torch
requirements shipped in the wheel. It is idempotent: a second run is a no-op when both versions
match. Requirements: macOS >= 15, arm64, `uv`. The upstream installer is not used because it
pipes `main` from the network without a version pin.

The script never runs `sudo`. If a model fails to load for lack of GPU memory, the macOS wired
limit can be raised by hand (resets on reboot): `sudo sysctl iogpu.wired_limit_mb=40960`.
Neither model needed this on a 48 GB machine.

## Models

| Name | HF repo (pinned revision) | Size | Base / license |
|---|---|---|---|
| `qwen3.6-35b-a3b` | `mlx-community/Qwen3.6-35B-A3B-4bit` @ `38740b847e4cb78f352aba30aa41c76e08e6eb46` | 20.4 GB | Qwen/Qwen3.6-35B-A3B, Apache-2.0 |
| `qwen3.8-27b` | `mlx-community/Qwen3.8-27B-4bit` @ `b935172e4bb5dcd0543774a34748fb92422e3027` | 16.1 GB | Qwen/Qwen3.8-27B, Apache-2.0 |

Both are MLX 4-bit conversions of vision-language models, served text-only. Manifests live in
`serving/models/*.yaml` and are validated by `agent_o11y_lab.serving` (revision must be a
40-hex commit, served name must not contain `/`).

## Serve

```sh
serving/serve.sh qwen3.6-35b-a3b      # or qwen3.8-27b; downloads the pinned snapshot on first use
serving/health.sh                     # waits for /health (default timeout 600 s)
scripts/serving-smoke.sh qwen3.6-35b-a3b   # /v1/models + tool call on both APIs
```

`serve.sh` refuses to start if port 8000 is already listening. `aol serve-cmd <model>` prints the
`vllm serve` arguments built from the manifest.

### Flags and why

| Flag | Reason |
|---|---|
| `--served-model-name` (no `/`) | clients such as coding agents break on names containing `/` |
| `--max-model-len 65536` | agent system prompts plus tool output are large |
| `--max-num-batched-tokens 8192` | chunked prefill size on Metal |
| `--kv-cache-memory-bytes` | explicit KV size (overrides `--gpu-memory-utilization`, default 0.92 of the GPU working set) so the footprint is predictable and a Docker stack fits beside it |
| `--enable-auto-tool-choice --tool-call-parser qwen3_coder` | structured `tool_calls` / `tool_use` |
| `--reasoning-parser qwen3` | separates thinking from the answer |

Prefix caching is on by default.

## Memory footprint (measured, 48 GB machine)

Measured with `footprint <EngineCore pid>` (physical footprint incl. GPU allocations) after the
smoke test, 64K max length:

| Model | KV cache | Engine footprint | EngineCore RSS |
|---|---|---|---|
| qwen3.6-35b-a3b | 2 GiB | 22 GB | ~17.3 GB |
| qwen3.8-27b | 4.5 GiB | 21 GB | ~21.4 GB |

Plus ~1 GB for the API server process. Both stay within the ~24 GB target, leaving room for a
<= 18 GB Docker stack. The 27B needs at least 4.31 GiB of KV for one 64K sequence (startup fails
with 4 GiB); the 35B-A3B fits a 64K sequence in 2 GiB.

## Claude Code against the local server

The `lab` profile ([`profiles/`](../profiles/README.md)) points Claude Code at this server.

```sh
serving/serve.sh qwen3.6-35b-a3b      # in one shell, then serving/health.sh
scripts/smoke-lab.sh qwen3.6-35b-a3b  # headless Claude Code fixes a two-file bug
```

`smoke-lab.sh` uses a throwaway Claude config dir (no user settings, MCP servers or login),
refuses non-local endpoints and keeps the stream-json log in `runs/smoke-lab/`. Both models pass
(35B-A3B in about 25 s, 27B in about 3 min, one run each). Two client settings are needed:

- `CLAUDE_CODE_EFFORT_LEVEL=medium`: Qwen3.8's chat template answers Claude Code's default
  `high` effort with HTTP 400.
- `CLAUDE_CODE_MAX_OUTPUT_TOKENS=8192`: prompt plus requested output must fit 65536 tokens.
  Claude Code does not know the server's window, so long sessions can still overflow it.

The WebSearch tool does not work (server-side tools are rejected with HTTP 400).

## Prefix caching with Claude Code

Method: read `vllm:prefix_cache_queries_total` and `vllm:prefix_cache_hits_total` from
`/metrics` before and after, and take the difference. Qwen3.6-35B-A3B, measured 2026-12-13:

| Traffic | Prompt tokens queried | Tokens hit | Hit share |
|---|---|---|---|
| one `smoke-lab.sh` run, 5 requests (fresh server) | 31299 | 22176 | 71% |
| a second run, same server | 31866 | 22176 | 70% |
| `aol bench serve`, unique 24K-token prompt | about 23800 | 0 | 0% |
| `aol bench serve`, repeated 24K-token prefix | 23728 | 23232 | 98% |

The prompt grew from about 5.0K to 7.2K tokens over the turns of the first run, so the hits mean
that later turns reused earlier ones. Hits came in multiples of 1056 tokens, so short prompts
may not hit at all. Effect on latency: see [benchmarks.md](benchmarks.md).

vLLM warns that these chat templates require system-first ordering, so inline system messages
in `/v1/messages` requests (Claude Code's per-turn reminders) are merged into the leading system
prompt. Each new one changes the prefix and the rest of the conversation misses the cache. A
chat template that accepts non-leading system messages would avoid this (not done yet).

## Observability findings

Command: `curl localhost:8000/metrics` against both models.

**Metrics: the full vLLM Prometheus set is exposed** (41 `vllm:*` metric families), including:

- latency: `time_to_first_token_seconds`, `inter_token_latency_seconds`,
  `e2e_request_latency_seconds`, `request_queue_time_seconds`, `request_prefill_time_seconds`,
  `request_decode_time_seconds`, `request_time_per_output_token_seconds`
- cache: `kv_cache_usage_perc`, `prefix_cache_queries_total`, `prefix_cache_hits_total`,
  `prompt_tokens_cached_total`
- scheduler: `num_requests_running`, `num_requests_waiting`, `num_preemptions_total`
- tokens: `prompt_tokens_total`, `generation_tokens_total`, per-request token histograms
- plus `http_*` request metrics, `tool_call_parser_invocations_total`, `request_success_total`

Missing / of limited use: the old GPU/CPU cache split and swap metrics do not exist (V1 engine).
Metal-specific metrics (GPU utilisation, unified-memory pressure) are not exposed; use
`footprint`/`memory_pressure` externally. `kv_cache_usage_perc` read 0.0 after requests finished,
as expected (blocks freed).

**Prefix caching works** on the hybrid Qwen3.6: after sending the same ~1.1K-token prompt
twice, the cumulative `prefix_cache_hits_total` counter read 1056 of 2986 queries, which includes
earlier requests on that server (it is experimental on hybrid
Qwen3.5/3.6/3.8, so verify before relying on it).

**Tracing: works, with a protocol caveat.**
`--otlp-traces-endpoint http://127.0.0.1:4318/v1/traces` defaults to **gRPC** (the path is
ignored and export fails against an HTTP receiver). Setting
`OTEL_EXPORTER_OTLP_TRACES_PROTOCOL=http/protobuf` makes vLLM POST to `/v1/traces`; a throwaway
Python HTTP sink received spans. Each request yields an `llm_request` span (scope `vllm.llm_engine`)
with `gen_ai.request.*` (id, max_tokens, n, temperature, top_p), `gen_ai.usage.prompt_tokens`,
`gen_ai.usage.completion_tokens` and `gen_ai.latency.*` (time_to_first_token, e2e, time_in_queue,
time_in_model_prefill/decode/inference). Opt in with `SERVE_OTLP=1 serving/serve.sh <model>` (adds the flag and the protocol variable;
`SERVE_OTLP_ENDPOINT` overrides the URL). vLLM honours an inbound `traceparent` (verified with a
direct request), but LiteLLM does not forward it, so behind the gateway the span is a separate
trace (see [gateway.md](gateway.md#trace-continuity)).

## Known limits

- Prefix caching is experimental for the hybrid Gated DeltaNet models (Qwen3.6/3.8) on Metal.
- Both models are VLMs served text-only; image input is not exercised.
- One model at a time; switching requires stopping the server (a restart takes 30-60 s).
- Reasoning models spend tokens on thinking; give `max_tokens` headroom for tool-call requests.
