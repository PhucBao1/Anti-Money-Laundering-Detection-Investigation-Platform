"""
The batch DAG must run in an image that can actually run its tasks.

Every task used to declare `image='apache/spark:3.5.1'` and install its Python deps
inline. That image ships Python 3.8; great_expectations 1.x — the version pinned in
the repo — requires 3.9+. `pip install great_expectations` there resolves to a 0.x
release whose API this code does not use, or fails outright. The quality gate had
never run: the first real invocation died on ModuleNotFoundError.

Parsed as text rather than imported, because importing a DAG module needs Airflow.
"""
import re
from pathlib import Path

import pytest

DAGS = Path(__file__).resolve().parents[2] / "pipelines" / "airflow" / "dags"
BATCH = (DAGS / "daily_batch_etl.py").read_text()
RECON = (DAGS / "daily_recon.py").read_text()

SPARK_IMAGE = "spark-iceberg-fraud:latest"


@pytest.mark.parametrize("source", [BATCH, RECON], ids=["batch_etl", "recon"])
def test_spark_tasks_use_the_image_that_has_the_dependencies(source):
    images = re.findall(r"image\s*=\s*(.+)", source)
    assert images, "no DockerOperator declares an image"
    assert all(image.strip().rstrip(",") == "SPARK_IMAGE" for image in images), images
    assert f'SPARK_IMAGE = "{SPARK_IMAGE}"' in source or \
           f"SPARK_IMAGE = '{SPARK_IMAGE}'" in source


@pytest.mark.parametrize("source", [BATCH, RECON], ids=["batch_etl", "recon"])
def test_no_task_installs_its_dependencies_at_run_time(source):
    """
    An inline `pip install` makes every DAG run depend on PyPI being reachable and on
    a resolver picking the same versions the code was written against. Bake them in.
    """
    assert "pip install" not in source


def test_the_image_really_bakes_in_what_the_dag_stopped_installing():
    dockerfile = (Path(__file__).resolve().parents[2] / "pipelines" / "spark" /
                  "docker" / "Dockerfile.spark").read_text()
    requirements = (Path(__file__).resolve().parents[2] / "pipelines" / "spark" /
                    "docker" / "requirements.txt").read_text().lower()

    assert "requirements.txt" in dockerfile
    assert "great_expectations" in requirements or "great-expectations" in requirements
    assert "feast" in requirements
    # The Postgres driver backs the JDBC Iceberg catalog; --packages no longer fetches it.
    assert "postgresql" in dockerfile


def test_the_leakage_gate_runs_before_anything_reads_gold():
    """
    Silver can be clean and gold still carry a target-derived column. The gate that catches
    that is `run_gx_validation.py gold`, and it is worthless unless it runs before ANY consumer
    reads what it is guarding.

    There are two consumers now — Redis, and the adjacency table the investigation API queries
    — so this asserts the PROPERTY (every reader is downstream of the gate) rather than one
    literal chain. The previous version pinned the exact string
    `validate_gold_task >> materialize_features_task`, and adding a second, correctly-ordered
    consumer broke it. A test that fails when the code gets better is a test that will be
    deleted rather than understood.
    """
    assert "run_gx_validation.py gold" in BATCH
    assert "run_gx_validation.py silver" in BATCH

    chain = BATCH[BATCH.index("bronze_to_silver_task >> validate_silver_task"):]
    chain = chain.replace("\n", " ")

    gate = chain.index("validate_gold_task")
    for consumer in ("materialize_features_task", "account_edges_task"):
        assert consumer in chain, f"{consumer} is not wired into the DAG at all"
        assert chain.index(consumer) > gate, (
            f"{consumer} reads gold before the gold quality gate has passed — it would build "
            f"on rows that failed validation")
