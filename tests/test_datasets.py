"""Dataset immutability: edits to a published manifest are caught."""

import shutil
import subprocess
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

from agent_o11y_lab import datasets
from agent_o11y_lab.cli import main

REPO = Path(__file__).resolve().parent.parent


def _publish(root: Path, tasks: list[dict] | None = None) -> Path:
    d = root / "evals" / "datasets"
    (d / "t@v1").mkdir(parents=True)
    m = {
        "name": "t",
        "version": "v1",
        "source": {"dataset": "x", "digest": "sha256:0"},
        "tasks": tasks or [{"id": "x/a", "digest": "sha256:1"}],
    }
    m["content_hash"] = datasets.content_hash(m)
    (d / "t@v1" / "manifest.yaml").write_text(yaml.safe_dump(m))
    (d / datasets.LEDGER).write_text(f"t@v1 {m['content_hash']}\n")
    return d


def _edit(d: Path, **changes: object) -> None:
    f = d / "t@v1" / "manifest.yaml"
    m = yaml.safe_load(f.read_text())
    m.update(changes)
    f.write_text(yaml.safe_dump(m))


def test_committed_datasets_are_intact() -> None:
    assert datasets.check() == []


def test_bench_v1_has_30_to_50_tasks() -> None:
    m = datasets.load_manifest("bench@v1")
    assert 30 <= len(m["tasks"]) <= 50
    assert all(t["digest"].startswith("sha256:") for t in m["tasks"])


def test_hash_ignores_key_order_and_itself() -> None:
    a = {"b": 1, "a": 2, "content_hash": "x"}
    assert datasets.content_hash(a) == datasets.content_hash({"a": 2, "b": 1})


def test_clean_tree_passes(tmp_path: Path) -> None:
    assert datasets.check(_publish(tmp_path)) == []


def test_edit_without_rehash_fails(tmp_path: Path) -> None:
    d = _publish(tmp_path)
    _edit(d, tasks=[{"id": "x/b", "digest": "sha256:2"}])
    assert any("content_hash is" in e for e in datasets.check(d))


def test_edit_with_rehash_fails_against_ledger(tmp_path: Path) -> None:
    d = _publish(tmp_path)
    _edit(d, tasks=[{"id": "x/b", "digest": "sha256:2"}])
    f = d / "t@v1" / "manifest.yaml"
    m = yaml.safe_load(f.read_text())
    m["content_hash"] = datasets.content_hash(m)
    f.write_text(yaml.safe_dump(m))
    assert any("published as" in e for e in datasets.check(d))


def test_unlisted_version_fails(tmp_path: Path) -> None:
    d = _publish(tmp_path)
    (d / datasets.LEDGER).write_text("")
    assert any("not listed" in e for e in datasets.check(d))


def test_cli_fails_on_the_real_tree_when_edited(tmp_path: Path, monkeypatch) -> None:
    d = tmp_path / "datasets"
    shutil.copytree(datasets.DATASETS_DIR, d)
    f = d / "bench@v1" / "manifest.yaml"
    f.write_text(f.read_text().replace("difficulty: easy", "difficulty: hard", 1))
    monkeypatch.setattr(datasets, "DATASETS_DIR", d)
    result = CliRunner().invoke(main, ["dataset", "check"])
    assert result.exit_code != 0


def test_base_ref_catches_history_rewrite(tmp_path: Path) -> None:
    d = _publish(tmp_path)

    def git(*a: str) -> None:
        subprocess.run(["git", *a], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q", "-b", "main")
    git("-c", "user.name=t", "-c", "user.email=t@t", "add", ".")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "publish")
    assert datasets.check(d, base_ref="main") == []
    _edit(d, tasks=[{"id": "x/b", "digest": "sha256:2"}])
    f = d / "t@v1" / "manifest.yaml"
    m = yaml.safe_load(f.read_text())
    m["content_hash"] = datasets.content_hash(m)
    f.write_text(yaml.safe_dump(m))
    (d / datasets.LEDGER).write_text(f"t@v1 {m['content_hash']}\n")
    assert any("changed since main" in e for e in datasets.check(d, base_ref="main"))


def test_script_is_executable() -> None:
    assert (REPO / "scripts" / "check-datasets.sh").stat().st_mode & 0o111


@pytest.mark.parametrize("bad", ["bench", "@v1", "bench@"])
def test_bad_refs(bad: str) -> None:
    with pytest.raises(ValueError):
        datasets.parse_ref(bad)
