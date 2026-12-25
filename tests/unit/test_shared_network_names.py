"""The platform runs on its own Docker network and publishes nothing beyond the local machine.

It once shared a network with another project that also had a `redis`. Services read that one, found
no account history, and approved a known mule without logging an error.
"""
import re
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
COMPOSE_FILES = sorted((REPO / "platform" / "compose").glob("docker-compose*.yml"))


def _load(path: Path) -> dict:
    return yaml.safe_load(path.read_text())


@pytest.mark.parametrize("path", COMPOSE_FILES, ids=lambda p: p.name)
def test_every_network_belongs_to_the_platform(path):
    for name, spec in (_load(path).get("networks") or {}).items():
        assert not (spec or {}).get("external"), f"{name} may be shared with another project"
        assert spec["name"] == "fincrime-platform"


@pytest.mark.parametrize("path", COMPOSE_FILES, ids=lambda p: p.name)
def test_ports_are_overridable_and_bound_to_this_machine(path):
    for name, service in _load(path)["services"].items():
        for port in service.get("ports", []):
            assert re.match(r"127\.0\.0\.1:\$\{[A-Z_0-9]+:-\d+\}:\d+", port), f"{name}: {port}"


@pytest.mark.parametrize("path", COMPOSE_FILES, ids=lambda p: p.name)
def test_no_container_name_can_clash_with_another_project(path):
    for name, service in _load(path)["services"].items():
        assert "container_name" not in service, name


def test_host_tools_reach_redis_through_the_published_port():
    text = (REPO / ".env.example").read_text()
    assert re.search(r"^REDIS_HOST=localhost$", text, re.M)
