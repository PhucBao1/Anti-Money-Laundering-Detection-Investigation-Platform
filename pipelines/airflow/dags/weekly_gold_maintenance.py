"""
Weekly: rebuild gold exactly, then compact and expire.

The nightly DAG runs gold INCREMENTALLY (gold_incremental.py) — cheap, but it carries
`distinct_receivers`/`distinct_senders` forward rather than recomputing them, because
distinct is not additive across days. Once a week the full recompute restores exact
counts, and it also acts as a backstop: if the incremental state and the features table
ever drift, this reconciles them from silver, the source of truth.

Then maintenance: rewrite the small merge-on-read files into target-sized ones and
expire snapshots older than a week, so metadata and object storage stay bounded.

Ordering is load-bearing — expiry deletes files that compaction has just made
unreferenced, so it must run after compaction, never before.
"""
from datetime import datetime, timedelta

from airflow import DAG
from airflow.providers.docker.operators.docker import DockerOperator
from docker.types import Mount

SPARK_IMAGE = 'spark-iceberg-fraud:latest'

HOST_PIPELINES_PATH = '/home/bao/BaoBao/Project1/pipelines'
HOST_LIBS_PATH = '/home/bao/BaoBao/Project1/libs'

default_args = {
    'owner': 'bao_data_engineer',
    'depends_on_past': False,
    'email_on_failure': False,
    'retries': 1,
    'retry_delay': timedelta(minutes=10),
}


def spark_task(dag, task_id, script, name, driver_memory='2g'):
    return DockerOperator(
        task_id=task_id,
        image=SPARK_IMAGE,
        api_version='auto',
        auto_remove='force',
        docker_url='unix://var/run/docker.sock',
        network_mode='my_shared_network',
        mount_tmp_dir=False,
        mounts=[
            Mount(source=HOST_PIPELINES_PATH, target='/opt/workspace/pipelines',
                  type='bind', read_only=True),
            Mount(source=HOST_LIBS_PATH, target='/opt/workspace/libs',
                  type='bind', read_only=True),
        ],
        environment={
            'AWS_ACCESS_KEY_ID': 'admin',
            'AWS_SECRET_ACCESS_KEY': 'password',
            'AWS_REGION': 'us-east-1',
            'PYTHONPATH': '/opt/workspace',
        },
        command=f"""
        /opt/spark/bin/spark-submit \
            --master local[*] \
            --conf spark.driver.memory={driver_memory} \
            --name {name} \
            /opt/workspace/pipelines/spark/{script}
        """,
        tty=True,
        dag=dag,
    )


with DAG(
    dag_id='weekly_gold_maintenance',
    default_args=default_args,
    description='Full gold rebuild (exact distinct counts) + Iceberg compaction + snapshot expiry',
    schedule='0 3 * * 0',   # Sundays 03:00, after the nightly batch
    start_date=datetime(2026, 4, 19),
    catchup=False,
    tags=['maintenance', 'iceberg', 'spark'],
) as dag:
    rebuild = spark_task(dag, 'full_gold_rebuild', 'gold_features.py',
                         'Airflow_Gold_Full_Rebuild', driver_memory='3g')
    compact = spark_task(dag, 'compact_tables', 'maintenance/compact_tables.py',
                         'Airflow_Compact_Tables')
    expire = spark_task(dag, 'expire_snapshots', 'maintenance/expire_snapshots.py',
                        'Airflow_Expire_Snapshots')

    rebuild >> compact >> expire
