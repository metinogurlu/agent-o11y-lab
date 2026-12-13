"""Static checks of the telemetry compose file (no Docker needed)."""

import re
from pathlib import Path

import pytest
import yaml

COMPOSE = Path(__file__).parent.parent / "deploy" / "compose" / "docker-compose.yml"
SERVICES = yaml.safe_load(COMPOSE.read_text())["services"]


@pytest.mark.parametrize("name", SERVICES)
def test_image_pinned_by_digest(name: str) -> None:
    assert re.search(r"@sha256:[0-9a-f]{64}$", SERVICES[name]["image"])


@pytest.mark.parametrize("name", SERVICES)
def test_ports_bound_to_loopback(name: str) -> None:
    for port in SERVICES[name].get("ports", []):
        assert str(port).startswith("127.0.0.1:"), port


@pytest.mark.parametrize("name", SERVICES)
def test_mem_limit_present(name: str) -> None:
    assert "mem_limit" in SERVICES[name]


@pytest.mark.parametrize("name", SERVICES)
def test_no_literal_secrets(name: str) -> None:
    env = SERVICES[name].get("environment", {})
    for key, value in env.items():
        if re.search(r"PASSWORD|SECRET|TOKEN|KEY", key):
            assert str(value).startswith("${") and ":?" in str(value), key
