"""
The notebook trains on Kaggle; the platform serves on this machine. They must agree, exactly.

Kaggle cannot import this repo, so the notebook carries its own copy of the feature list. That
copy is the artifact's contract — `feature_columns` in the bundle — and `model_registry.validate`
checks it character by character against `libs/features/aml.py`.

A drift here is expensive in a way nothing else is: the user runs a three-hour fit, downloads the
bundle, and the import refuses it. Or worse — the names line up and the ORDER does not, in which
case nothing refuses anything and the model reads `h_dst_0` where it was trained to read
`h_src_0`, forever, confidently.

So the contract is checked HERE, before anyone spends three hours on it.
"""
import ast
import json
from pathlib import Path

import pytest

from libs.features.aml import (
    CATEGORICAL_COLUMNS,
    FEATURE_COLUMNS,
    GRAPH_COLUMNS,
    GRAPH_FEATURE_COLUMNS,
)

NOTEBOOK = Path(__file__).resolve().parents[2] / "Kaggle" / "aml_v3_gbm_with_graph.ipynb"

pytestmark = pytest.mark.skipif(not NOTEBOOK.exists(), reason="the v3 notebook is not present")


def _constants() -> dict:
    """Evaluate the notebook's list literals without running the notebook."""
    source = "\n".join("".join(c["source"])
                       for c in json.loads(NOTEBOOK.read_text())["cells"]
                       if c["cell_type"] == "code")

    found = {}
    for node in ast.parse(source).body:
        if not isinstance(node, ast.Assign) or not isinstance(node.targets[0], ast.Name):
            continue
        name = node.targets[0].id
        try:
            # The names the model is fit on are literals or concatenations of literals. Anything
            # that needs the interpreter is not a column list and is none of this test's business.
            found[name] = eval(compile(ast.Expression(node.value), "<nb>", "eval"), {}, found)
        except Exception:
            continue
    return found


def test_the_notebook_and_the_platform_build_the_same_27_features():
    nb = _constants()
    assert nb["EDGE_FEATURES"] == FEATURE_COLUMNS, (
        "the notebook's 27 transaction features have drifted from libs/features/aml.py — the "
        "bundle it exports would be refused by the registry, after a three-hour fit")


def test_the_graph_columns_agree_name_for_name_and_in_order():
    """
    The order is not decoration. h_src and h_dst are NOT interchangeable: a mule's sender vector
    and its receiver vector mean opposite things, and a model trained with them swapped would
    score every transaction backwards — with no error, and no way to tell from the output.
    """
    nb = _constants()
    assert nb["EMB_DIM"] == 32
    assert nb["GRAPH_FEATURES"] == GRAPH_COLUMNS
    assert nb["GRAPH_FEATURES"][:32] == [f"h_src_{i}" for i in range(32)]
    assert nb["GRAPH_FEATURES"][32:] == [f"h_dst_{i}" for i in range(32)]


def test_the_notebook_declares_the_91_contract_the_registry_accepts():
    nb = _constants()
    assert nb["MODEL_FEATURES"] == GRAPH_FEATURE_COLUMNS
    assert len(nb["MODEL_FEATURES"]) == 91


def test_the_categoricals_agree():
    nb = _constants()
    assert nb["CATEGORICAL_FEATURES"] == CATEGORICAL_COLUMNS


def test_the_notebook_keeps_the_hyperparameter_that_fixed_the_model():
    """
    min_child_weight=1000 took test PR-AUC from 0.0866 to 0.4802. Losing it in a copy-paste would
    lose the entire result, and the only symptom would be a model that quietly went back to being
    bad — which, before this was understood, looked exactly like "GBMs just do not do better here".
    """
    nb = _constants()
    assert nb["MIN_CHILD_WEIGHT"] == 1000

    # And the budget must exceed what the last fit consumed (3,861 of 4,000), or this run is
    # cut off in the same place and answers nothing.
    assert nb["N_ESTIMATORS"] > 4000
