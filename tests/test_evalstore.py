"""Parsing of a Harbor run dir, the report, and (docker) ingest into a throwaway ClickHouse."""

import re
import shutil
import subprocess
import time
import uuid
from pathlib import Path

import pytest
import yaml

from agent_o11y_lab.evalreport import build_report
from agent_o11y_lab.evalstore import (
    ClickHouse,
    fetch_results,
    ingest,
    parse_run,
    schema_statements,
)

ROOT = Path(__file__).parent.parent
RUN = ROOT / "tests" / "fixtures" / "eval-run" / "20261215T200220-9babba7946-d920c3"
IMAGE = yaml.safe_load((ROOT / "deploy" / "compose" / "docker-compose.yml").read_text())[
    "services"
]["clickhouse"]["image"]


def test_parse_real_sample_run() -> None:
    data = parse_run(RUN)
    rows = {r["task"].split("/")[1]: r for r in data["results"]}
    assert set(rows) == {
        "adaptive-rejection-sampler",
        "break-filter-js-from-html",
        "build-cython-ext",
    }
    assert [rows[t]["reward"] for t in sorted(rows)] == [0.0, 0.0, 1.0]
    timeout = rows["adaptive-rejection-sampler"]
    assert timeout["timed_out"] == 1 and timeout["error_type"] == "AgentTimeoutError"
    assert 899 < timeout["agent_s"] < 901 and timeout["install_s"] > 270
    ok = rows["build-cython-ext"]
    assert ok["passed"] == 1 and ok["trial"] == 1
    assert ok["input_tokens"] == 2571427 and ok["output_tokens"] == 14397
    assert ok["session_id"] == "a4787238-b2bd-4cb6-a04f-30adcdac3d52"
    assert ok["trajectory_path"].endswith("build-cython-ext__8bnsAYp/agent/trajectory.json")
    assert data["run"]["n_trials"] == 3 and data["run"]["n_errors"] == 1
    assert (
        data["variant"]["name"] == "local-35b-a3b" and data["variant"]["variant_id"] == "9babba7946"
    )
    assert len(data["scores"]) == 3 and {s["source"] for s in data["scores"]} == {"verifier"}


def test_fixture_has_no_secrets() -> None:
    text = "".join(p.read_text() for p in RUN.rglob("*") if p.is_file())
    assert "MESSAGING_TOKEN" not in text and "ANTHROPIC_API_KEY" not in text


def test_schema_statements() -> None:
    stmts = schema_statements()
    assert len(stmts) == 4 and all("IF NOT EXISTS" in s for s in stmts)
    assert "'verifier' = 1" in stmts[3] and "judge_prompt_version" in stmts[3]


def _row(run, variant, task, trial, reward, **kw):
    base = {
        "run_id": run, "variant_id": variant, "task": task, "trial": trial, "reward": reward,
        "passed": int(reward >= 1), "agent_s": 60.0, "verifier_s": 6.0, "input_tokens": 1000,
        "output_tokens": 100, "cost_usd": None,
    }  # fmt: skip
    return base | kw


def _info(run, variant, name, judges=(), n_runs=1):
    return {
        "variant_id": variant, "name": name, "profile": "lab", "dataset": "d@v1", "run_id": run,
        "n_runs": n_runs, "k": 1, "judges": list(judges),
    }  # fmt: skip


def test_report_pairs_tasks_and_warns() -> None:
    rows = [_row("r1", "a", f"t{i}", 1, i % 2) for i in range(4)]
    rows += [_row("r2", "b", f"t{i}", 1, 1) for i in range(1, 5)]  # t0 missing, t4 extra
    info = {
        "d@v1|a": _info("r1", "a", "alpha", [("m", "p1")]),
        "d@v1|b": _info("r2", "b", "beta", [("m", "p2")]),
    }
    text, warns = build_report(rows, info)
    assert "alpha" in text and "beta" in text and "baseline" in text
    assert "n=3" in text  # paired on t1..t3 only
    joined = "\n".join(warns)
    assert "different task sets" in joined and "different judge versions" in joined
    assert "underpowered" in joined


def test_report_warns_k_differs() -> None:
    rows = [_row("r1", "a", "t0", 1, 1), _row("r1", "a", "t0", 2, 0)]
    rows += [_row("r2", "b", "t0", 1, 1)]
    info = {"d@v1|a": _info("r1", "a", "alpha"), "d@v1|b": _info("r2", "b", "beta")}
    text, warns = build_report(rows, info)
    assert any("(k) differ" in w for w in warns)
    assert "(k=2)" in text


# --- docker: ingest into a throwaway ClickHouse -------------------------------------------------


def _docker_ok() -> bool:
    if shutil.which("docker") is None:
        return False
    return subprocess.run(["docker", "info"], capture_output=True, timeout=30).returncode == 0


@pytest.fixture(scope="module")
def ch():
    if not _docker_ok():
        pytest.skip("docker not available")
    name = f"aol-evalstore-test-{uuid.uuid4().hex[:8]}"
    started = subprocess.run(
        ["docker", "run", "-d", "--rm", "--name", name, "--memory", "1g",
         "-p", "127.0.0.1::8123", "-e", "CLICKHOUSE_DB=otel", "-e", "CLICKHOUSE_USER=aol",
         "-e", "CLICKHOUSE_PASSWORD=test-only", IMAGE],
        capture_output=True, text=True, timeout=600,
    )  # fmt: skip
    if started.returncode != 0:
        pytest.skip(f"cannot start {IMAGE}: {started.stderr.strip()[:200]}")
    try:
        port = subprocess.run(
            ["docker", "port", name, "8123/tcp"], capture_output=True, text=True, timeout=30
        ).stdout
        url = "http://127.0.0.1:" + re.search(r":(\d+)\s*$", port.splitlines()[0]).group(1)
        client = ClickHouse(url, "aol", "test-only")
        for _ in range(60):
            try:
                client.query("SELECT 1")
                break
            except RuntimeError:
                time.sleep(1)
        else:
            pytest.fail("clickhouse did not become ready")
        yield client
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=60)


@pytest.mark.docker
def test_ingest_is_idempotent_and_counts_match(ch) -> None:
    first = ingest(ch, RUN)
    second = ingest(ch, RUN)
    assert first == second == {"eval_results": 3, "scores": 3, "eval_runs": 1}
    # raw counts (no FINAL): re-ingest left no duplicates
    for table, n in (("eval_results", 3), ("scores", 3), ("eval_runs", 1)):
        assert ch.query(f"SELECT count() AS c FROM otel.{table}")[0]["c"] == n
    ch.insert("scores", [{
        "run_id": "20261215T200220-9babba7946-d920c3", "variant_id": "9babba7946",
        "task": "terminal-bench/build-cython-ext", "trial": 1, "session_id": "", "source": "judge",
        "name": "quality", "value": 0.5, "comment": "", "judge_model": "j",
        "judge_prompt_version": "v1",
    }])  # fmt: skip
    ingest(ch, RUN)  # verifier rows replaced, the judge score is kept
    assert ch.query("SELECT count() AS c FROM otel.scores WHERE source = 'judge'")[0]["c"] == 1
    assert ch.query("SELECT count() AS c FROM otel.scores")[0]["c"] == 4


@pytest.mark.docker
def test_report_from_clickhouse(ch) -> None:
    ingest(ch, RUN)
    rows, info = fetch_results(ch, "bench@v1", ["local-35b-a3b"])
    assert len(rows) == 3
    text, warns = build_report(rows, info)
    assert "33%" in text and "1/3" in text
    assert any("underpowered" in w for w in warns)
    assert fetch_results(ch, "bench@v1", ["nope"]) == ([], {})
