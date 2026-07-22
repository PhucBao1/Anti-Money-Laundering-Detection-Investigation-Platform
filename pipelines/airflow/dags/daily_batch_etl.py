from airflow import DAG
from airflow.providers.docker.operators.docker import DockerOperator
from docker.types import Mount
from datetime import datetime, timedelta
import os

# --- CẤU HÌNH QUAN TRỌNG ---
# DockerOperator chạy lệnh từ Docker Host, nên nó cần đường dẫn TUYỆT ĐỐI
# của thư mục chứa DAGs trên máy tính thật (Host) của bạn.
# Hãy thay đổi đường dẫn này cho đúng với máy của bạn.
#
# Trỏ vào pipelines/spark/ — Spark DUY NHẤT (medallion, JDBC catalog
# "lakehouse"). spark_batch_legacy (REST catalog)
HOST_PIPELINES_PATH = '/home/bao/BaoBao/Project1/pipelines'
# The Spark jobs import libs.schemas.contract (the shared point-in-time row
# order). Mount it too, or spark-submit dies on ModuleNotFoundError.
HOST_LIBS_PATH = '/home/bao/BaoBao/Project1/libs'
# `feast apply` reads feature_views.py and writes the registry back into
# ml/feature_repo/data/, so this mount is read-write.
HOST_ML_PATH = '/home/bao/BaoBao/Project1/ml'

SPARK_IMAGE = 'spark-iceberg-fraud:latest'

default_args = {
    'owner': 'bao_data_engineer',
    'depends_on_past': False,
    'email_on_failure': False,
    'email_on_retry': False,
    'retries': 2,
    'retry_delay': timedelta(minutes=3),
}

with DAG(
    dag_id='fraud_detection_bronze_to_silver_docker',
    default_args=default_args,
    description='Spark ETL via DockerOperator: Clean raw data, save to Iceberg, GX quality gate',
    schedule='0 1 * * *',
    start_date=datetime(2026, 4, 19),
    catchup=False,
    tags=['portfolio', 'spark', 'iceberg', 'docker', 'great-expectations'],
) as dag:

    # Cả 2 task dưới đây import `pipelines.spark.session` — mount cả cây
    # pipelines/ (không chỉ pipelines/spark/) để namespace package đó resolve
    # đúng ở cả 2 nơi, dùng chung 1 mount source.
    pipelines_mount = Mount(
        source=HOST_PIPELINES_PATH,
        target='/opt/workspace/pipelines',
        type='bind',
        read_only=True,
    )
    libs_mount = Mount(
        source=HOST_LIBS_PATH,
        target='/opt/workspace/libs',
        type='bind',
        read_only=True,
    )
    # Read-write: `feast apply` writes the registry into ml/feature_repo/data/.
    ml_mount = Mount(
        source=HOST_ML_PATH,
        target='/opt/workspace/ml',
        type='bind',
        read_only=False,
    )

    common_environment = {
        'AWS_ACCESS_KEY_ID': 'admin',
        'AWS_SECRET_ACCESS_KEY': 'password',
        'AWS_REGION': 'us-east-1',
        'PYTHONPATH': '/opt/workspace',
    }

    # Task 1: Bronze → Silver (medallion CANONICAL — pipelines/spark/bronze_to_silver.py)
    bronze_to_silver_task = DockerOperator(
        task_id='clean_raw_data_to_silver',

        image=SPARK_IMAGE,

        api_version='auto',
        auto_remove='force',  # Tự xóa container sau khi chạy xong để tiết kiệm tài nguyên
        docker_url='unix://var/run/docker.sock',
        network_mode='my_shared_network', # Phải trùng với tên network trong docker-compose.infra.yml

        mount_tmp_dir=False,
        mounts=[pipelines_mount, libs_mount],

        environment=common_environment,

        # --master local[*] vì đang chạy tính toán ngay trong container này.
        # bronze_to_silver.py không nhận CLI args — luôn đọc lại toàn bộ
        # Bronze rồi MERGE INTO theo transaction_id (idempotent).
        command="""
        /opt/spark/bin/spark-submit \
            --master local[*] \
            --conf spark.executor.memory=1g \
            --conf spark.driver.memory=1g \
            --name Airflow_Docker_Fraud_ETL \
            /opt/workspace/pipelines/spark/bronze_to_silver.py
        """,

        # Log hiển thị ra màn hình Airflow
        tty=True,
        retrieve_output=True,
        retrieve_output_path='/tmp/output.txt'
    )

    # Task 2: Great Expectations quality gate — chặn pipeline nếu Silver bẩn.
    # run_gx_validation.py's __main__ tự đọc lakehouse.silver.transactions
    # qua pipelines.spark.session.create_spark_session() — cùng catalog JDBC
    # "lakehouse" mà Task 1 vừa ghi vào, nên validate đúng dữ liệu mới nhất.
    validate_silver_task = DockerOperator(
        task_id='validate_silver_quality',

        image=SPARK_IMAGE,

        api_version='auto',
        auto_remove='force',
        docker_url='unix://var/run/docker.sock',
        network_mode='my_shared_network',

        mount_tmp_dir=False,
        mounts=[pipelines_mount, libs_mount],

        environment=common_environment,

        command="""
        /opt/spark/bin/spark-submit \
            --master local[*] \
            --conf spark.executor.memory=1g \
            --conf spark.driver.memory=1g \
            --name Airflow_GX_Silver_Gate \
            /opt/workspace/pipelines/quality/run_gx_validation.py silver
        """,

        tty=True,
        retrieve_output=True,
        retrieve_output_path='/tmp/gx_output.txt'
    )

    # Task 3: Silver → Gold. Runs only after the quality gate passes: gold carries
    # the point-in-time features the model trains on, and rebuilding them from dirty
    # silver would bake the dirt into the training set.
    gold_features_task = DockerOperator(
        task_id='build_gold_features',

        image=SPARK_IMAGE,

        api_version='auto',
        auto_remove='force',
        docker_url='unix://var/run/docker.sock',
        network_mode='my_shared_network',

        mount_tmp_dir=False,
        mounts=[pipelines_mount, libs_mount],

        environment=common_environment,

        # carries forward.
        command="""
        /opt/spark/bin/spark-submit \
            --master local[*] \
            --conf spark.executor.memory=2g \
            --conf spark.driver.memory=2g \
            --name Airflow_Gold_Incremental \
            /opt/workspace/pipelines/spark/gold_incremental.py
        """,

        tty=True,
        retrieve_output=True,
        retrieve_output_path='/tmp/gold_output.txt'
    )
    validate_gold_task = DockerOperator(
        task_id='validate_gold_quality',

        image=SPARK_IMAGE,

        api_version='auto',
        auto_remove='force',
        docker_url='unix://var/run/docker.sock',
        network_mode='my_shared_network',

        mount_tmp_dir=False,
        mounts=[pipelines_mount, libs_mount],

        environment=common_environment,

        command="""
        /opt/spark/bin/spark-submit \
            --master local[*] \
            --conf spark.executor.memory=1g \
            --conf spark.driver.memory=1g \
            --name Airflow_GX_Gold_Gate \
            /opt/workspace/pipelines/quality/run_gx_validation.py gold
        """,

        tty=True,
        retrieve_output=True,
        retrieve_output_path='/tmp/gx_gold_output.txt'
    )

    # Task 4: Gold → online store..
    #
    # `gold_serving.account_features` held the account history the model consumes —
    # src_outdeg, dst_indeg, src_amt_cum, dst_amt_cum
    #
    # `feast apply` is idempotent and cheap; running it here keeps the registry in
    # step with feature_views.py rather than depending on someone having run it once
    # by hand. `--end-date {{ ts }}` uses the DAG run's logical time, so a backfill
    # materialises the window it is actually backfilling.
    materialize_features_task = DockerOperator(
        task_id='materialize_features_to_redis',

        image=SPARK_IMAGE,

        api_version='auto',
        auto_remove='force',
        docker_url='unix://var/run/docker.sock',
        network_mode='my_shared_network',

        mount_tmp_dir=False,
        mounts=[pipelines_mount, libs_mount, ml_mount],

        environment={**common_environment, 'REDIS_PASSWORD': os.getenv('REDIS_PASSWORD', '')},

        command="""
        cd /opt/workspace/ml/feature_repo && \
        feast apply && \
        feast materialize-incremental {{ ts }}
        """,

        tty=True,
        retrieve_output=True,
        retrieve_output_path='/tmp/feast_output.txt'
    )

    # Task 5: the adjacency table — the access path the investigation API has never had.
    #
    # gold.transaction_features is partitioned by days(event_time), and the investigation API
    # asks it `src_node IN (...) OR dst_node IN (...)`. Iceberg prunes NOTHING — not for want
    # of a node partition, but because of the OR: a file is skippable only when every branch of
    # the predicate rules it out, and an OR across two different columns never can. So every
    # hop read all 28 partitions, 31.9M rows, 2.3 GB from object storage, and a 2-hop
    # neighbourhood scanned the lakehouse twice.
    #
    # account_edges writes each transfer once per endpoint, which turns that OR into a
    # one-column IN, which prunes. It runs AFTER the gold gate, because an adjacency table
    # built from rows that failed validation is an investigation surface built on dirt.
    account_edges_task = DockerOperator(
        task_id='build_account_edges',

        image=SPARK_IMAGE,

        api_version='auto',
        auto_remove='force',
        docker_url='unix://var/run/docker.sock',
        network_mode='my_shared_network',

        mount_tmp_dir=False,
        mounts=[pipelines_mount, libs_mount],

        environment=common_environment,

        command="""
        /opt/spark/bin/spark-submit \
            --master local[*] \
            --conf spark.executor.memory=2g \
            --conf spark.driver.memory=2g \
            --name Airflow_Account_Edges \
            /opt/workspace/pipelines/spark/account_edges.py
        """,

        tty=True,
    )

    (bronze_to_silver_task >> validate_silver_task >> gold_features_task
     >> validate_gold_task >> [materialize_features_task, account_edges_task])