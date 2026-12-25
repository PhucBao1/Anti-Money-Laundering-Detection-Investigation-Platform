"""Read a model bundle, including ones pickled before the scoring classes moved here."""
from __future__ import annotations

import sys
import threading
from contextlib import contextmanager
from types import ModuleType

import joblib

from fincrime_core.scoring import calibration, gnn_head

# Module paths stored inside existing pickles. Production and every rollback use them.
LEGACY_MODULES = {
    "ml.aml.calibration": calibration,
    "services.model_serving.src.services.gnn_head": gnn_head,
}

_lock = threading.Lock()


@contextmanager
def _legacy_modules():
    """Answer imports of the old paths for the length of one load, then put sys.modules back."""
    with _lock:
        added = {}
        try:
            for name, module in LEGACY_MODULES.items():
                parts = name.split(".")
                for end in range(1, len(parts)):
                    parent = ".".join(parts[:end])
                    if parent not in sys.modules:
                        added[parent] = sys.modules[parent] = ModuleType(parent)
                if name not in sys.modules:
                    added[name] = sys.modules[name] = module
            yield
        finally:
            for name, module in added.items():
                if sys.modules.get(name) is module:
                    del sys.modules[name]


def load(path) -> dict:
    """Unpickle a bundle. Pickles run code, so only load files this platform produced."""
    with _legacy_modules():
        return joblib.load(path)
