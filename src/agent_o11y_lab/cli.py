"""`aol` command-line entry point; subcommands are added per module."""

import click

from agent_o11y_lab import __version__
from agent_o11y_lab.serving import list_models, load_manifest, vllm_argv


@click.group()
@click.version_option(__version__, prog_name="aol")
def main() -> None:
    """agent-o11y-lab tooling: profiles, variants, evals."""


@main.command("serve-cmd")
@click.argument("model", type=click.Choice(list_models()))
@click.option("--model-path", help="Local model dir (default: the HF repo id).")
@click.option("--port", default=8000, show_default=True)
@click.option("--field", "field_name", help="Print one manifest field instead of the command.")
def serve_cmd(model: str, model_path: str | None, port: int, field_name: str | None) -> None:
    """Print the `vllm serve` arguments for a model manifest (one per line)."""
    m = load_manifest(model)
    if field_name:
        click.echo(getattr(m, field_name))
        return
    for arg in vllm_argv(m, model_path or m.hf_repo, port=port):
        click.echo(arg)
