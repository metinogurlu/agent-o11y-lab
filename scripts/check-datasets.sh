#!/usr/bin/env bash
# Fails if a published dataset version (evals/datasets/<name>@<version>) changed.
# Also compares with the manifests on $DATASETS_BASE_REF (default: main, if it exists).
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
base="${DATASETS_BASE_REF:-main}"
git rev-parse --verify -q "$base^{commit}" >/dev/null || base=""
exec uv run --locked aol dataset check ${base:+--base-ref "$base"}
