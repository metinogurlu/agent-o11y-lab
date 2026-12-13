#!/usr/bin/env bash
# Asserts that private/local paths are git-ignored and that templates are not.
# Exits non-zero on the first violation.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

must_ignore=(
  .local/BRIEF.md
  CLAUDE.md
  CLAUDE.local.md
  .claude/settings.json
  data/trace.jsonl
  runs/job/result.json
  .env
  deploy/compose/.env
  deploy/compose/.env.local
)
must_track=(
  deploy/compose/.env.example
)

fail=0
for p in "${must_ignore[@]}"; do
  if ! git check-ignore -q --no-index "$p"; then
    echo "NOT IGNORED (should be): $p" >&2; fail=1
  fi
done
for p in "${must_track[@]}"; do
  if git check-ignore -q --no-index "$p"; then
    echo "IGNORED (should be tracked): $p" >&2; fail=1
  fi
done
[ "$fail" -eq 0 ] && echo "ignore rules OK"
exit "$fail"
