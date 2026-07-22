"""
Chaos: the model is missing, corrupt, or simply the WRONG model.

Here the service must NOT limp along. A fraud decision without the model is not a
degraded decision, it is a guess — and rules alone can only ever escalate to REVIEW,
so every transaction would be approved. Failing loudly is the safe behaviour.

The last test is the one that would have saved an afternoon: a model whose feature
count does not match the features this service builds must be rejected at LOAD, not
discovered by the first customer whose payment 500s.
"""
import numpy as np
import pytest

from libs.features.aml import FEATURE_COLUMNS
from ml.aml.calibration import Calibrator, MarginRanker
from services.model_serving.src.core.config import settings
from services.model_serving.src.services import ensemble_service
from services.model_serving.src.services.model_registry import ModelContractError


class StaleModel:
    """The pre-velocity model: 15 features where the code now builds 27."""
    n_features_ = len(FEATURE_COLUMNS) - 12


class RightCountModel:
    n_features_ = len(FEATURE_COLUMNS)


def _bundle(model, **extra) -> dict:
    """
    A bundle complete enough to reach the check under test, and no more.

    `margin_ranker`/`margin_threshold` are REQUIRED_KEYS now (model_registry.py) — without
    them a bundle could only decide on the calibrated probability, the scale that saturates.
    A real (not mocked) MarginRanker: these bundles get joblib-dumped to disk and reloaded,
    the same round trip the real service does, and a MagicMock does not survive that.
    `margin_threshold=4.8` on this grid blocks ~2% of it — present, and under
    BLOCK_RATE_CEILING, so validate()'s own sanity check on the threshold passes too.
    """
    margin_ranker = MarginRanker(np.linspace(-5.0, 5.0, 100))
    return {"model": model, "threshold": 0.02, "encoders": {},
            "calibrator": Calibrator(negative_rate=1.0),
            "margin_ranker": margin_ranker, "margin_threshold": 4.8, **extra}


@pytest.fixture(autouse=True)
def _file_source(monkeypatch):
    monkeypatch.setattr(settings, "MODEL_SOURCE", "file")
    ensemble_service._bundle = None
    yield
    ensemble_service._bundle = None


def test_a_missing_model_raises_rather_than_scoring(monkeypatch):
    monkeypatch.setattr(settings, "AML_MODEL_PATH", "/nonexistent/aml_lgbm.pkl")
    with pytest.raises(ModelContractError, match="no model at"):
        ensemble_service.get_bundle()


def test_an_empty_model_file_raises(monkeypatch, tmp_path):
    empty = tmp_path / "aml_lgbm.pkl"
    empty.write_bytes(b"")
    monkeypatch.setattr(settings, "AML_MODEL_PATH", str(empty))
    with pytest.raises(ModelContractError, match="no model at"):
        ensemble_service.get_bundle()


def test_a_bundle_without_its_encoders_raises(monkeypatch, tmp_path):
    import joblib
    # A model without its encoder vocabulary silently encodes every category to -1.
    path = tmp_path / "aml_lgbm.pkl"
    joblib.dump({"model": object(), "threshold": 0.2}, path)
    monkeypatch.setattr(settings, "AML_MODEL_PATH", str(path))

    with pytest.raises(ModelContractError, match="missing"):
        ensemble_service.get_bundle()


def test_a_model_built_for_different_features_is_refused(monkeypatch, tmp_path):
    """
    The real outage: the artifact on disk was a 15-feature model while the code built
    27 features. Nothing checked, so /decide returned 500 for every transaction until
    someone read the container logs.

    Worse is the near miss this also guards: if the counts happened to agree but the
    ORDER did not, the model would score every transaction against the wrong columns
    and return confident nonsense that nothing downstream could detect.
    """
    import joblib

    path = tmp_path / "aml_lgbm.pkl"
    # The bundle must self-declare the 15 columns its own model was built for (validate()
    # checks the DECLARED contract against the known 27/91, not the model's n_features_
    # directly) — 15 matches neither, which is exactly the stale-model scenario.
    joblib.dump(_bundle(StaleModel(), feature_columns=FEATURE_COLUMNS[:15]), path)
    monkeypatch.setattr(settings, "AML_MODEL_PATH", str(path))

    with pytest.raises(ModelContractError, match="matches neither"):
        ensemble_service.get_bundle()


def test_a_reordered_feature_list_is_refused(monkeypatch, tmp_path):
    import joblib

    path = tmp_path / "aml_lgbm.pkl"
    joblib.dump(_bundle(RightCountModel(),
                        feature_columns=list(reversed(FEATURE_COLUMNS))), path)
    monkeypatch.setattr(settings, "AML_MODEL_PATH", str(path))

    with pytest.raises(ModelContractError, match="matches neither"):
        ensemble_service.get_bundle()


def test_a_bundle_without_its_calibrator_raises(monkeypatch, tmp_path):
    """
    The threshold is a point on the CALIBRATED scale. A bundle carrying one without the
    other cannot be served: the service would compare a raw score (which tops out near
    0.28 here) against a calibrated threshold (1.4%) and block almost everything.
    """
    import joblib

    path = tmp_path / "aml_lgbm.pkl"
    joblib.dump({"model": RightCountModel(), "threshold": 0.02, "encoders": {}}, path)
    monkeypatch.setattr(settings, "AML_MODEL_PATH", str(path))

    with pytest.raises(ModelContractError, match="calibrator"):
        ensemble_service.get_bundle()
