# agent-o11y-lab

A model-agnostic lab for running coding agents (Claude Code and others) against any model — hosted Claude, a local open-weight model served by vLLM on Apple Silicon, or hosted open-weight models — and observing every session end to end. Client-side agent telemetry, gateway spans (LiteLLM) and inference-server metrics (vLLM) flow through one OpenTelemetry Collector into ClickHouse, where they are joined with eval outcomes (Harbor/Terminal-Bench tasks and a calibrated LLM judge). The goal is to answer questions like *"why was step 14 of this session slow, and did the task fail because of it?"* and to compare agent/model/serving variants with confidence intervals.

> **Status: work in progress.** The repository is being built module by module; expect empty directories and missing pieces.

## Quickstart

`cp deploy/compose/.env.example deploy/compose/.env`, set the passwords, then `make up` (telemetry stack and LiteLLM gateway; see [docs/telemetry.md](docs/telemetry.md) and [docs/gateway.md](docs/gateway.md)). Evals: [docs/evals.md](docs/evals.md).

## License

[Apache-2.0](LICENSE)
