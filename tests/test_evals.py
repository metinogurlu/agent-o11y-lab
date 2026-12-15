"""aol eval run: reproducible config hash, run metadata, Harbor argv. Harbor itself is mocked."""

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from agent_o11y_lab import evals
from agent_o11y_lab.cli import main

TOKEN = "sk-test-secret-token"
PROFILE_ENV = {
    "LITELLM_MASTER_KEY": TOKEN,
    "ANTHROPIC_AUTH_TOKEN": TOKEN,
    "OTEL_EXPORTER_OTLP_ENDPOINT": "http://localhost:4317",
    "CLAUDE_CODE_ENABLE_TELEMETRY": "1",
    "PATH": "/usr/bin",
}


class FakeHarbor:
    def __init__(self, code: int = 0) -> None:
        self.code = code
        self.calls: list[tuple[list[str], dict[str, str]]] = []

    def __call__(self, cmd: list[str], env: dict[str, str]) -> int:
        self.calls.append((cmd, dict(env)))
        return self.code


def _run(tmp_path: Path, fake: FakeHarbor, **kw) -> tuple[str, int]:
    args = {"dataset": "bench@v1", "variant": "local-35b-a3b", "k": 2, "limit": 3}
    args |= kw
    return evals.start_run(
        **args,
        runs_dir=tmp_path,
        runner=fake,
        version_fn=lambda: "9.9.9",
        env_fn=lambda model, vid: dict(PROFILE_ENV),
        log=lambda line: None,
    )


def test_same_command_twice_same_config_hash(tmp_path: Path) -> None:
    fake = FakeHarbor()
    a, _ = _run(tmp_path, fake)
    b, _ = _run(tmp_path, fake)
    assert a != b
    ma = json.loads((tmp_path / a / "run.json").read_text())
    mb = json.loads((tmp_path / b / "run.json").read_text())
    assert ma["config_hash"] == mb["config_hash"]
    assert (tmp_path / a).is_dir() and (tmp_path / b).is_dir()


@pytest.mark.parametrize(
    "change", [{"k": 3}, {"limit": 4}, {"variant": "local-27b"}], ids=["k", "limit", "variant"]
)
def test_config_hash_changes_with_inputs(tmp_path: Path, change: dict) -> None:
    base, _ = _run(tmp_path, FakeHarbor())
    other, _ = _run(tmp_path, FakeHarbor(), **change)
    h = [json.loads((tmp_path / r / "run.json").read_text())["config_hash"] for r in (base, other)]
    assert h[0] != h[1]


def test_run_metadata(tmp_path: Path) -> None:
    run_id, code = _run(tmp_path, FakeHarbor())
    meta = json.loads((tmp_path / run_id / "run.json").read_text())
    assert code == 0 and meta["status"] == "done"
    assert meta["harbor"]["version"] == "9.9.9"
    assert meta["config"]["dataset"] == "bench@v1"
    assert meta["config"]["dataset_hash"].startswith("sha256:")
    assert len(meta["config"]["tasks"]) == 3
    assert meta["variant"]["id"] == "9babba7946" and meta["variant"]["profile"] == "lab"
    assert {"sha", "dirty"} <= meta["git"].keys()


def test_harbor_call(tmp_path: Path) -> None:
    fake = FakeHarbor()
    run_id, _ = _run(tmp_path, fake)
    cmd, env = fake.calls[0]
    assert cmd[: len(evals.HARBOR_CMD)] == evals.HARBOR_CMD
    joined = " ".join(cmd)
    assert "terminal-bench/terminal-bench-2-1@sha256:" in joined
    assert "-m anthropic/qwen3.6-35b-a3b" in joined and "-k 2" in joined
    assert joined.count(" -i ") == 3
    ae = next(a for a in cmd if a.startswith("OTEL_RESOURCE_ATTRIBUTES="))
    assert "variant.id=9babba7946" in ae and "profile=lab" in ae and f"eval.run_id={run_id}" in ae
    assert "OTEL_EXPORTER_OTLP_ENDPOINT=http://host.docker.internal:4317" in cmd
    assert "ANTHROPIC_CUSTOM_HEADERS=X-Variant-Id: 9babba7946" in cmd
    assert env["ANTHROPIC_BASE_URL"] == "http://host.docker.internal:4000"
    assert env["ANTHROPIC_API_KEY"] == TOKEN


def test_token_never_in_argv_or_metadata(tmp_path: Path) -> None:
    fake = FakeHarbor()
    run_id, _ = _run(tmp_path, fake)
    assert TOKEN not in " ".join(fake.calls[0][0])
    assert TOKEN not in (tmp_path / run_id / "run.json").read_text()


def test_failed_harbor_is_recorded(tmp_path: Path) -> None:
    run_id, code = _run(tmp_path, FakeHarbor(code=3))
    meta = json.loads((tmp_path / run_id / "run.json").read_text())
    assert code == 3 and meta["status"] == "failed" and meta["exit_code"] == 3


def test_unknown_variant_and_dataset(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        _run(tmp_path, FakeHarbor(), variant="nope")
    with pytest.raises(FileNotFoundError):
        _run(tmp_path, FakeHarbor(), dataset="bench@v9")


def test_hosted_variant_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="local-model"):
        _run(tmp_path, FakeHarbor(), variant="claude-direct")


def test_cli_wires_options(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict = {}

    def fake_start(dataset, variant, k, limit, log):
        seen.update(dataset=dataset, variant=variant, k=k, limit=limit)
        return "rid", 0

    monkeypatch.setattr("agent_o11y_lab.cli.start_run", fake_start)
    cmd = ["eval", "run", "--dataset", "bench@v1", "--variant", "local-27b", "--k", "2"]
    res = CliRunner().invoke(main, [*cmd, "--limit", "3"])
    assert res.exit_code == 0, res.output
    assert seen == {"dataset": "bench@v1", "variant": "local-27b", "k": 2, "limit": 3}
