"""Bundles pickled before the scoring classes moved into fincrime_core still load."""
import pickle
import sys

import joblib
import numpy as np
import pytest

from fincrime_core.scoring import bundle
from fincrime_core.scoring.calibration import Calibrator
from fincrime_core.scoring.gnn_head import GNNHead


@pytest.mark.parametrize("cls,old_path", [
    (Calibrator, "ml.aml.calibration"),
    (GNNHead, "services.model_serving.src.services.gnn_head"),
])
def test_an_old_module_path_resolves_to_the_moved_class(tmp_path, monkeypatch, cls, old_path):
    path = tmp_path / "bundle.pkl"
    with monkeypatch.context() as patch:
        # What pickling looked like before the move.
        patch.setattr(cls, "__module__", old_path)
        patch.setitem(sys.modules, old_path, sys.modules[bundle.LEGACY_MODULES[old_path].__name__])
        path.write_bytes(pickle.dumps({"part": cls.__new__(cls)}))

    before = set(sys.modules)
    assert type(bundle.load(path)["part"]) is cls
    assert set(sys.modules) == before, "the old paths must not stay importable"


def test_a_new_bundle_names_only_the_shared_package(tmp_path):
    path = tmp_path / "bundle.pkl"
    calibrator = Calibrator().fit([0, 1, 0, 1], [0.1, 0.9, 0.2, 0.8])
    joblib.dump({"calibrator": calibrator}, path)

    content = path.read_bytes()
    assert b"fincrime_core.scoring.calibration" in content
    assert not any(old.encode() in content for old in bundle.LEGACY_MODULES)
    np.testing.assert_allclose(bundle.load(path)["calibrator"]([0.9]), calibrator([0.9]))
