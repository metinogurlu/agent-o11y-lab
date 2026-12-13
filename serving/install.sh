#!/usr/bin/env bash
# Installs pinned vllm + vllm-metal release wheels into a uv venv (sha256-verified, idempotent).
# Mirrors upstream install.sh v0.35.0 steps, but pinned instead of curl|bash from main.
set -euo pipefail

VERSION="0.35.0"
VENV="${VLLM_METAL_VENV:-$HOME/.venv-vllm-metal}"
CACHE="${VLLM_METAL_WHEEL_CACHE:-${XDG_CACHE_HOME:-$HOME/.cache}/agent-o11y-lab/wheels}"

CORE_URL="https://github.com/vllm-project/vllm/releases/download/v${VERSION}/vllm-${VERSION}%2Bcpu-cp38-abi3-macosx_11_0_arm64.whl"
METAL_URL="https://github.com/vllm-project/vllm-metal/releases/download/v${VERSION}/vllm_metal-${VERSION}-cp312-cp312-macosx_15_0_arm64.whl"
# Env overrides exist only so the checksum-failure path can be tested.
CORE_SHA="${VLLM_CORE_SHA256:-31e7b8ca7809374be4040c48911f433a8e8a1a27909e7f96231585a0388653c7}"
METAL_SHA="${VLLM_METAL_SHA256:-71ae9c25f49e533e223bd4e1a7abababe79c968ec80389b7acd899ea66e352dc}"

die() { echo "error: $*" >&2; exit 1; }

# Preflight: macOS >= 15, arm64, uv.
[[ "$(uname -s)" == "Darwin" ]] || die "macOS required"
[[ "$(uname -m)" == "arm64" ]] || die "Apple Silicon (arm64) required"
(( $(sw_vers -productVersion | cut -d. -f1) >= 15 )) || die "macOS >= 15 required"
command -v uv >/dev/null || die "uv not found (https://docs.astral.sh/uv/)"

# Idempotent: skip when both pinned versions are already installed.
if [[ -x "$VENV/bin/python" ]]; then
  have="$("$VENV/bin/python" - <<'PY' 2>/dev/null || true
from importlib.metadata import version
print(version("vllm"), version("vllm-metal"))
PY
)"
  # vllm reports a local version suffix (e.g. 0.35.0+cpu).
  if [[ "$have" == "${VERSION}"*" ${VERSION}" ]]; then
    echo "vllm and vllm-metal ${VERSION} already installed in $VENV (nothing to do)"
    exit 0
  fi
fi

# Download (if not cached) and verify one wheel; prints its path.
fetch() {
  local url="$1" sha="$2" name file
  name="$(basename "${url//%2B/+}")"
  file="$CACHE/$name"
  mkdir -p "$CACHE"
  if [[ ! -f "$file" ]]; then
    curl -fL --proto '=https' --tlsv1.2 -o "$file.part" "$url" >&2 || die "download failed: $url"
    mv "$file.part" "$file"
  fi
  echo "$sha  $file" | shasum -a 256 -c - >&2 || { rm -f "$file"; die "checksum mismatch for $name"; }
  echo "$file"
}

core_whl="$(fetch "$CORE_URL" "$CORE_SHA")"
metal_whl="$(fetch "$METAL_URL" "$METAL_SHA")"

uv venv --python 3.12 --allow-existing "$VENV"
export VIRTUAL_ENV="$VENV"
uv pip install "$core_whl"
uv pip install "$metal_whl"
# Torch requirements ship inside the vllm-metal wheel.
req="$("$VENV/bin/python" -c 'import importlib.resources as r; print(r.files("vllm_metal") / "requirements-torch.txt")' 2>/dev/null || true)"
[[ -f "$req" ]] || req="$(find "$VENV/lib" -name requirements-torch.txt -path '*vllm_metal*' | head -1)"
[[ -f "$req" ]] || die "requirements-torch.txt not found in vllm_metal"
uv pip install -r "$req"

echo "installed vllm ${VERSION} + vllm-metal ${VERSION} into $VENV"
cat <<NOTE
note: if a model fails to load for lack of GPU memory, raise the wired limit manually
(resets on reboot; this script never runs sudo):
  sudo sysctl iogpu.wired_limit_mb=40960
NOTE
