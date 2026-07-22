"""
Daily reconciliation DAG.
Triggers at 01:00 UTC — after midnight when fraud labels are confirmed in Silver layer.
Runs pipelines/spark/daily_reconciliation.py for the previous day's decisions.

Uses the same DockerOperator pattern as daily_batch_etl (spins apache/spark,
mounts the pipelines/ tree, PYTHONPATH=/opt/workspace) so it runs on the same
single `lakehouse` JDBC catalog as every other Spark job.
"""

from datetime import datetime, timedelta

from airflow import DAG
from airflow.providers.docker.operators.docker import DockerOperator
from docker.types import Mount

# Host path to the pipelines/ tree, bind-mounted into the ephemeral Spark
# container (same convention as daily_batch_etl).
HOST_PIPELINES_PATH = '/home/bao/BaoBao/Project1/pipelines'
# The Spark jobs import libs.schemas.contract (the shared point-in-time row
# order). Mount it too, or spark-submit dies on ModuleNotFoundError.
HOST_LIBS_PATH = '/home/bao/BaoBao/Project1/libs'

# pipelines/spark/docker/Dockerfile.spark — Iceberg, hadoop-aws and the Postgres
# JDBC driver are baked in; see daily_batch_etl for why apache/spark:3.5.1 is unusable.
SPARK_IMAGE = "spark-iceberg-fraud:latest"

default_args = {
    "owner":            "bao_data_engineer",
    "depends_on_past":  False,
    "retries":          2,
    "retry_delay":      timedelta(minutes=10),
    "email_on_failure": False,
}

with DAG(
    dag_id="daily_recon",
    default_args=default_args,
    description="Reconcile model decisions vs confirmed fraud labels",
    schedule_interval="0 1 * * *",
    start_date=datetime(2026, 1, 1),
    catchup=False,
    tags=["reconciliation", "mlops", "de"],
) as dag:

    run_recon = DockerOperator(
        task_id="run_reconciliation",
        image=SPARK_IMAGE,
        api_version="auto",
        auto_remove="force",
        docker_url="unix://var/run/docker.sock",
        network_mode="my_shared_network",
        mount_tmp_dir=False,
        mounts=[
            Mount(
                source=HOST_PIPELINES_PATH,
                target="/opt/workspace/pipelines",
                type="bind",
                read_only=True,
            ),
            Mount(
                source=HOST_LIBS_PATH,
                target="/opt/workspace/libs",
                type="bind",
                read_only=True,
            ),
        ],
        environment={
            "AWS_ACCESS_KEY_ID": "admin",
            "AWS_SECRET_ACCESS_KEY": "password",
            "AWS_REGION": "us-east-1",
            "PYTHONPATH": "/opt/workspace",
        },
        command="""
        /opt/spark/bin/spark-submit \
            --master local[*] \
            --name Airflow_Daily_Reconciliation \
            /opt/workspace/pipelines/spark/daily_reconciliation.py {{ ds }}
        """,
        tty=True,
    )

    run_recon
