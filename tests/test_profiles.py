"""Profiles: lab sets the ANTHROPIC_* env, direct clears it again."""

import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
VARS = [
    "ANTHROPIC_BASE_URL",
    "ANTHROPIC_AUTH_TOKEN",
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_DEFAULT_OPUS_MODEL",
    "ANTHROPIC_DEFAULT_SONNET_MODEL",
    "ANTHROPIC_DEFAULT_HAIKU_MODEL",
    "CLAUDE_CODE_ATTRIBUTION_HEADER",
    "CLAUDE_CODE_MAX_OUTPUT_TOKENS",
    "CLAUDE_CODE_DISABLE_1M_CONTEXT",
    "CLAUDE_CODE_EFFORT_LEVEL",
    "CLAUDE_CODE_PROPAGATE_TRACEPARENT",
    "ANTHROPIC_CUSTOM_HEADERS",
]
LAB_ONLY = VARS
CONTENT_FLAGS = [
    "OTEL_LOG_USER_PROMPTS",
    "OTEL_LOG_ASSISTANT_RESPONSES",
    "OTEL_LOG_TOOL_DETAILS",
    "OTEL_LOG_TOOL_CONTENT",
    "OTEL_LOG_RAW_API_BODIES",
]
TELEMETRY = [
    "CLAUDE_CODE_ENABLE_TELEMETRY",
    "OTEL_METRICS_EXPORTER",
    "OTEL_LOGS_EXPORTER",
    "OTEL_EXPORTER_OTLP_PROTOCOL",
    "OTEL_EXPORTER_OTLP_ENDPOINT",
    "OTEL_EXPORTER_OTLP_METRICS_TEMPORALITY_PREFERENCE",
    "OTEL_METRIC_EXPORT_INTERVAL",
    "CLAUDE_CODE_ENHANCED_TELEMETRY_BETA",
    "OTEL_TRACES_EXPORTER",
    "OTEL_RESOURCE_ATTRIBUTES",
    *CONTENT_FLAGS,
]


def _env_after(
    script: str, env: dict[str, str] | None = None, names: list[str] = VARS
) -> dict[str, str]:
    """Run bash `script`, then print the named vars as NAME=value lines."""
    dump = "; ".join(f'echo "{v}=${{{v}-<unset>}}"' for v in names)
    out = subprocess.run(
        ["bash", "-c", f"cd {ROOT}; {script}; {dump}"],
        env={"PATH": "/usr/bin:/bin", **(env or {})},
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return dict(line.split("=", 1) for line in out.splitlines())


KEY = {"LITELLM_MASTER_KEY": "sk-test-key"}


def test_lab_defaults():
    got = _env_after("set -a; source profiles/lab.env; set +a", KEY)
    assert got["ANTHROPIC_BASE_URL"] == "http://localhost:4000"
    assert got["ANTHROPIC_AUTH_TOKEN"] == "sk-test-key"
    assert got["ANTHROPIC_API_KEY"] == "<unset>"
    for tier in ("OPUS", "SONNET", "HAIKU"):
        assert got[f"ANTHROPIC_DEFAULT_{tier}_MODEL"] == "qwen3.6-35b-a3b"


def test_lab_model_selectable():
    got = _env_after("set -a; source profiles/lab.env; set +a", {**KEY, "LAB_MODEL": "qwen3.8-27b"})
    assert got["ANTHROPIC_DEFAULT_SONNET_MODEL"] == "qwen3.8-27b"


def test_lab_base_url_override():
    got = _env_after(LAB, {**KEY, "LAB_BASE_URL": "http://localhost:8000"})
    assert got["ANTHROPIC_BASE_URL"] == "http://localhost:8000"


def test_lab_reads_only_the_key_from_env_file(tmp_path):
    envfile = tmp_path / ".env"
    envfile.write_text("CLICKHOUSE_PASSWORD=hunter2\nLITELLM_MASTER_KEY=sk-from-file\n")
    got = _env_after(
        LAB, {"LITELLM_ENV_FILE": str(envfile)}, ["ANTHROPIC_AUTH_TOKEN", "CLICKHOUSE_PASSWORD"]
    )
    assert got == {"ANTHROPIC_AUTH_TOKEN": "sk-from-file", "CLICKHOUSE_PASSWORD": "<unset>"}


def test_lab_without_key_fails_and_applies_nothing(tmp_path):
    got = _env_after(
        f"{LAB} || true", {"LITELLM_ENV_FILE": str(tmp_path / "missing")}, ["ANTHROPIC_BASE_URL"]
    )
    assert got == {"ANTHROPIC_BASE_URL": "<unset>"}


def test_profile_has_no_literal_secret():
    text = (ROOT / "profiles" / "lab.env").read_text()
    assert "sk-" not in text
    assert 'ANTHROPIC_AUTH_TOKEN="$LITELLM_MASTER_KEY"' in text


def test_direct_after_lab_clears_everything():
    got = _env_after(
        "set -a; source profiles/lab.env; set +a; set -a; source profiles/direct.env; set +a",
        KEY,
        [*VARS, "LITELLM_MASTER_KEY"],
    )
    assert got == {v: "<unset>" for v in [*VARS, "LITELLM_MASTER_KEY"]}


LAB = "set -a; source profiles/lab.env; set +a"
DIRECT = "set -a; source profiles/direct.env; set +a"


def test_lab_claude_code_vars():
    got = _env_after(LAB, KEY)
    assert got["CLAUDE_CODE_ATTRIBUTION_HEADER"] == "0"
    assert got["CLAUDE_CODE_MAX_OUTPUT_TOKENS"] == "8192"
    assert got["CLAUDE_CODE_DISABLE_1M_CONTEXT"] == "1"
    assert got["CLAUDE_CODE_EFFORT_LEVEL"] == "medium"


@pytest.mark.parametrize(("script", "profile"), [(LAB, "lab"), (DIRECT, "direct")])
def test_telemetry_on_in_both_profiles(script, profile):
    got = _env_after(script, KEY, names=TELEMETRY)
    assert got["CLAUDE_CODE_ENABLE_TELEMETRY"] == "1"
    assert got["OTEL_METRICS_EXPORTER"] == got["OTEL_LOGS_EXPORTER"] == "otlp"
    assert got["OTEL_EXPORTER_OTLP_PROTOCOL"] == "grpc"
    assert got["OTEL_EXPORTER_OTLP_ENDPOINT"] == "http://localhost:4317"
    assert got["OTEL_EXPORTER_OTLP_METRICS_TEMPORALITY_PREFERENCE"] == "delta"
    assert got["OTEL_METRIC_EXPORT_INTERVAL"] == "10000"
    assert got["CLAUDE_CODE_ENHANCED_TELEMETRY_BETA"] == "1"
    assert got["OTEL_TRACES_EXPORTER"] == "otlp"
    assert got["OTEL_RESOURCE_ATTRIBUTES"] == f"variant.id=unset,profile={profile}"


def test_variant_id_flows_into_resource_attributes():
    got = _env_after(LAB, {**KEY, "VARIANT_ID": "abc123"}, ["OTEL_RESOURCE_ATTRIBUTES"])
    assert got["OTEL_RESOURCE_ATTRIBUTES"] == "variant.id=abc123,profile=lab"


@pytest.mark.parametrize("script", [LAB, DIRECT])
def test_content_flags_off_even_if_inherited(script):
    inherited = {**KEY, **{f: "1" for f in CONTENT_FLAGS}}
    got = _env_after(script, inherited, CONTENT_FLAGS)
    assert got == {f: "<unset>" for f in CONTENT_FLAGS}


def test_direct_after_lab_switches_profile_attribute_and_keeps_telemetry():
    got = _env_after(f"{LAB}; {DIRECT}", KEY, names=[*VARS, *TELEMETRY])
    assert got["OTEL_RESOURCE_ATTRIBUTES"] == "variant.id=unset,profile=direct"
    assert got["CLAUDE_CODE_ENABLE_TELEMETRY"] == "1"
    assert all(got[v] == "<unset>" for v in VARS)


def test_lab_propagates_traceparent_and_variant_header():
    got = _env_after(LAB, {**KEY, "VARIANT_ID": "abc123"})
    assert got["CLAUDE_CODE_PROPAGATE_TRACEPARENT"] == "1"
    assert got["ANTHROPIC_CUSTOM_HEADERS"] == "X-Variant-Id: abc123"
