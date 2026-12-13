# Claude Code profiles

Plain env files; nothing is written to `~/.claude/settings.json`. Load one per shell:

```sh
set -a; source profiles/lab.env; set +a      # local vLLM (start it first: serving/serve.sh <model>)
LAB_MODEL=qwen3.8-27b bash -c 'set -a; source profiles/lab.env; set +a; claude'

set -a; source profiles/direct.env; set +a   # back to the subscription login
```

| Profile | Effect |
|---|---|
| `lab` | `ANTHROPIC_BASE_URL=http://localhost:8000`, dummy `ANTHROPIC_AUTH_TOKEN` / `ANTHROPIC_API_KEY`, `ANTHROPIC_DEFAULT_{OPUS,SONNET,HAIKU}_MODEL=$LAB_MODEL` (default `qwen3.6-35b-a3b`), `CLAUDE_CODE_ATTRIBUTION_HEADER=0`, `CLAUDE_CODE_MAX_OUTPUT_TOKENS=8192`, `CLAUDE_CODE_DISABLE_1M_CONTEXT=1`, `CLAUDE_CODE_EFFORT_LEVEL=medium` |
| `direct` | unsets all of the above, so Claude Code uses the subscription login |

The dummy key must never reach the `direct` profile: always source `direct.env` (or open a new
shell) when switching back. `tests/test_profiles.py` checks this.

Both profiles also turn Claude Code telemetry on (OTLP to the local Collector). They differ only in
the `profile=` resource attribute. Set `VARIANT_ID` first (`eval "$(aol variant env variants/<name>.yaml)"`)
to tag signals; content logging stays off. See `docs/telemetry.md`.
