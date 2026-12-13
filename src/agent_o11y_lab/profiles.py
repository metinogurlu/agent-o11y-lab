"""Claude Code profiles (profiles/*.env): apply one, detect the active one."""

import shlex
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import urlparse

PROFILES = ("lab", "direct")
PROFILES_DIR = Path(__file__).resolve().parents[2] / "profiles"
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


def apply_code(name: str, profiles_dir: Path = PROFILES_DIR) -> str:
    """Shell code that loads profiles/<name>.env; eval it in the current shell.

    The code only names the file, so the gateway token (read by lab.env from the environment or
    deploy/compose/.env) never passes through the terminal output.
    """
    path = profiles_dir / f"{name}.env"
    if name not in PROFILES or not path.is_file():
        raise FileNotFoundError(f"no such profile: {name}")
    return f"set -a; source {shlex.quote(str(path))}; set +a"


def _resource_attr(env: Mapping[str, str], key: str) -> str | None:
    for pair in env.get("OTEL_RESOURCE_ATTRIBUTES", "").split(","):
        k, _, v = pair.partition("=")
        if k.strip() == key and v.strip():
            return v.strip()
    return None


def status(env: Mapping[str, str]) -> dict[str, str]:
    """Which profile the environment looks like. Never includes a credential value."""
    base = env.get("ANTHROPIC_BASE_URL", "")
    parsed = urlparse(base) if base else None
    host = parsed.hostname if parsed and parsed.hostname else ""
    if host in LOCAL_HOSTS:
        profile = "lab"
    elif (
        not base
        and not env.get("ANTHROPIC_AUTH_TOKEN")
        and _resource_attr(env, "profile") == "direct"
    ):
        profile = "direct"
    else:
        profile = "unknown"
    out = {"profile": profile, "base_url_host": host or "(unset)"}
    if parsed and parsed.port:
        out["base_url_port"] = str(parsed.port)
    out["auth_token"] = "set" if env.get("ANTHROPIC_AUTH_TOKEN") else "unset"
    out["otel_profile_attr"] = _resource_attr(env, "profile") or "(unset)"
    out["variant_id"] = _resource_attr(env, "variant.id") or "(unset)"
    return out
