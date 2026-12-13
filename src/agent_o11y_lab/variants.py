"""Variant specs: normalise a YAML file and derive the stable `variant.id`."""

import hashlib
import json
from pathlib import Path

import yaml

ID_LENGTH = 10
REQUIRED = ("schema", "name", "agent", "model", "serving", "gateway", "config")


def load_spec(path: Path) -> dict:
    """Parse a variant YAML file and check the top-level fields."""
    spec = yaml.safe_load(Path(path).read_text())
    if not isinstance(spec, dict):
        raise ValueError(f"{path}: expected a mapping")
    missing = [k for k in REQUIRED if k not in spec]
    if missing:
        raise ValueError(f"{path}: missing fields: {', '.join(missing)}")
    return spec


def canonical_json(spec: dict) -> str:
    """Key order and whitespace independent serialisation."""
    return json.dumps(spec, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def variant_id(spec: dict) -> str:
    """Short stable hash of the normalised spec."""
    return hashlib.sha256(canonical_json(spec).encode()).hexdigest()[:ID_LENGTH]


def resource_attributes(spec: dict) -> str:
    """OTEL_RESOURCE_ATTRIBUTES value tagging signals with variant and profile."""
    profile = spec["config"]["profile"]
    return f"variant.id={variant_id(spec)},profile={profile}"
