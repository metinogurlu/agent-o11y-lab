"""`aol` command-line entry point; subcommands are added per module."""

import json
import os
from pathlib import Path

import click

from agent_o11y_lab import __version__
from agent_o11y_lab.bench import format_table, run_bench
from agent_o11y_lab.datasets import check as check_datasets
from agent_o11y_lab.evalreport import build_report
from agent_o11y_lab.evals import start_run
from agent_o11y_lab.evalstore import ClickHouse, fetch_results, ingest
from agent_o11y_lab.profiles import PROFILES, apply_code, status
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


@main.group(invoke_without_command=True)
@click.pass_context
def profile(ctx: click.Context) -> None:
    """Claude Code profiles. Switch with: eval "$(aol profile lab)"."""
    if ctx.invoked_subcommand is None:
        click.echo(ctx.get_help())


def _apply_command(name: str) -> None:
    @profile.command(name, help=f"Print shell code that applies the {name} profile (eval it).")
    def _cmd() -> None:
        try:
            click.echo(apply_code(name))
        except FileNotFoundError as e:
            raise click.ClickException(str(e)) from e

    _cmd.__name__ = f"profile_{name}"


for _name in PROFILES:
    _apply_command(_name)


@profile.command("status")
def profile_status() -> None:
    """Report which profile the current environment looks like (never prints the token)."""
    for key, value in status(os.environ).items():
        click.echo(f"{key}: {value}")


@main.group()
def dataset() -> None:
    """Versioned eval datasets (evals/datasets/)."""


@dataset.command("check")
@click.option("--base-ref", help="Also compare with the manifests on this git ref.")
def dataset_check(base_ref: str | None) -> None:
    """Fail if a published dataset version changed."""
    errors = check_datasets(base_ref=base_ref)
    for line in errors:
        click.echo(line, err=True)
    if errors:
        raise click.ClickException("published dataset versions must never change")
    click.echo("datasets ok")


@main.group("eval")
def eval_group() -> None:
    """Eval runs (Harbor)."""


@eval_group.command("run")
@click.option("--dataset", required=True, help="Dataset ref, e.g. bench@v1.")
@click.option("--variant", required=True, help="Variant name (variants/<name>.yaml) or file path.")
@click.option(
    "--k", default=1, show_default=True, type=click.IntRange(min=1), help="Trials per task."
)
@click.option("--limit", type=click.IntRange(min=1), help="Only the first N tasks of the dataset.")
def eval_run(dataset: str, variant: str, k: int, limit: int | None) -> None:
    """Run a dataset version with a variant through Harbor into runs/<run_id>/."""
    try:
        run_id, code = start_run(dataset, variant, k, limit, log=click.echo)
    except (FileNotFoundError, ValueError, RuntimeError) as e:
        raise click.ClickException(str(e)) from e
    click.echo(f"run {run_id}: harbor exit {code}; inspect with: harbor view runs/{run_id}")
    raise SystemExit(code)


@eval_group.command("ingest")
@click.argument("run_dir", type=click.Path(exists=True, file_okay=False, path_type=Path))
def eval_ingest(run_dir: Path) -> None:
    """Load runs/<run_id>/ into ClickHouse (safe to repeat: the run's rows are replaced)."""
    try:
        counts = ingest(ClickHouse.from_env(), run_dir)
    except (FileNotFoundError, KeyError, ValueError, RuntimeError) as e:
        raise click.ClickException(str(e)) from e
    click.echo(f"ingested {run_dir.name}: " + ", ".join(f"{n} {t}" for t, n in counts.items()))


@eval_group.command("report")
@click.option("--dataset", help="Dataset ref, e.g. bench@v1 (default: every ingested dataset).")
@click.option("--variants", help="Comma-separated variant names or ids; the first is the baseline.")
def eval_report(dataset: str | None, variants: str | None) -> None:
    """Compare variants: pass@1 with 95 % CI, pass@k, paired diffs, time and tokens per solved."""
    names = [v.strip() for v in variants.split(",") if v.strip()] if variants else None
    try:
        rows, info = fetch_results(ClickHouse.from_env(), dataset, names)
    except (FileNotFoundError, KeyError, ValueError, RuntimeError) as e:
        raise click.ClickException(str(e)) from e
    if not rows:
        raise click.ClickException("no ingested results match (aol eval ingest <run_dir>)")
    text, warnings = build_report(rows, info)
    click.echo(text)
    for w in warnings:
        click.echo(f"warning: {w}", err=True)
