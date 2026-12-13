# LiteLLM gateway

The `lab` profile sends Claude Code to a [LiteLLM](https://github.com/BerriAI/litellm) proxy on
`127.0.0.1:4000`, which forwards to the local vLLM server on the host (`:8000`). The gateway is the
one place where model routing, fallbacks and request-level telemetry live.

```
claude -> localhost:4000 (LiteLLM, Docker) -> host.docker.internal:8000 (vLLM, host)
```

## Start

```sh
cp deploy/compose/.env.example deploy/compose/.env   # set LITELLM_MASTER_KEY (and the other secrets)
make up                                              # telemetry stack + gateway; waits until healthy
serving/serve.sh qwen3.6-35b-a3b                     # model server (host); one model at a time
eval "$(uv run aol profile lab)"                     # or: set -a; source profiles/lab.env; set +a; then: claude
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
- LiteLLM does not forward `traceparent` to vLLM, so a vLLM span is not in the Claude Code trace
  (see [Trace continuity](#trace-continuity)).

## Switching profiles

```sh
eval "$(uv run aol profile lab)"      # prints: set -a; source <repo>/profiles/lab.env; set +a
eval "$(uv run aol profile direct)"   # unsets everything lab sets, back to the subscription login
uv run aol profile status             # lab | direct | unknown, base URL host, token set/unset
```

The printed code only names the profile file, so the gateway key never appears in the terminal
(`lab.env` reads it from the environment or `deploy/compose/.env`). `status` decides `lab` when
`ANTHROPIC_BASE_URL` points at localhost, `direct` when it is unset, no token is set and the
`profile=direct` resource attribute is present, else `unknown`. It prints the host and port, never
the token. Works in bash and zsh.

## Telemetry

LiteLLM exports spans and metrics over OTLP/HTTP to the Collector (`callbacks: ["otel"]`, env
`OTEL_EXPORTER=otlp_http`, `OTEL_ENDPOINT=http://otel-collector:4318`, `OTEL_SERVICE_NAME=litellm`,
`LITELLM_OTEL_INTEGRATION_ENABLE_METRICS=true`). Everything lands in the same ClickHouse tables as
Claude Code's signals with `ServiceName = 'litellm'`.

### Trace continuity

The lab profile sets `CLAUDE_CODE_PROPAGATE_TRACEPARENT=1`. Claude Code then sends a W3C
`traceparent` on each API request and LiteLLM makes it the parent of its own spans. Result of
`scripts/telemetry-lab.sh` through the gateway (one trace id):

```
claude_code.interaction
 |- claude_code.llm_request            (one per model call)
 |   `- litellm: Received Proxy Server Request
 |       `- litellm_request            (model group, tokens, cost; also auth / proxy_pre_call / self)
 `- claude_code.tool -> .blocked_on_user, .execution
```

Query: `deploy/compose/clickhouse/queries/05-gateway.sql` (run by `scripts/verify-session.sh`).

vLLM is not in that trace. With `SERVE_OTLP=1 serving/serve.sh <model>` vLLM exports an
`llm_request` span (queue, prefill, decode times, token counts, no prompt text) and honours an inbound
`traceparent` (a direct request to `:8000` with a `traceparent` header produced a span with that
trace id and parent). LiteLLM does not forward `traceparent` to the model server: the vLLM span
starts a new trace. `general_settings.forward_client_headers_to_llm_api: true` did not change this
(it forwards `x-*` headers only) and was reverted. Joining vLLM spans to a request is therefore
by time only. A gateway-side workaround (a custom callback adding the header) was not attempted.

### Session and variant ids

| Where | What |
|---|---|
| Header `X-Claude-Code-Session-Id` | sent by Claude Code on every request |
| Header `X-Variant-Id` | set by `profiles/lab.env` through `ANTHROPIC_CUSTOM_HEADERS` (`OTEL_RESOURCE_ATTRIBUTES` are not sent as headers) |
| LiteLLM span attr `metadata.requester_custom_headers` | the request's `x-*` headers as a map string |
| LiteLLM span attr `session.id`, `variant.id` | lifted by the Collector (`transform/litellm`) from the request metadata / header map |
| LiteLLM metric attr `session.id` | same, from the request metadata (no `variant.id`; join through the session) |

Join keys that work: `TraceId` (Claude Code span <-> LiteLLM spans), `session.id` (all Claude Code
signals <-> LiteLLM spans and metrics), `variant.id` (spans). LiteLLM metrics carry no `TraceId`.

### Privacy check

`litellm_settings.turn_off_message_logging: true` keeps prompt and response text out of every
callback. Claude Code's request metadata also holds a device id and an account uuid; LiteLLM copies
that JSON into span/metric attributes, so the Collector extracts the session id and then deletes
`metadata.requester_metadata` and `metadata.user_api_key_end_user_id`. Checks (ClickHouse):

```sql
-- a unique marker sent in a prompt through the gateway must not appear in any litellm/vllm span
SELECT count() FROM otel.otel_traces WHERE ServiceName IN ('litellm','vllm')
  AND position(toString(SpanAttributes), 'SECRETPROMPT') > 0;           -- 0
-- no device/account ids after the transform
SELECT count() FROM otel.otel_traces WHERE ServiceName = 'litellm'
  AND position(toString(SpanAttributes), 'device_id') > 0;               -- 0 (spans and metrics)
```

The master key is not in any span attribute either (header map holds `x-*` headers only; the
`authorization` header is not captured). Spans had no `gen_ai.input.messages` /
`gen_ai.output.messages` attributes and no span events. Rows written before the transform was added
were deleted from the local store.

### Cost and metrics

- Spans: `litellm_request` has `gen_ai.cost.total_cost` (and `input_cost`, `output_cost`),
  `gen_ai.usage.input_tokens|output_tokens|total_tokens`, `litellm.model_group`. The local tier is
  priced 0 in `litellm/config.yaml`, so cost is `0` (checked: the attribute exists with value 0).
  Per session: the second query of `05-gateway.sql`.
- Metrics (`otel_metrics_histogram`, cumulative): `gen_ai.client.token.usage` (`gen_ai.token.type`
  input/output), `gen_ai.client.operation.duration`, `gen_ai.client.response.duration`,
  `gen_ai.server.time_to_first_token`, `gen_ai.server.time_per_output_token`. No cost metric is
  exported (`gen_ai.usage.cost` did not appear), and each request is its own series because
  per-request attributes are labels: take `max` per series, then `sum` (see the third query).
  Token totals from metrics and spans agree.
- Source of truth (D9): LiteLLM's cost is the cost for non-Anthropic models. Claude Code's
  `claude_code.cost.usage` is an estimate at Anthropic list prices and is not a bill for the lab
  models. When a priced hosted tier is added, set its prices (or let LiteLLM use its price map)
  and the same attribute carries them.

### Errors and fallbacks

Each upstream attempt is one `litellm_request` span; failed attempts have `StatusCode = Error` and the
exception text in `StatusMessage`. LiteLLM exports no fallback attribute. A fallback is a trace with
an Error `litellm_request` for the primary model group and an Ok one for the fallback group (verified
with `dummy-primary`). With vLLM down, requests for the local model produce Error spans and no Ok
span (no fallback). The Gateway dashboard (`aol-gateway`, `docs/img/gateway.png`) shows requests per
minute, p50/p95 latency, error rate, fallbacks, tokens, cost, cost per session and recent requests.
