#!/usr/bin/env bash
# Usage: scripts/verify-images.sh  -- cosign-verify the signed, digest-pinned LiteLLM image.
# The digest is read from the compose file, so the check follows the pin.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"

command -v cosign >/dev/null ||
  { echo "cosign not found: install it (brew install cosign) to verify image signatures" >&2; exit 1; }

image="$(sed -n 's/^ *image: *\(ghcr.io\/berriai\/litellm:[^ ]*@sha256:[0-9a-f]*\) *$/\1/p' "$root/deploy/compose/docker-compose.yml")"
[ -n "$image" ] || { echo "no digest-pinned litellm image in docker-compose.yml" >&2; exit 1; }
ref="${image%%:*}@${image##*@}"

echo "== cosign verify $ref"
cosign verify \
  --certificate-identity "https://github.com/BerriAI/project-releaser/.github/workflows/release.yml@refs/heads/main" \
  --certificate-oidc-issuer "https://token.actions.githubusercontent.com" \
  "$ref" >/dev/null
echo "signature OK: $image"
