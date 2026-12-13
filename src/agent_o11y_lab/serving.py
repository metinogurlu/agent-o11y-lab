"""Model manifests for local vllm-metal serving: load, validate, build the `vllm serve` argv."""

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

MANIFEST_DIR = Path(__file__).resolve().parents[2] / "serving" / "models"
_HEX40 = re.compile(r"[0-9a-f]{40}")


@dataclass(frozen=True)
class ModelManifest:
    """One served model: pinned HF source plus vLLM serving settings."""

    name: str
    hf_repo: str
    revision: str
    base_model: str
    license: str
    quant: str
    size_gb: float
    served_name: str
    max_model_len: int
    max_num_batched_tokens: int
    tool_call_parser: str
    reasoning_parser: str
    kv_cache_memory_bytes: int
    extra_flags: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not _HEX40.fullmatch(self.revision):
            raise ValueError(f"{self.name}: revision must be a 40-hex commit hash")
        if "/" in self.served_name or not self.served_name:
            raise ValueError(f"{self.name}: served_name must be non-empty and contain no '/'")
        if self.kv_cache_memory_bytes <= 0 or self.max_model_len <= 0:
            raise ValueError(f"{self.name}: kv_cache_memory_bytes and max_model_len must be > 0")


def load_manifest(name: str, directory: Path = MANIFEST_DIR) -> ModelManifest:
    """Load `<directory>/<name>.yaml` into a validated manifest."""
    path = directory / f"{name}.yaml"
    if not path.is_file():
        raise FileNotFoundError(f"unknown model '{name}' (looked for {path})")
    return ModelManifest(**yaml.safe_load(path.read_text()))


def list_models(directory: Path = MANIFEST_DIR) -> list[str]:
    """Names of all available manifests."""
    return sorted(p.stem for p in directory.glob("*.yaml"))


def vllm_argv(m: ModelManifest, model_path: str, host: str = "127.0.0.1", port: int = 8000):
    """Build the `vllm serve` argument list (without the executable) for a manifest."""
    return [
        "serve",
        model_path,
        "--host",
        host,
        "--port",
        str(port),
        "--served-model-name",
        m.served_name,
        "--max-model-len",
        str(m.max_model_len),
        "--max-num-batched-tokens",
        str(m.max_num_batched_tokens),
        "--kv-cache-memory-bytes",
        str(m.kv_cache_memory_bytes),
        "--enable-auto-tool-choice",
        "--tool-call-parser",
        m.tool_call_parser,
        "--reasoning-parser",
        m.reasoning_parser,
        *m.extra_flags,
    ]
