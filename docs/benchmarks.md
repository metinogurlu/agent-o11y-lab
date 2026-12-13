# Serving benchmarks

Single-request latency and throughput of the two local models. Measured 2026-12-13.

## Setup

| | |
|---|---|
| Hardware | MacBook Pro, Apple M5 Pro, 48 GB unified memory, on AC power |
| OS | macOS 27.2.1 (26B131) |
| Server | vLLM 0.35.0, vllm-metal 0.35.0 |
| `qwen3.6-35b-a3b` | `mlx-community/Qwen3.6-35B-A3B-4bit` @ `38740b847e4cb78f352aba30aa41c76e08e6eb46`, KV cache 2 GiB |
| `qwen3.8-27b` | `mlx-community/Qwen3.8-27B-4bit` @ `b935172e4bb5dcd0543774a34748fb92422e3027`, KV cache 4.5 GiB |
| Flags | `--max-model-len 65536 --max-num-batched-tokens 8192`, tool-call and reasoning parsers, prefix caching on (default); see [serving.md](serving.md) |

## Results

Median (min-max), n = 5 per cell, about 24K prompt tokens, 256 output tokens.

| Model | Mode | TTFT (s) | Prefill (tok/s) | Decode (tok/s) | Cached prompt tokens |
|---|---|---|---|---|---|
| qwen3.6-35b-a3b | cold | 12.80 (12.42-12.94) | 1859 (1847-1919) | 63.1 (62.9-63.3) | 0 |
| qwen3.6-35b-a3b | warm | 0.43 (0.42-0.44) | 55463 (54510-55891) | 63.5 (61.7-63.6) | 23232 |
| qwen3.8-27b | cold | 73.21 (69.91-74.53) | 323 (321-339) | 14.6 (14.6-14.7) | 0 |
| qwen3.8-27b | warm | 1.47 (1.43-1.63) | 16226 (14687-16638) | 14.6 (14.4-14.6) | 23520 |

On this machine the 35B-A3B (mixture of experts, about 3B active parameters) prefills about 6x
and decodes about 4x faster than the dense 27B. A prefix-cache hit cuts TTFT by about 30x
(35B-A3B) and 50x (27B).

## Method

With the server for one model running (`serving/serve.sh <model>`, `serving/health.sh`):

```sh
uv run aol bench serve               # table; --json adds every sample
```

- Streaming `/v1/chat/completions`, one request at a time, `temperature` 0, `ignore_eos` so
  every answer has 256 tokens. Prompt length is calibrated with `/tokenize`.
- **cold**: each request has its own random pseudo-text, so nothing can be reused.
- **warm**: all requests share the same long prefix and differ only in the final question. One
  unmeasured request fills the cache first.
- TTFT: request start to the first content or reasoning delta.
- Prefill tok/s: prompt tokens / TTFT.
- Decode tok/s: (completion tokens - 1) / (last delta - first delta).
- Cached prompt tokens: change of `vllm:prefix_cache_hits_total` across the request.

## Caveats

- Warm "prefill tok/s" is an effective rate: most of the prompt is not computed at all.
- TTFT includes HTTP, chat templating and tokenization, so prefill tok/s slightly understates
  the engine.
- Random pseudo-text is not representative of code or chat for MoE routing or tokenization.
- One run of n = 5 on a desktop in normal use; no thermal or background-load control, no
  concurrency. Treat small differences as noise.
- KV cache sizes differ between the models, as set in `serving/models/`.
- Prefix caching on these hybrid models is experimental on Metal; agent traffic reuses less
  than the warm case (see [serving.md](serving.md#prefix-caching-with-claude-code)).
