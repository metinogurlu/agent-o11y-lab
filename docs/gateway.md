# LiteLLM gateway

The `lab` profile sends Claude Code to a [LiteLLM](https://github.com/BerriAI/litellm) proxy on
`127.0.0.1:4000`, which forwards to the local vLLM server on the host (`:8000`). The gateway is the
one place where model routing, fallbacks and (from the next epic) request-level telemetry live.

```
claude -> localhost:4000 (LiteLLM, Docker) -> host.docker.internal:8000 (vLLM, host)
```

## Start

```sh
cp deploy/compose/.env.example deploy/compose/.env   # set LITELLM_MASTER_KEY (and the other secrets)
make up                                              # telemetry stack + gateway; waits until healthy
serving/serve.sh qwen3.6-35b-a3b                     # model server (host); one model at a time
set -a; source profiles/lab.env; set +a              # then: claude
```

`scripts/smoke-lab.sh [model]` runs a headless Claude Code session through the gateway;
`scripts/serving-smoke.sh <model> 4000` checks `/v1/models` and a tool call on both
`/v1/chat/completions` and `/v1/messages`.

## Token handling

The gateway has one credential, the master key (`LITELLM_MASTER_KEY` in the gitignored
`deploy/compose/.env`). `profiles/lab.env` uses `LITELLM_MASTER_KEY` from the environment as
`ANTHROPIC_AUTH_TOKEN`; if it is not set, it reads that single line from `deploy/compose/.env`
(nothing else from that file is exported). Without a key the profile prints an error and applies
nothing. No key is stored in any tracked file; `profiles/direct.env` unsets it again. There is no
database, no virtual keys, and no provider keys.

## Models and aliases

`deploy/compose/litellm/config.yaml` defines the names Claude Code requests
(`ANTHROPIC_DEFAULT_*_MODEL`, set from `LAB_MODEL` in the profile):

| Name | Backend | Notes |
|---|---|---|
| `qwen3.6-35b-a3b` | `hosted_vllm/` on `host.docker.internal:8000` | default |
| `qwen3.8-27b` | same port | only one of the two is loaded at a time |
| `dummy-primary` | closed port 9 | fallback test tier, see below |

Costs are set to zero (local inference). `supported_endpoints` lists `/v1/messages`, so LiteLLM
forwards Anthropic requests natively to vLLM, which speaks that API; there is no format translation.
The `hosted_vllm/` provider is used instead of `openai/` on purpose (see count_tokens).

## count_tokens

Claude Code may call `POST /v1/messages/count_tokens`. With an `openai/` backend LiteLLM forwards
it to `/v1/responses/input_tokens`, which vLLM does not serve, so the client got `405`. With
`hosted_vllm/` LiteLLM answers itself with a local tokenizer estimate
(`{"input_tokens": 9, "litellm_count_source": "local_estimate"}`; vLLM's exact count for the same
text is 12). The estimate is close enough for Claude Code's context accounting and never fails.
Headless (`-p`) sessions with nonessential traffic disabled did not call it during testing.

`HEAD /api/hello` (a connectivity probe) returns `404` from LiteLLM; sessions run normally, so the
probe is ignored.

## Fallback

`router_settings.fallbacks: [{dummy-primary: [qwen3.6-35b-a3b]}]`. `dummy-primary` points at a
closed port, so the connection fails at once and the router retries on the local model:

- the response carries `x-litellm-attempted-fallbacks: 1` and `model: qwen3.6-35b-a3b`;
- the log shows an attempt against `model=dummy` followed by a `200`;
- the same holds for `/v1/chat/completions`, `/v1/messages` and a full Claude Code smoke run with
  `LAB_MODEL=dummy-primary`.

A real extra tier is YAML only: replace the `dummy-primary` entry with a real `model`, `api_base` and
`api_key: os.environ/<VAR>` (add the variable to `.env` and to the service environment), keep the
`fallbacks` line. The inverse case is not covered: when vLLM itself is down, requests for the local
model fail with a clear `500` (`Cannot connect to host ... :8000`) and the gateway stays healthy
(`/health/liveliness` 200).

## Image pin

`ghcr.io/berriai/litellm:v1.112.5@sha256:76cffb2f0a7f05588fb8327b081225e2f7aa5c6db98fa5efef5fb62f33efe022`,
checked 2026-12-13: signature verified with cosign, no published advisory affects this version.
Re-run the check with `make verify-images` (needs `cosign`, `brew install cosign`).
Update the digest only together with a new check.

## Memory

About 1.0 GiB resident when idle (Python and the proxy's dependencies), so the container limit is
1.5 GiB (`mem_limit: 1536m`); a 1 GiB limit was hit immediately. The whole compose stack stays near
4 GiB of the Docker VM's 8 GiB.

## Known limits

- Anthropic documents gateways to non-Claude models as unsupported. The lab path works for tool
  calls, but behaviour can change with a LiteLLM or Claude Code update; the smoke test is the guard.
- Adaptive `thinking` / `output_config.effort` from Claude Code is dropped by LiteLLM for these
  models (a warning is logged per request), so reasoning depends on the chat template defaults.
- Claude Code disables tool search behind a custom base URL; it is left off.
- Unknown model names make Claude Code print `unrecognized_model` and assume a large context
  window; the profile sets `CLAUDE_CODE_DISABLE_1M_CONTEXT=1` and a 8192-token output cap.
- Telemetry from the gateway itself is not wired yet.
