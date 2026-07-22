"""
Names on a shared network.

`data-network` is EXTERNAL — it is `my_shared_network`, and this platform does not own it.
Whatever else the developer is running sits on it too.

Another project's Redis registered the DNS alias `redis` there. So did ours. Two containers
answered to one name, Docker's embedded DNS handed our services whichever it felt like, and
it handed them the other project's.

Nothing failed. Redis was up. It authenticated. It answered every command. It simply had
none of our keys — so every account came back with no history, every velocity rule went
quiet, and the model scored every transaction as a brand-new account. A money mule seeded
with 1,400 outgoing transfers across 30 banks was APPROVED, and the platform logged nothing
at all. The only reason anyone found out is that an E2E test asserted it should not be.

There is no runtime check that catches this: a wrong Redis and an empty Redis are the same
Redis. It has to be caught in the compose file, which is what this does.
"""
import re
from pathlib import Path

import pytest
import yaml

COMPOSE = Path(__file__).resolve().parents[2] / "platform" / "compose"

# Names generic enough that another project on a shared network will plausibly claim them.
# A service of ours reachable under one of these is a service that can be silently swapped.
CONTESTED = {"redis", "postgres", "kafka", "broker", "minio", "mlflow", "grafana",
             "prometheus", "zookeeper", "elasticsearch", "mongo", "mysql"}


def _services(name: str) -> dict:
    with open(COMPOSE / name) as fh:
        return yaml.safe_load(fh).get("services", {}) or {}


def _aliases(service: dict) -> set[str]:
    networks = service.get("networks")
    if isinstance(networks, dict):
        out = set()
        for spec in networks.values():
            if isinstance(spec, dict):
                out |= set(spec.get("aliases", []))
        return out
    return set()


def test_the_platform_is_on_a_network_it_does_not_own():
    """The premise. If this ever stops being true, the rest of this file is unnecessary."""
    with open(COMPOSE / "docker-compose.apps.yml") as fh:
        networks = yaml.safe_load(fh)["networks"]
    net = networks["data-network"]
    assert net.get("external") is True
    assert net.get("name") == "my_shared_network"


def test_redis_answers_to_a_name_only_this_platform_uses():
    redis = _services("docker-compose.infra.yml")["redis"]
    assert "fraud-redis" in _aliases(redis), (
        "redis has no platform-specific alias. On a shared network, the container's own "
        "name `redis` is not ours to rely on — another project already took it, and our "
        "services read ITS keyspace for an entire debugging session without one error.")


@pytest.mark.parametrize("compose_file", ["docker-compose.apps.yml",
                                          "docker-compose.dev.yml",
                                          "docker-compose.staging.yml"])
def test_no_service_addresses_redis_by_the_contested_name(compose_file):
    """
    The alias is only half of it. Every consumer has to actually USE it — a service still
    pointed at REDIS_HOST=redis reaches whichever container the DNS picks, alias or no alias.
    """
    for name, service in _services(compose_file).items():
        env = service.get("environment") or {}
        pairs = (dict(e.split("=", 1) for e in env if "=" in e)
                 if isinstance(env, list) else {k: str(v) for k, v in env.items()})

        host = pairs.get("REDIS_HOST")
        if host is None:
            continue
        assert host not in CONTESTED, (
            f"{compose_file}: {name} reaches Redis at '{host}', a name any other project on "
            f"my_shared_network can claim. Use the platform-specific alias (fraud-redis).")


def test_the_env_file_agrees():
    """
    .env is what the HOST-side tools read — the E2E seeder, the demo injector. If it still
    says `redis`, they write the mule's state into someone else's database and the platform
    reads an empty one, which is a failure mode that looks exactly like "the model is bad".
    """
    text = (Path(__file__).resolve().parents[2] / ".env").read_text()
    match = re.search(r"^REDIS_HOST=(.+)$", text, re.M)
    assert match, "REDIS_HOST is not set in .env"
    assert match.group(1).strip() not in CONTESTED


def test_the_host_port_is_not_hardcoded():
    """
    The same lesson, one layer down: `6379:6379` means the platform refuses to start
    whenever anything else on the machine owns 6379 — which, on the machine this was
    written on, was the same other project. A host port is not ours to assume either.
    """
    redis = _services("docker-compose.infra.yml")["redis"]
    published = [str(p) for p in redis.get("ports", [])]
    assert any("${REDIS_HOST_PORT" in p for p in published), (
        f"redis publishes {published}; the host port must be overridable")
