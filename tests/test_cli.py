"""Smoke tests for the `aol` CLI entry point."""

from click.testing import CliRunner

from agent_o11y_lab import __version__
from agent_o11y_lab.cli import main


def test_version() -> None:
    result = CliRunner().invoke(main, ["--version"])
    assert result.exit_code == 0
    assert __version__ in result.output


def test_help_lists_tool_name() -> None:
    result = CliRunner().invoke(main, ["--help"])
    assert result.exit_code == 0
    assert "agent-o11y-lab" in result.output


def test_profile_prints_source_line_for_each_profile() -> None:
    for name in ("lab", "direct"):
        result = CliRunner().invoke(main, ["profile", name])
        assert result.exit_code == 0
        line = result.output.strip()
        assert line.startswith("set -a; source ") and line.endswith("; set +a")
        assert f"profiles/{name}.env" in line


def test_profile_unknown_name_fails() -> None:
    assert CliRunner().invoke(main, ["profile", "nope"]).exit_code != 0


def test_profile_eval_applies_and_never_prints_token(tmp_path) -> None:
    import subprocess

    envfile = tmp_path / ".env"
    envfile.write_text("LITELLM_MASTER_KEY=sk-secret-value\n")
    root = __import__("pathlib").Path(__file__).resolve().parent.parent
    code = CliRunner().invoke(main, ["profile", "lab"]).output.strip()
    assert "sk-secret-value" not in code
    out = subprocess.run(
        ["bash", "-c", f'eval "{code}"; echo "$ANTHROPIC_BASE_URL"'],
        env={"PATH": "/usr/bin:/bin", "LITELLM_ENV_FILE": str(envfile)},
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert out.strip() == "http://localhost:4000"


def test_profile_status_lab_hides_token() -> None:
    env = {
        "ANTHROPIC_BASE_URL": "http://localhost:4000",
        "ANTHROPIC_AUTH_TOKEN": "sk-secret-value",
        "OTEL_RESOURCE_ATTRIBUTES": "variant.id=abc,profile=lab",
    }
    result = CliRunner().invoke(main, ["profile", "status"], env=env)
    assert "profile: lab" in result.output
    assert "base_url_host: localhost" in result.output
    assert "variant_id: abc" in result.output
    assert "sk-secret-value" not in result.output


def test_profile_status_direct_and_unknown() -> None:
    from agent_o11y_lab.profiles import status

    assert status({"OTEL_RESOURCE_ATTRIBUTES": "profile=direct"})["profile"] == "direct"
    assert status({})["profile"] == "unknown"
    assert status({"ANTHROPIC_BASE_URL": "https://api.example.com"})["profile"] == "unknown"
