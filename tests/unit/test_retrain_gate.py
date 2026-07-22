"""
The auto-promotion gate.
"""
from pathlib import Path

import pytest

DAG_FILE = Path(__file__).resolve().parents[2] / "pipelines" / "airflow" / "dags" / "retrain_ml_model.py"


@pytest.fixture(scope="module")
def gate():
    """Load only what we need: exec the module's source with Airflow's imports stubbed."""
    source = DAG_FILE.read_text()
    # Everything from the DAG construction onwards needs a scheduler.
    source = source[:source.index("def _latest_run")]
    source = "\n".join(line for line in source.splitlines()
                       if not line.startswith(("from airflow", "import airflow")))

    namespace: dict = {}
    exec(compile(source, str(DAG_FILE), "exec"), namespace)
    return namespace


def test_a_clear_win_is_promoted(gate):
    promoted, reason = gate["promotion_decision"](
        new={"pr_auc": 0.0340, "recall": 0.40},
        old={"pr_auc": 0.0304, "recall": 0.39})
    assert promoted, reason


def test_a_marginal_gain_is_not_promoted(gate):
    # Noise between two runs on the same data should not churn Production.
    promoted, reason = gate["promotion_decision"](
        new={"pr_auc": 0.0305, "recall": 0.40},
        old={"pr_auc": 0.0304, "recall": 0.39})
    assert not promoted
    assert "PR-AUC gain" in reason


def test_a_regression_is_not_promoted(gate):
    promoted, _ = gate["promotion_decision"](
        new={"pr_auc": 0.0200, "recall": 0.45},
        old={"pr_auc": 0.0304, "recall": 0.39})
    assert not promoted


def test_a_pr_auc_win_that_loses_recall_is_rejected(gate):
    """
    The case a single headline metric waves straight through: average precision
    improves on the easy head of the curve while the model catches fewer launderers
    at the 1% false-positive budget analysts actually work to.
    """
    promoted, reason = gate["promotion_decision"](
        new={"pr_auc": 0.0400, "recall": 0.30},   # +0.0096 PR-AUC, -0.09 recall
        old={"pr_auc": 0.0304, "recall": 0.39})
    assert not promoted
    assert "recall@1%FPR dropped" in reason


def test_a_tolerable_recall_dip_still_promotes(gate):
    # A 0.005 dip is within RECALL_TOLERANCE; the PR-AUC gain is real.
    promoted, _ = gate["promotion_decision"](
        new={"pr_auc": 0.0400, "recall": 0.385},
        old={"pr_auc": 0.0304, "recall": 0.390})
    assert promoted


def test_the_gate_reads_pr_auc_not_roc_auc(gate):
    # The retired DAG promoted on roc_auc, which at a 0.07% base rate can improve
    # while the model catches fewer launderers.
    import inspect
    source = inspect.getsource(gate["promotion_decision"])
    assert "roc_auc" not in source
    assert "pr_auc" in source