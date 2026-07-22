"""
Nightly: rebuild every account's node embedding, and put it where a 4 ms request can read it.

WHY THIS DAG *IS* THE ARCHITECTURE, NOT A CHORE
-----------------------------------------------
GraphSAGE cannot be served the way it is trained. Scoring one payment would message-pass over
2.07M accounts and 22M transfers; nobody holds a payment open for that, and the online path
does not have the graph in front of it anyway. The model is servable only because it
FACTORISES, and it factorises exactly along the seam this DAG sits on:

    embed(x, mp) -> h : one 32-vector per account   depends ONLY on the graph   <- THIS DAG
    score(h, e)  -> a logit                          depends on h and the edge  <- the API

The convolutions run here, nightly. Their output lands in Redis beside the velocity features,
and the scoring API fetches two vectors by account id and runs a 10k-parameter head in numpy.
No graph at request time. No message passing. No PyTorch in the serving image.

THE EMBEDDINGS GO STALE, AND THAT IS WHAT THE SCHEDULE IS FOR
-------------------------------------------------------------
An account that started fanning out to two hundred counterparties this week carries last
month's vector until this runs. That is the price of a sub-5ms graph model, and it is the
standard one. What it must never be is INVISIBLE — `GNN_EMBEDDING_MISSES` counts every lookup
that finds nothing, because if this DAG dies, the best model on the platform switches itself
off while every request keeps returning 200 in 4 ms.

WHAT THIS DAG DOES NOT DO
-------------------------
It does not retrain. The convolution WEIGHTS are frozen — new features, same model. Retraining
is `retrain_ml_model`, weekly, behind a promotion gate. A nightly cron must never be able to
ship a new model, and keeping the two apart is what stops it.
"""
from datetime import datetime, timedelta

from airflow import DAG
from airflow.providers.docker.operators.docker import DockerOperator
from docker.types import Mount

# torch + pyarrow + redis. NOT the Spark image: the convolutions are a tensor job, not a SQL
# one. And not the serving image, which deliberately carries no torch at all.
GNN_IMAGE = 'fraud-gnn:latest'

HOST_ROOT = '/home/bao/BaoBao/Project1'

default_args = {
    'owner': 'bao_ml_engineer',
    'depends_on_past': False,
    'email_on_failure': False,
    # Retry, do not page. A failed run leaves the embeddings a day older, which DEGRADES the
    # graph model — the GBM and the rules keep scoring every transaction regardless. That is a
    # morning problem, not a 3am one.
    'retries': 2,
    'retry_delay': timedelta(minutes=10),
}


def gnn_task(dag, task_id, command, memory='8g'):
    return DockerOperator(
        task_id=task_id,
        image=GNN_IMAGE,
        api_version='auto',
        auto_remove='force',
        docker_url='unix://var/run/docker.sock',
        network_mode='my_shared_network',
        mount_tmp_dir=False,
        mounts=[
            # Read-only: this container RUNS the repo's code, it does not own it. Airflow's own
            # container already took ownership of pipelines/airflow/dags once by mounting it
            # writable, and a container that can rewrite its own source is a container that can
            # rewrite its own source.
            Mount(source=f'{HOST_ROOT}/ml', target='/opt/workspace/ml',
                  type='bind', read_only=True),
            Mount(source=f'{HOST_ROOT}/libs', target='/opt/workspace/libs',
                  type='bind', read_only=True),
            Mount(source=f'{HOST_ROOT}/tools', target='/opt/workspace/tools',
                  type='bind', read_only=True),
            Mount(source=f'{HOST_ROOT}/data', target='/opt/workspace/data',
                  type='bind', read_only=True),
            # artifacts/ is the ONE writable mount: the checkpoint comes in, the embeddings
            # parquet goes out.
            Mount(source=f'{HOST_ROOT}/artifacts', target='/opt/workspace/artifacts',
                  type='bind', read_only=False),
        ],
        environment={
            'PYTHONPATH': '/opt/workspace',
            # `fraud-redis`, never `redis`. data-network is EXTERNAL and shared, and another
            # project already claimed the alias `redis` on it — our services read that project's
            # keyspace for an entire session, with no error raised anywhere.
            'REDIS_HOST': 'fraud-redis',
            'REDIS_PORT': '6379',
            'REDIS_PASSWORD': '{{ var.value.get("REDIS_PASSWORD", "") }}',
        },
        mem_limit=memory,
        command=command,
        tty=True,
        dag=dag,
    )


with DAG(
    dag_id='nightly_gnn_embeddings',
    default_args=default_args,
    description='Recompute GraphSAGE node embeddings and load them into the online store',
    # 03:00, after daily_batch_etl (01:00) has finished writing tonight's gold. Reading gold
    # while the medallion is still writing it embeds a half-built graph — and a half-built
    # graph produces embeddings that are wrong in a way nothing downstream can detect.
    schedule='0 3 * * *',
    start_date=datetime(2024, 1, 1),
    catchup=False,
    # Two of these racing would interleave writes into Redis, and an account would end up
    # holding half of one run's vector and half of another's. Which is still 32 floats, and
    # which the head would score.
    max_active_runs=1,
    tags=['ml', 'gnn', 'online-store'],
) as dag:

    # The convolutions, over the whole graph. Frozen weights, tonight's features.
    refresh = gnn_task(
        dag, 'refresh_embeddings',
        command=(
            'python -m ml.aml.refresh_embeddings '
            '--source /opt/workspace/data/gold_parquet '
            '--checkpoint /opt/workspace/artifacts/aml_graphsage.pt '
            '--meta /opt/workspace/artifacts/aml_gnn_meta.json '
            '--out /opt/workspace/artifacts/aml_gnn_embeddings.parquet'
        ),
        memory='8g',
    )

    # Into Redis, pipelined, with NO TTL. An embedding is not a cache of something else — it IS
    # the value, and it stays correct until this job replaces it. Give it a TTL and the graph
    # model switches itself off in the small hours, one key at a time, while every request
    # keeps succeeding.
    materialize = gnn_task(
        dag, 'materialize_to_redis',
        command=(
            'python tools/materialize_gnn_embeddings.py '
            '--embeddings /opt/workspace/artifacts/aml_gnn_embeddings.parquet'
        ),
        memory='2g',
    )

    # Ask REDIS, not the parquet. That the parquet is correct proves nothing about what the
    # scoring API can see — and "the scoring API can see tonight's numbers" is the only claim
    # this DAG is entitled to make.
    verify = gnn_task(
        dag, 'verify_serving_can_read_them',
        command=(
            'python /opt/workspace/tools/verify_embeddings_in_redis.py'
        ),
        memory='512m',
    )

    refresh >> materialize >> verify
