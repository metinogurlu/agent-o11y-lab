# Claude Code profiles

Plain env files; nothing is written to `~/.claude/settings.json`. Load one per shell:

```sh
eval "$(aol profile lab)"                    # same as: set -a; source profiles/lab.env; set +a
set -a; source profiles/lab.env; set +a      # LiteLLM gateway (make up) -> local vLLM (serving/serve.sh <model>)
LAB_MODEL=qwen3.8-27b bash -c 'set -a; source profiles/lab.env; set +a; claude'

set -a; source profiles/direct.env; set +a   # back to the subscription login
eval "$(aol profile direct)"                 # same, via the CLI
aol profile status                           # lab | direct | unknown (host and port only, never the token)
```

`aol profile <name>` prints one line (`set -a; source <abs path>/profiles/<name>.env; set +a`), so the
gateway key is never printed to the terminal.

| Profile | Effect |
|---|---|
| `lab` | `ANTHROPIC_BASE_URL=http://localhost:4000` (the gateway; `LAB_BASE_URL=http://localhost:8000` goes straight to vLLM), `ANTHROPIC_AUTH_TOKEN=$LITELLM_MASTER_KEY` (from the environment or `deploy/compose/.env`, never stored in the repo), `ANTHROPIC_DEFAULT_{OPUS,SONNET,HAIKU}_MODEL=$LAB_MODEL` (default `qwen3.6-35b-a3b`), `CLAUDE_CODE_ATTRIBUTION_HEADER=0`, `CLAUDE_CODE_MAX_OUTPUT_TOKENS=8192`, `CLAUDE_CODE_DISABLE_1M_CONTEXT=1`, `CLAUDE_CODE_EFFORT_LEVEL=medium`, `CLAUDE_CODE_PROPAGATE_TRACEPARENT=1` (LiteLLM spans join Claude Code's trace), `ANTHROPIC_CUSTOM_HEADERS="X-Variant-Id: $VARIANT_ID"` |
| `direct` | unsets all of the above (and `LITELLM_MASTER_KEY`), so Claude Code uses the subscription login |

The gateway key must never reach the `direct` profile: always source `direct.env` (or open a new
shell) when switching back. `tests/test_profiles.py` checks this.

Both profiles also turn Claude Code telemetry on (OTLP to the local Collector). They differ only in
the `profile=` resource attribute. Set `VARIANT_ID` first (`eval "$(aol variant env variants/<name>.yaml)"`)
to tag signals; content logging stays off. See `docs/telemetry.md`.
