"""Profiles: lab sets the ANTHROPIC_* env, direct clears it again."""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VARS = [
    "ANTHROPIC_BASE_URL",
    "ANTHROPIC_AUTH_TOKEN",
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_DEFAULT_OPUS_MODEL",
    "ANTHROPIC_DEFAULT_SONNET_MODEL",
    "ANTHROPIC_DEFAULT_HAIKU_MODEL",
]


def _env_after(script: str, env: dict[str, str] | None = None) -> dict[str, str]:
    """Run bash `script`, then print the ANTHROPIC_* vars as NAME=value lines."""
    dump = "; ".join(f'echo "{v}=${{{v}-<unset>}}"' for v in VARS)
    out = subprocess.run(
        ["bash", "-c", f"cd {ROOT}; {script}; {dump}"],
        env={"PATH": "/usr/bin:/bin", **(env or {})},
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return dict(line.split("=", 1) for line in out.splitlines())


def test_lab_defaults():
    got = _env_after("set -a; source profiles/lab.env; set +a")
    assert got["ANTHROPIC_BASE_URL"] == "http://localhost:8000"
    assert got["ANTHROPIC_AUTH_TOKEN"] == "dummy"
    for tier in ("OPUS", "SONNET", "HAIKU"):
        assert got[f"ANTHROPIC_DEFAULT_{tier}_MODEL"] == "qwen3.6-35b-a3b"


def test_lab_model_selectable():
    got = _env_after("set -a; source profiles/lab.env; set +a", {"LAB_MODEL": "qwen3.8-27b"})
    assert got["ANTHROPIC_DEFAULT_SONNET_MODEL"] == "qwen3.8-27b"


def test_direct_after_lab_clears_everything():
    got = _env_after(
        "set -a; source profiles/lab.env; set +a; set -a; source profiles/direct.env; set +a"
    )
    assert got == {v: "<unset>" for v in VARS}
