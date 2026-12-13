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
