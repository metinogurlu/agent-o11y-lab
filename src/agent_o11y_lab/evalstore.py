"""Eval results in ClickHouse: parse a Harbor run dir (`aol eval ingest`) and read results back."""

import base64
import http.client
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COMPOSE_ENV = ROOT / "deploy" / "compose" / ".env"
SCHEMA = ROOT / "deploy" / "compose" / "clickhouse" / "init" / "10-eval-tables.sql"
DEFAULT_URL = "http://127.0.0.1:8123"
TABLES = ("variants", "eval_runs", "eval_results", "scores")


def read_env(path: Path = COMPOSE_ENV) -> dict[str, str]:
    """KEY=value lines of an env file (quotes stripped). Values are never printed."""
    out: dict[str, str] = {}
    for line in path.read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            out[key.strip()] = value.strip().strip("'\"")
    return out


class ClickHouse:
    """Minimal ClickHouse HTTP client (credentials from deploy/compose/.env, never echoed)."""

    def __init__(self, url: str = DEFAULT_URL, user: str = "", password: str = "") -> None:
        self.url = url.rstrip("/")
        self._auth = "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()

    @classmethod
    def from_env(cls, env_file: Path = COMPOSE_ENV, url: str | None = None) -> "ClickHouse":
        if not env_file.is_file():
            raise FileNotFoundError(f"missing {env_file}: copy .env.example and set passwords")
        env = read_env(env_file)
        return cls(url or DEFAULT_URL, env.get("CLICKHOUSE_USER", ""), env["CLICKHOUSE_PASSWORD"])

    def _post(self, params: dict[str, str], body: bytes) -> bytes:
        req = urllib.request.Request(
            f"{self.url}/?{urllib.parse.urlencode(params)}",
            data=body,
            headers={"Authorization": self._auth},
        )
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"clickhouse: {e.read().decode()[:300].strip()}") from None
        except (urllib.error.URLError, http.client.HTTPException, OSError) as e:
            raise RuntimeError(f"clickhouse unreachable at {self.url}: {e}") from None

    def query(self, sql: str, **params: object) -> list[dict]:
        """Run a SELECT; `{name:Type}` placeholders are bound from params."""
        q = {"default_format": "JSONEachRow", "output_format_json_quote_64bit_integers": "0"}
        q |= {f"param_{k}": str(v) for k, v in params.items()}
        out = self._post(q, sql.encode())
        return [json.loads(ln) for ln in out.decode().splitlines() if ln]

    def execute(self, sql: str, **params: object) -> None:
        self._post({f"param_{k}": str(v) for k, v in params.items()}, sql.encode())

    def insert(self, table: str, rows: list[dict]) -> None:
        if not rows:
            return
        body = "\n".join(json.dumps(r) for r in rows).encode()
        q = {
            "query": f"INSERT INTO otel.{table} FORMAT JSONEachRow",
            "date_time_input_format": "best_effort",
        }
        self._post(q, body)


def schema_statements(path: Path = SCHEMA) -> list[str]:
    lines = [ln for ln in path.read_text().splitlines() if not ln.lstrip().startswith("--")]
    return [s.strip() for s in "\n".join(lines).split(";") if s.strip()]


def ensure_schema(ch: ClickHouse) -> None:
    for stmt in schema_statements():
        ch.execute(stmt)


# --- parsing ----------------------------------------------------------------------------------


def _ts(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None


def _fmt(dt: datetime | None) -> str | None:
    return dt.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3] if dt else None


def _span(phase: dict | None) -> float:
    """Seconds between a Harbor phase's started_at and finished_at (0 when missing)."""
    if not phase or not phase.get("started_at") or not phase.get("finished_at"):
        return 0.0
    return (_ts(phase["finished_at"]) - _ts(phase["started_at"])).total_seconds()


def parse_trial(trial_dir: Path, run: dict, run_dir: Path) -> dict:
    """One eval_results row (without the trial ordinal) from a Harbor trial directory."""
    res = json.loads((trial_dir / "result.json").read_text())
    rewards = (res.get("verifier_result") or {}).get("rewards") or {}
    reward_file = trial_dir / "verifier" / "reward.txt"
    if "reward" in rewards:
        reward, valid = float(rewards["reward"]), 1
    elif reward_file.is_file():
        reward, valid = float(reward_file.read_text().strip()), 1
    else:
        reward, valid = 0.0, 0
    exc = res.get("exception_info") or {}
    exc_type = exc.get("exception_type") or ""
    usage = res.get("agent_result") or {}
    traj = trial_dir / "agent" / "trajectory.json"
    session_id = json.loads(traj.read_text()).get("session_id", "") if traj.is_file() else ""
    total = _span(res)
    return {
        "run_id": run["run_id"],
        "variant_id": run["variant"]["id"],
        "dataset": run["config"]["dataset"],
        "task": res["task_name"],
        "trial_name": res["trial_name"],
        "reward": reward,
        "passed": int(reward >= 1),
        "reward_valid": valid,
        "error_type": exc_type,
        "error_message": (exc.get("exception_message") or "")[:500],
        "timed_out": int(exc_type.endswith("TimeoutError")),
        "env_setup_s": _span(res.get("environment_setup")),
        "install_s": _span(res.get("agent_setup")),
        "agent_s": _span(res.get("agent_execution")),
        "verifier_s": _span(res.get("verifier")),
        "total_s": total,
        "input_tokens": usage.get("n_input_tokens") or 0,
        "output_tokens": usage.get("n_output_tokens") or 0,
        "cache_tokens": usage.get("n_cache_tokens") or 0,
        "cost_usd": usage.get("cost_usd"),
        "session_id": session_id,
        "trajectory_path": str(traj.relative_to(run_dir.parent)) if traj.is_file() else "",
        "started_at": _fmt(_ts(res.get("started_at"))),
        "finished_at": _fmt(_ts(res.get("finished_at"))),
    }


def parse_run(run_dir: Path) -> dict:
    """Rows for every table from runs/<run_id>/ (run.json + Harbor job dir)."""
    run = json.loads((run_dir / "run.json").read_text())
    job = run_dir / "job"
    trial_dirs = sorted(p for p in job.iterdir() if (p / "result.json").is_file())
    rows = [parse_trial(p, run, run_dir) for p in trial_dirs]
    expected = json.loads((job / "result.json").read_text())["n_total_trials"]
    if len(rows) != expected:
        raise ValueError(f"{run_dir}: Harbor reports {expected} trials, found {len(rows)} dirs")
    seen: dict[str, int] = {}
    for row in sorted(rows, key=lambda r: (r["task"], r["started_at"] or "", r["trial_name"])):
        seen[row["task"]] = row["trial"] = seen.get(row["task"], 0) + 1
    cfg = run["config"]
    errors = sum(1 for r in rows if r["error_type"])
    runs_row = {
        "run_id": run["run_id"],
        "variant_id": run["variant"]["id"],
        "dataset": cfg["dataset"],
        "dataset_hash": cfg["dataset_hash"],
        "config_hash": run["config_hash"],
        "k": cfg["k"],
        "harbor_version": run["harbor"]["version"],
        "git_sha": run["git"]["sha"],
        "git_dirty": int(run["git"]["dirty"]),
        "status": run["status"],
        "created_at": _fmt(_ts(run["created_at"])),
        "finished_at": _fmt(_ts(run.get("finished_at"))),
        "n_trials": len(rows),
        "n_errors": errors,
        "run_dir": f"runs/{run['run_id']}",
    }
    variant_row = {
        "variant_id": run["variant"]["id"],
        "name": run["variant"]["name"],
        "agent": cfg["agent"]["name"],
        "agent_version": cfg["agent"]["version"],
        "model": cfg["model"],
        "profile": run["variant"]["profile"],
    }
    scores = [
        {
            "run_id": r["run_id"],
            "variant_id": r["variant_id"],
            "task": r["task"],
            "trial": r["trial"],
            "session_id": r["session_id"],
            "source": "verifier",
            "name": "reward",
            "value": r["reward"],
            "comment": "",
            "judge_model": "",
            "judge_prompt_version": "",
        }
        for r in rows
        if r["reward_valid"]
    ]
    return {"variant": variant_row, "run": runs_row, "results": rows, "scores": scores}


def ingest(ch: ClickHouse, run_dir: Path) -> dict[str, int]:
    """Idempotent: a run's rows are deleted, then inserted. Returns inserted row counts."""
    data = parse_run(run_dir)
    run_id = data["run"]["run_id"]
    ensure_schema(ch)
    ch.execute("DELETE FROM otel.eval_results WHERE run_id = {r:String}", r=run_id)
    ch.execute("DELETE FROM otel.eval_runs WHERE run_id = {r:String}", r=run_id)
    ch.execute(
        "DELETE FROM otel.scores WHERE run_id = {r:String} AND source = 'verifier'", r=run_id
    )
    ch.insert("variants", [data["variant"]])
    ch.insert("eval_runs", [data["run"]])
    ch.insert("eval_results", data["results"])
    ch.insert("scores", data["scores"])
    return {
        "eval_results": len(data["results"]),
        "scores": len(data["scores"]),
        "eval_runs": 1,
    }


# --- reading ----------------------------------------------------------------------------------

_SAFE = re.compile(r"^[\w.@:/-]+$")


def fetch_results(
    ch: ClickHouse, dataset: str | None = None, variants: list[str] | None = None
) -> tuple[list[dict], dict[str, dict]]:
    """Trial rows of the latest run per (dataset, variant), and variant info keyed by id.

    `variants` are names or ids. Also returns `info[variant_id]` with name, run id, run count and
    the judge (model, prompt version) pairs seen in `scores`.
    """
    for value in [dataset, *(variants or [])]:
        if value is not None and not _SAFE.match(value):
            raise ValueError(f"bad filter value: {value!r}")
    runs = ch.query(
        "SELECT r.run_id AS run_id, r.variant_id AS variant_id, r.dataset AS dataset, r.k AS k,"
        " r.created_at AS created_at, v.name AS name, v.profile AS profile"
        " FROM otel.eval_runs AS r FINAL"
        " LEFT JOIN otel.variants AS v FINAL ON v.variant_id = r.variant_id"
        " WHERE ({d:String} = '' OR r.dataset = {d:String}) ORDER BY r.created_at",
        d=dataset or "",
    )
    if variants:
        runs = [r for r in runs if r["variant_id"] in variants or r["name"] in variants]
    latest: dict[tuple[str, str], dict] = {}
    count: dict[tuple[str, str], int] = {}
    for r in runs:  # ordered by created_at: the last one wins
        key = (r["dataset"], r["variant_id"])
        latest[key] = r
        count[key] = count.get(key, 0) + 1
    if not latest:
        return [], {}
    ids = ",".join("'" + r["run_id"] + "'" for r in latest.values())
    rows = ch.query(f"SELECT * FROM otel.eval_results FINAL WHERE run_id IN ({ids})")
    judges = ch.query(
        "SELECT run_id, judge_model, judge_prompt_version FROM otel.scores FINAL"
        f" WHERE source = 'judge' AND run_id IN ({ids}) GROUP BY ALL"
    )
    info: dict[str, dict] = {}
    for (ds, vid), r in latest.items():
        info[f"{ds}|{vid}"] = {
            "variant_id": vid,
            "name": r["name"] or vid,
            "profile": r["profile"] or "",
            "dataset": ds,
            "run_id": r["run_id"],
            "n_runs": count[(ds, vid)],
            "k": r["k"],
            "judges": sorted(
                {
                    (j["judge_model"], j["judge_prompt_version"])
                    for j in judges
                    if j["run_id"] == r["run_id"]
                }
            ),
        }
    return rows, info
