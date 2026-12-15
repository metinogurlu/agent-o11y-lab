"""Static checks of the provisioned Grafana dashboards (no Docker, no Grafana needed)."""

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
DASH = ROOT / "deploy" / "compose" / "grafana" / "dashboards"
FILES = sorted(DASH.glob("*.json"))


def _generator():
    spec = importlib.util.spec_from_file_location(
        "build_dashboards", ROOT / "scripts/build-dashboards.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_dashboards_present() -> None:
    assert {f.stem for f in FILES} == {
        "sessions-overview",
        "vllm-serving",
        "gateway",
        "eval-scoreboard",
    }


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.stem)
def test_dashboard_shape(path: Path) -> None:
    d = json.loads(path.read_text())
    assert d["uid"].startswith("aol-")
    assert d["panels"]
    for p in d["panels"]:
        for t in p["targets"]:
            assert t["datasource"]["uid"] == "clickhouse"
            assert ":String}" not in t["rawSql"] and ":DateTime}" not in t["rawSql"]


def test_generated_json_is_committed() -> None:
    gen = _generator()
    built = {
        "sessions-overview": gen.sessions_overview(),
        "vllm-serving": gen.vllm_serving(),
        "gateway": gen.gateway(),
        "eval-scoreboard": gen.eval_scoreboard(),
    }
    for name, d in built.items():
        assert json.loads((DASH / f"{name}.json").read_text()) == d, (
            f"{name}.json is stale: run scripts/build-dashboards.py"
        )


def test_cost_panel_is_labelled() -> None:
    d = json.loads((DASH / "sessions-overview.json").read_text())
    titles = [p["title"] for p in d["panels"] if "Cost" in p["title"]]
    assert titles and all("Anthropic rates" in t and "not billing" in t for t in titles)
