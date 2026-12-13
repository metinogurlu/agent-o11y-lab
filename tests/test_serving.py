"""Tests for model manifests and the vllm argv builder."""

import dataclasses
from pathlib import Path

import pytest
from click.testing import CliRunner

from agent_o11y_lab.cli import main
from agent_o11y_lab.serving import MANIFEST_DIR, list_models, load_manifest, vllm_argv


def test_manifests_present() -> None:
    assert list_models() == ["qwen3.6-35b-a3b", "qwen3.8-27b"]


@pytest.mark.parametrize("name", list_models())
def test_manifest_valid(name: str) -> None:
    m = load_manifest(name)
    assert len(m.revision) == 40
    assert "/" not in m.served_name
    assert m.max_model_len == 65536


def test_bad_revision_rejected() -> None:
    m = load_manifest("qwen3.8-27b")
    with pytest.raises(ValueError, match="40-hex"):
        dataclasses.replace(m, revision="main")


def test_served_name_with_slash_rejected() -> None:
    m = load_manifest("qwen3.8-27b")
    with pytest.raises(ValueError, match="served_name"):
        dataclasses.replace(m, served_name="a/b")


def test_unknown_model(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_manifest("nope", tmp_path)
    assert MANIFEST_DIR.is_dir()


def test_argv_contents() -> None:
    m = load_manifest("qwen3.6-35b-a3b")
    argv = vllm_argv(m, "/p")
    assert argv[:2] == ["serve", "/p"]
    assert argv[argv.index("--host") + 1] == "127.0.0.1"
    assert argv[argv.index("--served-model-name") + 1] == "qwen3.6-35b-a3b"
    assert "--enable-auto-tool-choice" in argv
    assert "--kv-cache-memory-bytes" in argv


def test_cli_serve_cmd() -> None:
    r = CliRunner().invoke(main, ["serve-cmd", "qwen3.8-27b", "--model-path", "/p"])
    assert r.exit_code == 0
    assert r.output.splitlines()[:2] == ["serve", "/p"]
    r = CliRunner().invoke(main, ["serve-cmd", "qwen3.8-27b", "--field", "revision"])
    assert r.output.strip() == "b935172e4bb5dcd0543774a34748fb92422e3027"
