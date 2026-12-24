"""
Shared fixtures for the scoring-API tests.

Everything external is faked (Feast, Redis, Kafka) but the model is the real
trained bundle on disk: a scoring test that mocks the model tests arithmetic, not
scoring. `tests/unit/test_aml_scoring.py` learned that the hard way.
"""
import os
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

# Spark refuses to run when its workers use another minor Python version than the driver,
# and by default they use whatever `python3` is on PATH.
os.environ["PYSPARK_PYTHON"] = sys.executable
os.environ["PYSPARK_DRIVER_PYTHON"] = sys.executable

# Services refuse to start without a key. A real one in the environment still wins.
os.environ.setdefault("API_KEY", "test-only-key-0123456789")

REPO = Path(__file__).resolve().parents[1]
MODEL_PATH = REPO / "artifacts" / "aml_lgbm.pkl"

requires_model = pytest.mark.skipif(
    not MODEL_PATH.exists(), reason="trained AML model not present")

def _api_key() -> str:
    # Read the key the service actually configured; hardcoding the default makes
    # the suite fail whenever API_KEY is set in the environment.
    from services.model_serving.src.core.config import settings
    return settings.API_KEY


VALID_API_KEY = _api_key()

# A plain account-to-account transfer in the AML contract.
SAMPLE_TX = {
    "event_time": "2022-09-01T03:17:00",
    "from_bank": "020",
    "from_account": "800104D70",
    "to_bank": "03196",
    "to_account": "800107150",
    "amount_paid": 6794.63,
    "pay_currency": "US Dollar",
    "amount_received": 6794.63,
    "recv_currency": "US Dollar",
    "payment_format": "Reinvestment",
}

# What Feast would return: this account has moved money before.
ACCOUNT_STATES = {
    "020_800104D70": {"out_degree": 40, "out_amount": 200_000.0,
                      "in_degree": 5, "in_amount": 9_000.0,
                      "distinct_receivers": 7, "distinct_senders": 2},
    "03196_800107150": {"out_degree": 3, "out_amount": 1_000.0,
                        "in_degree": 12, "in_amount": 60_000.0,
                        "distinct_receivers": 1, "distinct_senders": 9},
}

QUIET_VELOCITY = {
    "tx_count_1h": 1, "total_amount_1h": 6794.63, "avg_amount_1h": 6794.63,
    "max_amount_1h": 6794.63, "distinct_receivers_1h": 1, "distinct_banks_1h": 1,
    "cross_bank_ratio_1h": 1.0,
    "tx_count_in_1h": 0, "total_amount_in_1h": 0.0, "avg_amount_in_1h": 0.0,
    "distinct_senders_1h": 0, "distinct_sender_banks_1h": 0,
}

# A textbook SCATTER: one account paying many counterparties across many banks.
SCATTER_VELOCITY = {**QUIET_VELOCITY, "tx_count_1h": 40, "distinct_receivers_1h": 25,
                    "distinct_banks_1h": 12, "total_amount_1h": 4_000_000.0}


@pytest.fixture
def serving_app(monkeypatch):
    """
    The real FastAPI app with the real model, wired to fakes for Feast/Redis/Kafka.

    Yields a helper so a test can adjust what the stores return and what the model
    predicts, without reaching into module internals itself.
    """
    from services.model_serving.src.core.config import settings
    from services.model_serving.src.services import (
        ensemble_service, feature_service, inference_service)

    # Serve the artifact on disk, not the registry: the tests must not need MLflow up.
    settings.MODEL_SOURCE = "file"
    settings.AML_MODEL_PATH = str(MODEL_PATH)
    ensemble_service._bundle = None          # force a reload from that source
    inference_service._explainer = None      # SHAP explainer is bound to the model

    state = {"accounts": dict(ACCOUNT_STATES), "velocity": dict(QUIET_VELOCITY)}
    audit_events = []

    monkeypatch.setattr(feature_service, "fetch_account_states",
                        lambda nodes: {n: state["accounts"].get(n, {}) for n in nodes})
    monkeypatch.setattr(feature_service, "get_velocity_features",
                        lambda node: dict(state["velocity"]))
    monkeypatch.setattr(inference_service, "send_fraud_alert",
                        lambda event, **kw: audit_events.append(event))

    from services.model_serving.main import app

    class Harness:
        client = TestClient(app, raise_server_exceptions=False)
        events = audit_events

        def set_velocity(self, velocity):
            state["velocity"] = velocity

        def set_accounts(self, accounts):
            state["accounts"] = accounts

        def force_model_margin(self, margin):
            """
            Swap the model's raw-score margin — the number the decision actually runs on.

            `ensemble_service.py` calls `bundle["model"].predict(X, raw_score=True)`, never
            `predict_proba`: margin decides, probability only displays (see that file's own
            "THREE NUMBERS, THREE JOBS"). A fixture that mocked predict_proba would have no
            effect on the decision at all — the real bug this replaces. The real margin_ranker
            and calibrator stay in place, so a forced margin still goes through the real
            percentile and probability conversion; only the model's own inference is faked.
            """
            model = MagicMock()
            model.predict.return_value = [margin]
            ensemble_service.get_bundle()["model"] = model
            inference_service._explainer = None

        def decide(self, payload=None, api_key=VALID_API_KEY):
            headers = {"X-API-Key": api_key} if api_key else {}
            return self.client.post("/api/v1/decide",
                                    json=payload or SAMPLE_TX, headers=headers)

    yield Harness()

    ensemble_service._bundle = None
    inference_service._explainer = None
