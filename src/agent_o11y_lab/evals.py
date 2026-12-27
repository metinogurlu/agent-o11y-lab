"""`aol eval run`: dataset@version x variant x k -> one Harbor job in runs/<run_id>/."""

import hashlib
import json
import os
import subprocess
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path

from agent_o11y_lab.datasets import content_hash, load_manifest
from agent_o11y_lab.variants import load_spec, resource_attributes, variant_id

ROOT = Path(__file__).resolve().parents[2]
RUNS_DIR = ROOT / "runs"
VARIANTS_DIR = ROOT / "variants"
PROFILE = ROOT / "profiles" / "lab.env"
HARBOR_CMD = ["uv", "run", "--locked", "--group", "harbor", "harbor"]
# Containers reach the host through this name (Docker Desktop); localhost would be the container.
CONTAINER_HOST = "host.docker.internal"
# Profile variables forwarded into the agent container (never the gateway token, see agent_env).
FORWARD_PREFIXES = ("CLAUDE_CODE_", "OTEL_", "ANTHROPIC_DEFAULT_", "ANTHROPIC_CUSTOM_HEADERS")


def resolve_variant(arg: str, variants_dir: Path = VARIANTS_DIR) -> Path:
    """A variant file path, or the name of one in variants/."""
    path = Path(arg)
    if path.is_file():
        return path
    named = variants_dir / f"{arg}.yaml"
    if named.is_file():
        return named
    raise FileNotFoundError(f"no such variant: {arg} (not a file, not in {variants_dir})")


def canonical(obj: object) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def build_config(
    dataset: str, manifest: dict, spec: dict, k: int, limit: int | None, harbor: str
) -> dict:
    """Everything that defines the run. No time, path, host or git state: same inputs, same hash."""
    tasks = [t["id"] for t in manifest["tasks"]]
    return {
        "dataset": dataset,
        "dataset_hash": manifest["content_hash"],
        "dataset_source": manifest["source"],
        "tasks": tasks[:limit] if limit else tasks,
        "variant_id": variant_id(spec),
        "agent": spec["agent"],
        "model": spec["model"]["name"],
        "k": k,
        "harbor_version": harbor,
    }


def config_hash(config: dict) -> str:
    return "sha256:" + hashlib.sha256(canonical(config).encode()).hexdigest()


def lab_env(model: str, vid: str, profile: Path = PROFILE) -> dict[str, str]:
    """Environment produced by sourcing the lab profile for `model` (holds the gateway token)."""
    script = f'set -a; source "{profile}"; set +a; env -0'
    # Drop the caller's variables with forwarded prefixes (e.g. from a Claude Code session):
    # only what the profile itself sets may reach the task containers.
    seed = {k: v for k, v in os.environ.items() if not k.startswith(FORWARD_PREFIXES)}
    seed |= {"LAB_MODEL": model, "VARIANT_ID": vid}
    proc = subprocess.run(["bash", "-c", script], capture_output=True, env=seed)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.decode().strip() or "lab profile failed")
    pairs = (e.partition("=") for e in proc.stdout.decode().split("\0") if e)
    return {k: v for k, _, v in pairs}


def agent_env(profile_env: Mapping[str, str], spec: dict, run_id: str, dataset: str) -> tuple:
    """Split the lab profile into (process env with the token, non-secret --ae pairs)."""
    vid = variant_id(spec)
    forwarded = {k: v for k, v in profile_env.items() if k.startswith(FORWARD_PREFIXES)}
    forwarded["OTEL_RESOURCE_ATTRIBUTES"] = (
        f"{resource_attributes(spec)},eval.run_id={run_id},eval.dataset={dataset}"
    )
    forwarded["ANTHROPIC_CUSTOM_HEADERS"] = f"X-Variant-Id: {vid}"
    for key, value in forwarded.items():
        forwarded[key] = value.replace("localhost", CONTAINER_HOST).replace(
            "127.0.0.1", CONTAINER_HOST
        )
    process = {
        "ANTHROPIC_BASE_URL": f"http://{CONTAINER_HOST}:4000",
        "ANTHROPIC_API_KEY": profile_env["LITELLM_MASTER_KEY"],
    }
    return process, forwarded


def harbor_args(config: dict, run_dir: Path, ae: Mapping[str, str]) -> list[str]:
    """Arguments after `harbor` for the job; contains no secret."""
    src = config["dataset_source"]
    args = ["run", "-d", f"{src['dataset']}@{src['digest']}"]
    for task in config["tasks"]:
        args += ["-i", task]
    args += ["-a", config["agent"]["name"], "-m", f"anthropic/{config['model']}"]
    args += ["--ak", f"version={config['agent']['version']}", "-k", str(config["k"])]
    args += ["-n", "1", "-o", str(run_dir), "--job-name", "job", "--yes"]
    for key, value in sorted(ae.items()):
        args += ["--ae", f"{key}={value}"]
    return args


def git_state(root: Path = ROOT) -> dict:
    def git(*a: str) -> str:
        r = subprocess.run(["git", *a], cwd=root, capture_output=True, text=True)
        return r.stdout.strip() if r.returncode == 0 else ""

    return {"sha": git("rev-parse", "HEAD") or "unknown", "dirty": bool(git("status", "--short"))}


def harbor_version(cmd: list[str] = HARBOR_CMD) -> str:
    out = subprocess.run([*cmd, "--version"], capture_output=True, text=True, check=True)
    return out.stdout.strip().splitlines()[-1].strip()


def run_harbor(cmd: list[str], env: Mapping[str, str]) -> int:
    return subprocess.run(cmd, env={**os.environ, **env}).returncode


def start_run(
    dataset: str,
    variant: str,
    k: int,
    limit: int | None = None,
    runs_dir: Path = RUNS_DIR,
    harbor_cmd: list[str] = HARBOR_CMD,
    runner: Callable[[list[str], Mapping[str, str]], int] = run_harbor,
    version_fn: Callable[[], str] | None = None,
    env_fn: Callable[[str, str], dict[str, str]] = lab_env,
    log: Callable[[str], None] = print,
) -> tuple[str, int]:
    """Create runs/<run_id>/, write run.json, run Harbor. Returns (run_id, harbor exit code)."""
    manifest = load_manifest(dataset)
    if content_hash(manifest) != manifest["content_hash"]:
        raise ValueError(f"{dataset}: manifest does not match its content_hash")
    spec = load_spec(resolve_variant(variant))
    if spec["model"]["source"] != "local" or spec["config"]["profile"] != "lab":
        raise ValueError("only local-model variants on the lab profile can run (D11, D12)")
    harbor = (version_fn or (lambda: harbor_version(harbor_cmd)))()
    config = build_config(dataset, manifest, spec, k, limit, harbor)
    chash = config_hash(config)
    vid = config["variant_id"]
    now = datetime.now(UTC)
    base_id = f"{now:%Y%m%dT%H%M%S}-{vid}-{chash[7:13]}"
    run_id, n = base_id, 1
    while (runs_dir / run_id).exists():
        n += 1
        run_id = f"{base_id}-{n}"
    run_dir = runs_dir / run_id
    run_dir.mkdir(parents=True)

    process_env, ae = agent_env(env_fn(config["model"], vid), spec, run_id, dataset)
    args = harbor_args(config, run_dir, ae)
    meta = {
        "run_id": run_id,
        "created_at": now.isoformat(timespec="seconds"),
        "config": config,
        "config_hash": chash,
        "variant": {"id": vid, "name": spec["name"], "profile": spec["config"]["profile"]},
        "git": git_state(),
        "harbor": {"version": harbor, "argv": ["harbor", *args], "job_dir": str(run_dir / "job")},
        "status": "running",
    }
    meta_path = run_dir / "run.json"
    meta_path.write_text(json.dumps(meta, indent=2) + "\n")
    log(f"run {run_id}  config {chash[:19]}  tasks {len(config['tasks'])} x k={k}")
    code = runner([*harbor_cmd, *args], process_env)
    meta |= {
        "status": "done" if code == 0 else "failed",
        "exit_code": code,
        "finished_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    meta_path.write_text(json.dumps(meta, indent=2) + "\n")
    return run_id, code
