"""`aol` command-line entry point; subcommands are added per module."""

import json
from pathlib import Path

import click

from agent_o11y_lab import __version__
from agent_o11y_lab.bench import format_table, run_bench
from agent_o11y_lab.serving import list_models, load_manifest, vllm_argv
from agent_o11y_lab.variants import load_spec, resource_attributes, variant_id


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


@main.group()
def bench() -> None:
    """Benchmarks."""


@bench.command("serve")
@click.option("--base-url", default="http://127.0.0.1:8000", show_default=True)
@click.option("--model", help="Served model name (default: the first one the server lists).")
@click.option("--runs", default=5, show_default=True, type=click.IntRange(min=1))
@click.option("--prompt-tokens", default=24000, show_default=True)
@click.option("--max-tokens", default=256, show_default=True, type=click.IntRange(min=2))
@click.option("--json", "as_json", is_flag=True, help="Print settings, samples and summaries.")
def bench_serve(
    base_url: str,
    model: str | None,
    runs: int,
    prompt_tokens: int,
    max_tokens: int,
    as_json: bool,
) -> None:
    """Measure TTFT, prefill and decode tok/s, cold and warm, on a running server."""
    result = run_bench(
        base_url.rstrip("/"),
        model,
        runs,
        prompt_tokens,
        max_tokens,
        log=lambda line: click.echo(line, err=True),
    )
    click.echo(json.dumps(result, indent=2) if as_json else format_table(result))


@main.group()
def variant() -> None:
    """Variant specs (variants/*.yaml)."""


@variant.command("id")
@click.argument("spec_file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
def variant_id_cmd(spec_file: Path) -> None:
    """Print the short stable id of a variant spec."""
    click.echo(variant_id(load_spec(spec_file)))


@variant.command("env")
@click.argument("spec_file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
def variant_env_cmd(spec_file: Path) -> None:
    """Print shell exports: VARIANT_ID and the matching resource attributes."""
    spec = load_spec(spec_file)
    click.echo(f"export VARIANT_ID={variant_id(spec)}")
    click.echo(f'export OTEL_RESOURCE_ATTRIBUTES="{resource_attributes(spec)}"')
