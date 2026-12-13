# Variant spec v0

A variant is everything that defines the system under test. One YAML file per variant;
`variant.id` is a short hash of the normalised spec (`aol variant id <file>`), so any change to a
field gives a new id and comments, whitespace and key order do not.

| Field | Meaning |
|---|---|
| `schema` | Spec version, currently `0`. |
| `name` | Human label. Part of the hash. |
| `agent.name`, `agent.version` | Agent under test, e.g. `claude-code`, `2.1.332`. |
| `model.name`, `model.quant`, `model.source` | Model, quantisation (`none` for hosted), where it comes from (`local` or `anthropic`). |
| `serving.stack`, `serving.flags` | Inference stack and the flags that matter (`hosted` and `{}` for Anthropic). |
| `gateway.route` | Request path: `direct` (no gateway) or the gateway route name. |
| `config.profile` | Claude Code profile (`lab` or `direct`). |
| `config.inputs` | Free-form map of other inputs that change behaviour (system-prompt hash, effort level, ...). |

Normalisation: parse YAML, dump as canonical JSON (sorted keys, no whitespace), sha256, first 10 hex.
`aol variant env <file>` prints `export VARIANT_ID=<id>` and the `OTEL_RESOURCE_ATTRIBUTES` string.
