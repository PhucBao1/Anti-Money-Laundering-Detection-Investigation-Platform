"""
Weekly retrain of the AML LightGBM, with a gated auto-promotion.

    train -> evaluate_and_register -> notify

Ported from pipelines/airflow_legacy, where this file held the real DAG while the
canonical copy was a zero-byte stub. Four things were wrong with it:
"""
from datetime import datetime, timedelta

from airflow import DAG
from airflow.operators.bash import BashOperator
from airflow.operators.python import PythonOperator

MLFLOW_TRACKING_URI = "http://mlflow:5000"
EXPERIMENT = "aml_lgbm"
MODEL_NAME = "aml_lgbm"

# Promotion gate. A candidate must beat Production on PR-AUC by this margin AND not
# lose more than RECALL_TOLERANCE of recall at the 1% FPR budget. The second
# condition exists because PR-AUC can improve on the easy, high-precision head of
# the curve while the model gets worse exactly where analysts actually operate.
MIN_PR_AUC_IMPROVEMENT = 0.002
RECALL_TOLERANCE = 0.01

default_args = {
    "owner": "bao_ml_engineer",
    "depends_on_past": False,
    "retries": 1,
    "retry_delay": timedelta(minutes=30),
    "email_on_failure": False,
}

TRAIN_CMD = (
    "python -m ml.aml.train_gbm "
    "--end-time '2022-09-08 12:36' "
    f"--mlflow-uri {MLFLOW_TRACKING_URI}"
)


def promotion_decision(new: dict, old: dict) -> tuple[bool, str]:
    """
    Should the candidate replace Production? Pure, so it can be tested without an
    Airflow scheduler or an MLflow server — the gate is the part worth testing.
    """
    pr_gain = new["pr_auc"] - old["pr_auc"]
    recall_loss = old["recall"] - new["recall"]

    if pr_gain < MIN_PR_AUC_IMPROVEMENT:
        return False, f"PR-AUC gain {pr_gain:+.4f} < {MIN_PR_AUC_IMPROVEMENT}"
    if recall_loss > RECALL_TOLERANCE:
        # The case a single headline metric would have waved straight through: a
        # better average-precision curve that catches fewer launderers at the
        # alert budget analysts actually work to.
        return False, f"recall@1%FPR dropped {recall_loss:.4f} > {RECALL_TOLERANCE}"

    return True, f"PR-AUC {pr_gain:+.4f}, recall {new['recall'] - old['recall']:+.4f}"


def _latest_run(client):
    experiment = client.get_experiment_by_name(EXPERIMENT)
    if experiment is None:
        raise RuntimeError(f"MLflow experiment '{EXPERIMENT}' not found — did training run?")

    runs = client.search_runs(experiment_ids=[experiment.experiment_id],
                              order_by=["start_time DESC"], max_results=1)
    if not runs:
        raise RuntimeError(f"no runs in experiment '{EXPERIMENT}'")
    return runs[0]


def evaluate_and_register(**ctx):
    """Register the candidate to Staging, and promote it only if it genuinely wins."""
    import mlflow

    client = mlflow.MlflowClient(tracking_uri=MLFLOW_TRACKING_URI)
    run = _latest_run(client)

    new = {
        "pr_auc": run.data.metrics.get("pr_auc", 0.0),
        "recall": run.data.metrics.get("recall_at_1pct_fpr", 0.0),
    }
    print(f"candidate: PR-AUC={new['pr_auc']:.4f}  recall@1%FPR={new['recall']:.4f}")

    version = mlflow.register_model(model_uri=f"runs:/{run.info.run_id}/model", name=MODEL_NAME)
    client.transition_model_version_stage(MODEL_NAME, version.version, "Staging")
    print(f"registered v{version.version} to Staging")

    production = client.get_latest_versions(MODEL_NAME, stages=["Production"])
    if not production:
        client.transition_model_version_stage(MODEL_NAME, version.version, "Production")
        print(f"no Production model — promoted v{version.version} directly")
        ctx["ti"].xcom_push(key="summary", value={
            "promoted": True, "reason": "first model",
            "new_pr_auc": new["pr_auc"], "new_recall": new["recall"],
        })
        return

    prod_run = client.get_run(production[0].run_id)
    old = {
        "pr_auc": prod_run.data.metrics.get("pr_auc", 0.0),
        "recall": prod_run.data.metrics.get("recall_at_1pct_fpr", 0.0),
    }

    promoted, reason = promotion_decision(new, old)
    if promoted:
        client.transition_model_version_stage(MODEL_NAME, production[0].version, "Archived")
        client.transition_model_version_stage(MODEL_NAME, version.version, "Production")

    print(f"{'PROMOTED' if promoted else 'kept in Staging'}: {reason}")
    ctx["ti"].xcom_push(key="summary", value={
        "promoted": promoted, "reason": reason,
        "new_pr_auc": new["pr_auc"], "prod_pr_auc": old["pr_auc"],
        "new_recall": new["recall"], "prod_recall": old["recall"],
    })


def notify_result(**ctx):
    summary = ctx["ti"].xcom_pull(task_ids="evaluate_and_register", key="summary")
    status = "PROMOTED to Production" if summary["promoted"] else "kept in Staging"

    # Format each number before interpolating it. The old code wrote
    # f"{prod_auc:.4f if prod_auc else 'N/A'}", which is not a format specifier, so
    # this task raised ValueError on every run.
    def fmt(value):
        return f"{value:.4f}" if isinstance(value, (int, float)) else "N/A"

    print(
        f"[retrain_ml_model] weekly retrain complete\n"
        f"  status    : {status}\n"
        f"  reason    : {summary['reason']}\n"
        f"  PR-AUC    : {fmt(summary.get('new_pr_auc'))} "
        f"(production {fmt(summary.get('prod_pr_auc'))})\n"
        f"  recall@1% : {fmt(summary.get('new_recall'))} "
        f"(production {fmt(summary.get('prod_recall'))})"
    )


with DAG(
    dag_id="retrain_ml_model",
    default_args=default_args,
    description="Weekly LightGBM retrain; auto-promote only on a real PR-AUC gain",
    schedule="0 2 * * 0",   # Sunday 02:00 UTC
    start_date=datetime(2026, 1, 1),
    catchup=False,
    tags=["mlops", "retrain", "lightgbm", "aml"],
) as dag:

    train = BashOperator(task_id="train", bash_command=TRAIN_CMD)

    evaluate = PythonOperator(task_id="evaluate_and_register",
                              python_callable=evaluate_and_register)

    notify = PythonOperator(task_id="notify_result", python_callable=notify_result)

    train >> evaluate >> notify