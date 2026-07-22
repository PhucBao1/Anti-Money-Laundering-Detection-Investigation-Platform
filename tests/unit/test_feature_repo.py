"""
The gold -> online store seam.

`gold_serving.account_features` holds the account history the model consumes
(src_outdeg, dst_indeg, src_amt_cum, dst_amt_cum). Nothing ever pushed it into
Redis: `feast materialize` appeared only in docstrings. Every scoring request then
missed the online store and fell back to zeros, so an account with forty prior
transfers was scored as if it had never transacted — visible only as a bump in
`feast_errors_total`, and in nothing else.

These tests are static; running the real chain needs Spark, MinIO and a broker.
"""
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
FEATURE_REPO = REPO / "ml" / "feature_repo"
BATCH_DAG = REPO / "pipelines" / "airflow" / "dags" / "daily_batch_etl.py"


def config(path: Path) -> dict:
    # Feast expands ${VAR} at load time; here we only inspect the raw text/structure.
    return yaml.safe_load(path.read_text())


def test_the_batch_dag_materialises_features_after_gold():
    source = BATCH_DAG.read_text()

    assert "feast materialize-incremental" in source
    assert "feast apply" in source, "the registry must track feature_views.py, not a manual run"

    # Order matters: materialising from a half-built gold table pushes stale features.
    # Adjacency does not — the leakage gate sits between them.
    chain = source[source.index("bronze_to_silver_task >>"):]
    assert chain.index("gold_features_task") < chain.index("materialize_features_task")


def test_materialisation_uses_the_dag_runs_logical_time():
    # `{{ ts }}`, not `now()`: a backfill must materialise the window it is
    # backfilling, not whatever today happens to be.
    source = BATCH_DAG.read_text()
    assert "materialize-incremental {{ ts }}" in source


@pytest.mark.parametrize("path", [
    FEATURE_REPO / "feature_store.yaml",
    FEATURE_REPO / "serving" / "feature_store.yaml",
])
def test_the_online_store_authenticates(path):
    # infra.yml starts Redis with `--requirepass`. Without a password, materialize
    # fails with NOAUTH and every online lookup returns nothing.
    assert "password=${REDIS_PASSWORD}" in path.read_text()


def test_the_two_configs_share_a_project_and_registry():
    """
    Serving reads the registry that `feast apply` wrote from the Spark side. A
    different project name or registry path means it reads an empty one.
    """
    batch = config(FEATURE_REPO / "feature_store.yaml")
    serving = config(FEATURE_REPO / "serving" / "feature_store.yaml")

    assert batch["project"] == serving["project"]
    assert (FEATURE_REPO / batch["registry"]).resolve() == \
           (FEATURE_REPO / "serving" / serving["registry"]).resolve()


def test_only_the_batch_config_declares_a_spark_offline_store():
    batch = config(FEATURE_REPO / "feature_store.yaml")
    serving = config(FEATURE_REPO / "serving" / "feature_store.yaml")

    assert batch["offline_store"]["type"] == "spark"
    # Feast validates the whole RepoConfig on construction, so declaring spark here
    # made the scoring container import pyspark at startup, for a store it never reads.
    assert serving["offline_store"]["type"] == "file"


def test_the_spark_image_can_run_feast():
    requirements = (REPO / "pipelines" / "spark" / "docker" / "requirements.txt").read_text()
    assert "feast[spark,redis]" in requirements


def test_the_spark_image_does_not_ship_the_retired_nlp_stack():
    # torch + transformers, ~3 GB, for a model that no longer exists. Nothing under
    # pipelines/ imports either.
    requirements = (REPO / "pipelines" / "spark" / "docker" / "requirements.txt").read_text()
    for line in requirements.splitlines():
        if line.strip().startswith("#"):
            continue
        assert not line.startswith(("torch", "transformers", "argparse"))
