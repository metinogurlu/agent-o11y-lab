"""Versioned, immutable eval datasets (evals/datasets/<name>@<version>/manifest.yaml)."""

import hashlib
import json
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
DATASETS_DIR = ROOT / "evals" / "datasets"
LEDGER = "published.txt"


def parse_ref(ref: str) -> tuple[str, str]:
    """Split 'bench@v1' into ('bench', 'v1')."""
    name, sep, version = ref.partition("@")
    if not (sep and name and version):
        raise ValueError(f"dataset must look like name@version, got {ref!r}")
    return name, version


def load_manifest(ref: str, datasets_dir: Path | None = None) -> dict:
    """Load and validate the manifest of a dataset ref such as bench@v1."""
    parse_ref(ref)
    path = (datasets_dir or DATASETS_DIR) / ref / "manifest.yaml"
    if not path.is_file():
        raise FileNotFoundError(f"no such dataset: {ref} ({path})")
    manifest = yaml.safe_load(path.read_text())
    for key in ("name", "version", "source", "tasks", "content_hash"):
        if key not in manifest:
            raise ValueError(f"{path}: missing field {key}")
    if f"{manifest['name']}@{manifest['version']}" != ref:
        raise ValueError(f"{path}: name/version do not match the directory {ref}")
    return manifest


def content_hash(manifest: dict) -> str:
    """sha256 of the canonical JSON of the whole manifest except `content_hash` itself."""
    body = {k: v for k, v in manifest.items() if k != "content_hash"}
    text = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(text.encode()).hexdigest()


def read_ledger(datasets_dir: Path | None = None) -> dict[str, str]:
    """Published versions: ref -> hash, one `ref hash` pair per line."""
    path = (datasets_dir or DATASETS_DIR) / LEDGER
    pairs = (line.split() for line in path.read_text().splitlines() if line.strip())
    return {p[0]: p[1] for p in pairs} if path.is_file() else {}


def _hash_at_ref(path: Path, base_ref: str, cwd: Path) -> str | None:
    """content_hash of the manifest as of git ref `base_ref`, or None if absent there."""
    shown = subprocess.run(
        ["git", "show", f"{base_ref}:./{path.relative_to(cwd).as_posix()}"],
        cwd=cwd,
        capture_output=True,
        text=True,
    )
    if shown.returncode != 0:
        return None
    return (yaml.safe_load(shown.stdout) or {}).get("content_hash")


def check(datasets_dir: Path | None = None, base_ref: str | None = None) -> list[str]:
    """Problems found in the dataset tree; empty means every published version is intact.

    Each manifest must hash to its own `content_hash`, match the committed ledger and, when
    `base_ref` is given, match the hash it had on that git ref.
    """
    datasets_dir = datasets_dir or DATASETS_DIR
    errors: list[str] = []
    ledger = read_ledger(datasets_dir)
    dirs = sorted(p.name for p in datasets_dir.glob("*@*") if p.is_dir())
    for ref in sorted(set(ledger) - set(dirs)):
        errors.append(f"{ref}: published but its directory is missing")
    for ref in dirs:
        try:
            manifest = load_manifest(ref, datasets_dir)
        except (ValueError, FileNotFoundError) as e:
            errors.append(str(e))
            continue
        actual = content_hash(manifest)
        if manifest["content_hash"] != actual:
            errors.append(f"{ref}: content_hash is {manifest['content_hash']}, content is {actual}")
        if ref not in ledger:
            errors.append(f"{ref}: not listed in {LEDGER} (publish = add `{ref} {actual}`)")
        elif ledger[ref] != actual:
            errors.append(f"{ref}: published as {ledger[ref]} but content is {actual}")
        if base_ref:
            old = _hash_at_ref(datasets_dir / ref / "manifest.yaml", base_ref, datasets_dir)
            if old and old != manifest["content_hash"]:
                errors.append(
                    f"{ref}: changed since {base_ref} ({old} -> {manifest['content_hash']})"
                )
    return errors
