"""Variant ids: stable under formatting, sensitive to content."""

from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

from agent_o11y_lab.cli import main
from agent_o11y_lab.variants import load_spec, resource_attributes, variant_id

VARIANTS = Path(__file__).resolve().parent.parent / "variants"
BASE = """\
schema: 0
name: t
agent: {name: claude-code, version: 1.0.0}
model: {name: m, quant: q, source: local}
serving: {stack: vllm, flags: {a: 1, b: 2}}
gateway: {route: direct}
config: {profile: lab, inputs: {}}
"""


def _id(text: str, tmp_path: Path) -> str:
    f = tmp_path / "v.yaml"
    f.write_text(text)
    return variant_id(load_spec(f))


def test_same_spec_same_id(tmp_path: Path) -> None:
    assert _id(BASE, tmp_path) == _id(BASE, tmp_path)


def test_key_order_irrelevant(tmp_path: Path) -> None:
    spec = yaml.safe_load(BASE)
    reordered = dict(reversed(list(spec.items())))
    reordered["serving"] = {"flags": {"b": 2, "a": 1}, "stack": "vllm"}
    assert _id(yaml.safe_dump(reordered, sort_keys=False), tmp_path) == _id(BASE, tmp_path)


def test_comments_and_whitespace_irrelevant(tmp_path: Path) -> None:
    noisy = "# header\n\n" + BASE.replace("agent: ", "agent:    ") + "\n\n# trailer\n"
    assert _id(noisy, tmp_path) == _id(BASE, tmp_path)


@pytest.mark.parametrize(
    "old,new",
    [
        ("version: 1.0.0", "version: 1.0.1"),
        ("quant: q", "quant: q2"),
        ("b: 2", "b: 3"),
        ("route: direct", "route: litellm"),
        ("profile: lab", "profile: direct"),
        ("inputs: {}", "inputs: {x: 1}"),
        ("name: t", "name: u"),
    ],
)
def test_any_field_change_new_id(tmp_path: Path, old: str, new: str) -> None:
    assert old in BASE
    assert _id(BASE.replace(old, new), tmp_path) != _id(BASE, tmp_path)


def test_missing_field_rejected(tmp_path: Path) -> None:
    f = tmp_path / "v.yaml"
    f.write_text("schema: 0\nname: x\n")
    with pytest.raises(ValueError, match="missing fields"):
        load_spec(f)


def test_shipped_variants_distinct_and_cli() -> None:
    ids = {}
    for f in sorted(VARIANTS.glob("*.yaml")):
        res = CliRunner().invoke(main, ["variant", "id", str(f)])
        assert res.exit_code == 0
        ids[f.name] = res.output.strip()
        assert len(ids[f.name]) == 10
    assert len(ids) >= 2
    assert len(set(ids.values())) == len(ids)


def test_variant_env_output() -> None:
    f = VARIANTS / "local-35b-a3b.yaml"
    res = CliRunner().invoke(main, ["variant", "env", str(f)])
    vid = variant_id(load_spec(f))
    assert f"export VARIANT_ID={vid}" in res.output
    assert f'OTEL_RESOURCE_ATTRIBUTES="{resource_attributes(load_spec(f))}"' in res.output
    assert "profile=lab" in res.output


@pytest.mark.parametrize(
    ("name", "expected"), [("local-35b-a3b", "9babba7946"), ("local-27b", None)]
)
def test_lab_variant_ids_are_pinned(name: str, expected: str | None) -> None:
    """Changing a spec changes its id; the pinned ids are the ones documented in docs/evals.md."""
    vid = variant_id(load_spec(VARIANTS / f"{name}.yaml"))
    assert len(vid) == 10
    if expected:
        assert vid == expected
