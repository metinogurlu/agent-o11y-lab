"""Run deploy/compose/clickhouse/snippets/*.sql against fixture rows in a throwaway ClickHouse.

Uses the same pinned image as the compose stack. Skips when Docker is unavailable. The container
publishes no port (queries go through `docker exec`) and is always removed.
"""

import json
import math
import shutil
import subprocess
import time
import uuid
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).parent.parent
SNIPPETS = ROOT / "deploy" / "compose" / "clickhouse" / "snippets"
IMAGE = yaml.safe_load((ROOT / "deploy" / "compose" / "docker-compose.yml").read_text())[
    "services"
]["clickhouse"]["image"]

pytestmark = pytest.mark.docker


def _docker_ok() -> bool:
    if shutil.which("docker") is None:
        return False
    return subprocess.run(["docker", "info"], capture_output=True, timeout=30).returncode == 0


SUM_COLS = (
    "MetricName LowCardinality(String), Attributes Map(LowCardinality(String), String), "
    "ResourceAttributes Map(LowCardinality(String), String), TimeUnix DateTime, Value Float64, "
    "AggregationTemporality Int32"
)
HIST_COLS = (
    "MetricName LowCardinality(String), Attributes Map(LowCardinality(String), String), "
    "TimeUnix DateTime, Count UInt64, BucketCounts Array(UInt64), ExplicitBounds Array(Float64), "
    "AggregationTemporality Int32"
)

# Counter: series a (cumulative, with a reset), series b, and a delta metric. Step 60 s.
SUM_ROWS = [
    ("c", {"type": "a"}, "2025-12-31 23:59:45", 100, 2),
    ("c", {"type": "a"}, "2026-01-01 00:00:15", 130, 2),
    ("c", {"type": "a"}, "2026-01-01 00:00:45", 160, 2),
    ("c", {"type": "a"}, "2026-01-01 00:01:15", 10, 2),  # reset: increase is 10, not -150
    ("c", {"type": "a"}, "2026-01-01 00:01:45", 40, 2),
    ("c", {"type": "b"}, "2025-12-31 23:59:45", 5, 2),
    ("c", {"type": "b"}, "2026-01-01 00:00:30", 15, 2),
    ("c", {"type": "b"}, "2026-01-01 00:01:30", 25, 2),
    ("d", {"type": "x", "session.id": "s1"}, "2026-01-01 00:00:10", 3, 1),
    ("d", {"type": "x", "session.id": "s1"}, "2026-01-01 00:00:50", 4, 1),
    ("d", {"type": "y", "session.id": "s2"}, "2026-01-01 00:01:10", 5, 1),
]

# Histogram, bounds [1, 2, 4] (+Inf bucket is the 4th count); per-bucket (not cumulative) counts.
BOUNDS = [1, 2, 4]
HIST_ROWS = [
    ("h", "2025-12-31 23:59:30", 0, [0, 0, 0, 0], 2),
    ("h", "2026-01-01 00:00:30", 20, [10, 10, 0, 0], 2),
    ("h", "2026-01-01 00:01:30", 40, [10, 10, 10, 10], 2),
    ("h", "2026-01-01 00:02:30", 4, [4, 0, 0, 0], 2),  # reset
    ("hd", "2026-01-01 00:00:20", 10, [0, 5, 5, 0], 1),
]
START, END, STEP = "2026-01-01 00:00:00", "2026-01-01 00:03:00", 60


class ClickHouse:
    def __init__(self, name: str) -> None:
        self.name = name

    def run(self, sql: str, **params: object) -> list[dict]:
        cmd = ["docker", "exec", self.name, "clickhouse-client", "--format", "JSONEachRow"]
        cmd += [f"--param_{k}={v}" for k, v in params.items()]
        cmd += ["-q", sql]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        assert res.returncode == 0, res.stderr
        return [json.loads(x) for x in res.stdout.splitlines() if x]


def _map(d: dict) -> str:
    return "{" + ",".join(f"'{k}':'{v}'" for k, v in d.items()) + "}"


@pytest.fixture(scope="module")
def ch():
    if not _docker_ok():
        pytest.skip("docker not available")
    name = f"aol-snippets-test-{uuid.uuid4().hex[:8]}"
    started = subprocess.run(
        ["docker", "run", "-d", "--rm", "--name", name, "--memory", "1g", IMAGE],
        capture_output=True,
        text=True,
        timeout=600,
    )
    if started.returncode != 0:
        pytest.skip(f"cannot start {IMAGE}: {started.stderr.strip()[:200]}")
    try:
        client = ClickHouse(name)
        for _ in range(60):
            try:
                client.run("SELECT 1")
                break
            except AssertionError:
                time.sleep(1)
        else:
            pytest.fail("clickhouse did not become ready")
        client.run("CREATE DATABASE otel")
        client.run(
            f"CREATE TABLE otel.otel_metrics_sum ({SUM_COLS}) ENGINE = MergeTree ORDER BY TimeUnix"
        )
        client.run(
            f"CREATE TABLE otel.otel_metrics_histogram ({HIST_COLS}) "
            "ENGINE = MergeTree ORDER BY TimeUnix"
        )
        values = ",".join(
            f"('{m}',{_map(a)},{{'profile':'lab'}},'{t}',{v},{tmp})" for m, a, t, v, tmp in SUM_ROWS
        )
        client.run(f"INSERT INTO otel.otel_metrics_sum VALUES {values}")
        values = ",".join(
            f"('{m}',{{'model_name':'m'}},'{t}',{c},{arr},{BOUNDS},{tmp})"
            for m, t, c, arr, tmp in HIST_ROWS
        )
        client.run(f"INSERT INTO otel.otel_metrics_histogram VALUES {values}")
        yield client
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=60)


def sql(name: str) -> str:
    return (SNIPPETS / name).read_text()


def rate(ch, group_key: str = ""):
    return ch.run(
        sql("rate_from_cumulative_sum.sql"),
        metric="c",
        model="",
        group_key=group_key,
        **{"from": START, "to": END, "step": STEP},
    )


def test_rate_total_with_counter_reset(ch) -> None:
    rows = {r["t"]: r for r in rate(ch)}
    # bucket 00:00: a +30 +30, b +10 = 70; bucket 00:01: a reset +10, +30, b +10 = 50
    assert rows["2026-01-01 00:00:00"]["increase"] == 70
    assert rows["2026-01-01 00:01:00"]["increase"] == 50
    assert rows["2026-01-01 00:00:00"]["rate_per_s"] == pytest.approx(70 / 60)
    assert len(rows) == 2


def test_rate_grouped(ch) -> None:
    got = {(r["t"], r["grp"]): r["increase"] for r in rate(ch, "type")}
    assert got == {
        ("2026-01-01 00:00:00", "a"): 60,
        ("2026-01-01 00:01:00", "a"): 40,
        ("2026-01-01 00:00:00", "b"): 10,
        ("2026-01-01 00:01:00", "b"): 10,
    }


def test_rate_handles_delta_rows(ch) -> None:
    rows = ch.run(
        sql("rate_from_cumulative_sum.sql"),
        metric="d",
        model="",
        group_key="",
        **{"from": START, "to": END, "step": STEP},
    )
    assert {r["t"]: r["increase"] for r in rows} == {
        "2026-01-01 00:00:00": 7,
        "2026-01-01 00:01:00": 5,
    }


def test_delta_sum_by_bucket(ch) -> None:
    base = {"metric": "d", "profile": "", "variant": "", "session": "", "from": START, "to": END}
    rows = ch.run(sql("delta_sum_by_bucket.sql"), group_key="type", step=STEP, **base)
    assert {(r["t"], r["grp"]): r["total"] for r in rows} == {
        ("2026-01-01 00:00:00", "x"): 7,
        ("2026-01-01 00:01:00", "y"): 5,
    }
    one = ch.run(
        sql("delta_sum_by_bucket.sql"), group_key="", step=180, **{**base, "session": "s2"}
    )
    assert [r["total"] for r in one] == [5]
    lab = ch.run(
        sql("delta_sum_by_bucket.sql"), group_key="", step=180, **{**base, "profile": "lab"}
    )
    assert [r["total"] for r in lab] == [12]
    none = ch.run(
        sql("delta_sum_by_bucket.sql"), group_key="", step=180, **{**base, "profile": "x"}
    )
    assert none == []


def quantile(ch, metric: str, q: float) -> dict:
    rows = ch.run(
        sql("quantile_from_histogram.sql"),
        metric=metric,
        model="m",
        q=q,
        **{"from": START, "to": END, "step": STEP},
    )
    return {r["t"]: r for r in rows}


def test_quantile_cumulative_with_reset(ch) -> None:
    p50 = quantile(ch, "h", 0.5)
    # 00:00 increments [10,10,0,0]: rank 10 hits the end of bucket (0,1] -> 1.0
    assert p50["2026-01-01 00:00:00"]["value"] == pytest.approx(1.0)
    assert p50["2026-01-01 00:00:00"]["count"] == 20
    # 00:01 increments [0,0,10,10]: rank 10 is the end of (2,4] -> 4.0
    assert p50["2026-01-01 00:01:00"]["value"] == pytest.approx(4.0)
    # 00:02 reset row [4,0,0,0] taken as is: rank 2 of 4 in (0,1] -> 0.5
    assert p50["2026-01-01 00:02:00"]["value"] == pytest.approx(0.5)
    assert p50["2026-01-01 00:02:00"]["count"] == 4
    p75 = quantile(ch, "h", 0.75)
    assert p75["2026-01-01 00:00:00"]["value"] == pytest.approx(1.5)  # interpolated in (1,2]
    p90 = quantile(ch, "h", 0.9)
    assert p90["2026-01-01 00:01:00"]["value"] == pytest.approx(4.0)  # +Inf bucket -> top bound


def test_quantile_delta_histogram(ch) -> None:
    p50 = quantile(ch, "hd", 0.5)
    assert p50["2026-01-01 00:00:00"]["value"] == pytest.approx(2.0)


def test_quantile_empty_range_is_nan_or_absent(ch) -> None:
    rows = ch.run(
        sql("quantile_from_histogram.sql"),
        metric="nope",
        model="",
        q=0.5,
        **{"from": START, "to": END, "step": STEP},
    )
    assert rows == [] or all(r["value"] is None or math.isnan(r["value"]) for r in rows)
