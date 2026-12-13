"""`aol` command-line entry point; subcommands are added per module."""

import click

from agent_o11y_lab import __version__


@click.group()
@click.version_option(__version__, prog_name="aol")
def main() -> None:
    """agent-o11y-lab tooling: profiles, variants, evals."""
