"""
Compose consistency, checked statically.

Every bug this catches was real. `docker-compose.yml` declared its own non-external
`iceberg_net`, so its 24 services — duplicates of the ones in infra.yml and batch.yml
— could not reach the rest of the platform. Kong published its admin port on 8001,
which is also the port scoring-api wanted. Two Dockerfiles healthchecked with `curl`
on a `python:3.10-slim` base that has none, so both containers were permanently
unhealthy.

These run on the YAML, not on a live Docker daemon.
"""
import re
from collections import Counter
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
COMPOSE_DIR = REPO / "platform" / "compose"
COMPOSE_FILES = sorted(COMPOSE_DIR.glob("docker-compose*.yml"))

# The files `make up` composes.
CORE_FILES = ["docker-compose.infra.yml", "docker-compose.apps.yml", "docker-compose.cases.yml"]


def load(path: Path) -> dict:
    return yaml.safe_load(path.read_text()) or {}


def services(path: Path) -> dict:
    return load(path).get("services", {}) or {}


def host_port(spec) -> str | None:
    """The default host port of `127.0.0.1:${NAME:-8000}:8000`."""
    match = re.search(r":-(\d+)\}:\d+", str(spec))
    return match.group(1) if match else None


def test_there_is_no_default_compose_file():
    """
    A bare `docker-compose.yml` is picked up implicitly, and the one that lived here
    silently shadowed the per-concern files with a duplicate stack. The Makefile
    composes explicitly with -f.
    """
    assert not (COMPOSE_DIR / "docker-compose.yml").exists()


def test_core_services_do_not_collide_on_a_host_port():
    used: Counter[str] = Counter()
    owner: dict[str, str] = {}
    collisions = []

    for filename in CORE_FILES:
        for service, spec in services(COMPOSE_DIR / filename).items():
            for port in spec.get("ports", []) or []:
                published = host_port(port)
                if not published:
                    continue
                if used[published]:
                    collisions.append((published, owner[published], service))
                used[published] += 1
                owner.setdefault(published, service)

    assert not collisions, f"host port collisions: {collisions}"


def test_no_service_is_defined_twice_across_the_core_files():
    seen: dict[str, str] = {}
    duplicates = []
    for filename in CORE_FILES:
        for service in services(COMPOSE_DIR / filename):
            if service in seen:
                duplicates.append((service, seen[service], filename))
            seen[service] = filename
    assert not duplicates, f"services defined in two files: {duplicates}"


def test_the_scoring_api_is_part_of_the_app_stack():
    # It used to exist only in dev.yml and staging.yml, so `make up` gave you an
    # ingestion API and nothing to score with.
    assert "scoring-api" in services(COMPOSE_DIR / "docker-compose.apps.yml")


def test_topics_are_created_before_anything_reads_them():
    """
    The Flink job failed on its first submission with
        Failed to get metadata for topics [fraud.decisions.audit]
    because the scoring API had not published to it yet. Auto-creation would have
    masked that, and given the topic the broker's defaults.
    """
    infra = services(COMPOSE_DIR / "docker-compose.infra.yml")
    assert "topics-setup" in infra
    assert infra["topics-setup"]["restart"] == "no", "it runs once and exits"

    makefile = (REPO / "Makefile").read_text()
    assert "topics-setup" in makefile, "`make up` must create the topics"


def test_the_account_state_topic_is_compacted():
    """
    It holds one snapshot per account, not a log of events. Time-based retention would
    silently delete the state of any account that went quiet, and a rebuilt
    materializer would replay one record per transaction rather than one per account.
    """
    script = (REPO / "platform" / "infra" / "kafka" / "create_topics.sh").read_text()

    account_state = script[script.index("create fraud.account.state"):]
    assert "cleanup.policy=compact" in account_state

    # The raw topic is the only thing Flink can rebuild its state from, so it keeps
    # more than the broker default.
    raw = script[script.index("create transactions.raw"):]
    assert "retention.ms=1209600000" in raw.splitlines()[0]


def test_scoring_api_uses_the_online_only_feast_config():
    """
    The default repo declares a Spark offline store. Feast validates the whole
    RepoConfig at FeatureStore() construction, so the scoring container tried to
    import pyspark at startup and crashed — for a store it never reads.
    """
    spec = services(COMPOSE_DIR / "docker-compose.apps.yml")["scoring-api"]
    assert spec["environment"]["FEAST_REPO_PATH"] == "ml/feature_repo/serving"

    serving_config = (REPO / "ml" / "feature_repo" / "serving" / "feature_store.yaml").read_text()
    assert "type: file" in serving_config, "serving must not declare a Spark offline store"
    # Redis runs with --requirepass; without the password every lookup NOAUTHs and
    # every account silently scores as cold.
    assert "password=${REDIS_PASSWORD}" in serving_config


def test_the_scoring_api_can_reach_its_model():
    # /ready loads the bundle. Mounting only ml/ left it failing with
    # "AML model not found at artifacts/aml_lgbm.pkl".
    spec = services(COMPOSE_DIR / "docker-compose.apps.yml")["scoring-api"]
    mounts = " ".join(spec.get("volumes", []))
    assert "artifacts" in mounts


def test_flink_checkpoints_survive_a_restart():
    """
    Flink defaults to keeping checkpoints in the JobManager's heap. The account-state
    aggregate is unbounded keyed state, so every checkpoint would have to fit in
    memory, and a JobManager restart lost all of it — the job would resume from an
    empty aggregate, count an account with 1,240 prior transfers as having one, and
    upsert that into Redis.
    """
    infra = services(COMPOSE_DIR / "docker-compose.infra.yml")

    for name in ("flink-jobmanager", "flink-taskmanager"):
        env = infra[name]["environment"]
        # `-FLINK_PROPERTIES` (leading dash) declared a variable Flink never reads.
        assert "-FLINK_PROPERTIES" not in env, f"{name}: malformed env var name"
        properties = env["FLINK_PROPERTIES"]

        assert "state.backend: rocksdb" in properties, f"{name}: heap state cannot hold 2M accounts"
        assert "state.checkpoints.dir: file:///flink-state/checkpoints" in properties

        mounts = " ".join(str(v) for v in infra[name].get("volumes", []))
        assert "flink-state" in mounts, (
            f"{name}: without the shared volume, recovery finds checkpoint metadata "
            "pointing at state files that are not there")


def test_redis_never_evicts_account_state():
    """
    Two caches, unequal value: velocity carries a 300s TTL and regenerates from the
    next Flink window; account state carries none and holds the model's four
    strongest features. `allkeys-lru` let Redis evict either, silently — and a busy
    account would then be scored as brand new.
    """
    redis = services(COMPOSE_DIR / "docker-compose.infra.yml")["redis"]
    command = redis["command"]

    assert "--maxmemory-policy volatile-ttl" in command, \
        "only keys with a TTL may be evicted, i.e. velocity and never account state"
    assert "--maxmemory 512mb" not in command, \
        "measured ~275 bytes/account; 2.09M accounts need ~0.58 GB before velocity"


def test_kong_does_not_publish_its_admin_api():
    kong = services(COMPOSE_DIR / "docker-compose.apps.yml")["kong"]
    published = {host_port(p) for p in kong.get("ports", []) or []}
    assert "8001" not in published, "Kong's admin API must not be reachable from the host"


@pytest.mark.parametrize("service", ["ingestion-api", "scoring-api"])
def test_the_api_services_probe_readiness_not_liveness(service):
    spec = services(COMPOSE_DIR / "docker-compose.apps.yml")[service]
    test = " ".join(spec["healthcheck"]["test"])

    assert "/ready" in test, "a live process is not necessarily able to serve"
    # python:3.10-slim ships no curl; a curl healthcheck can never pass.
    assert "curl" not in test


@pytest.mark.parametrize("path", sorted(REPO.glob("services/*/Dockerfile")),
                         ids=lambda p: p.parent.name)
def test_dockerfiles_do_not_healthcheck_with_curl(path):
    text = path.read_text()
    if "HEALTHCHECK" not in text:
        pytest.skip("no healthcheck")

    directive = re.search(r"HEALTHCHECK[^\n]*\n?[^\n]*", text).group()
    if "curl" in directive:
        assert re.search(r"install[^\n]*curl", text), (
            f"{path} healthchecks with curl but never installs it — "
            "python:3.10-slim has none, so the container is always unhealthy")


def test_the_makefile_starts_only_the_streaming_path_by_default():
    """
    Airflow alone is six containers plus a Postgres and a Redis, and nothing on the
    streaming path waits for it. `make up` must not drag it in.
    """
    makefile = (REPO / "Makefile").read_text()
    up_block = makefile[makefile.index("\nup:"):makefile.index("\nup-dev:")]

    assert "$(CORE)" in up_block
    assert "$(BATCH)" not in up_block
    assert "$(MONITOR)" not in up_block


def test_the_flink_submitter_gets_every_variable_the_job_requires():
    sql = (REPO / "services" / "streaming_engine" / "core" / "sql").rglob("*.sql")
    required = {name for path in sql for name in re.findall(r"\$\{(\w+)\}", path.read_text())}
    # main.py fills these in itself.
    required -= {"KAFKA_SECURITY_PROTOCOL", "KAFKA_SASL_MECHANISM", "KAFKA_SASL_JAAS_CONFIG"}
    env = services(COMPOSE_DIR / "docker-compose.infra.yml")["flink-job-submitter"]["environment"]
    assert required and required <= set(env), required - set(env)


def test_unsent_audit_events_survive_a_replaced_container():
    volumes = services(COMPOSE_DIR / "docker-compose.apps.yml")["scoring-api"]["volumes"]
    assert any(v.startswith("scoring-data:/app/data") for v in volumes)


def test_topics_are_never_created_by_accident():
    broker = services(COMPOSE_DIR / "docker-compose.infra.yml")["broker"]
    assert broker["environment"]["KAFKA_AUTO_CREATE_TOPICS_ENABLE"] == "false"
