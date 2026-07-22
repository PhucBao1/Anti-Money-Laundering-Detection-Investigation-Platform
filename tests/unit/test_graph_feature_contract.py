"""
Two feature contracts, and the bundle says which one it speaks.

    27 columns  — the transaction and its two accounts' histories.
    91 columns  — the same 27, plus the node embeddings as h_src(32) + h_dst(32).

Both are legitimate. The 27 is what is in Production and what every rollback lands on. The 91
is what the graph signal is worth once a GBM gets to use it instead of a three-layer MLP —
measured: zeroing the embeddings collapses the GraphSAGE head from 0.1963 PR-AUC to 0.0363, and
that same head still loses to LightGBM's 0.4689, because an MLP loses to 3,861 trees on tabular
data.

WHY THE CONTRACT LIVES IN THE ARTIFACT AND NOT IN A CONSTANT
------------------------------------------------------------
A module constant that must be edited whenever the winning model changes is how a 15-feature
.pkl came to be served by code that built 27, and every request 500'd. The bundle declares what
it wants; the registry checks the model against what it declared; and nobody edits code because
a better model showed up.

The failure that must never be silent: a count that lines up while the ORDER does not. The model
would score every transaction against the wrong columns and return a confident number, and
nothing downstream could tell.
"""
import numpy as np
import pytest

from libs.features.aml import (
    EMBEDDING_DIM,
    FEATURE_COLUMNS,
    GRAPH_COLUMNS,
    GRAPH_FEATURE_COLUMNS,
    feature_vector,
)


@pytest.fixture
def features():
    return {name: float(i + 1) for i, name in enumerate(FEATURE_COLUMNS)}


def test_the_two_contracts_are_27_and_91():
    assert len(FEATURE_COLUMNS) == 27
    assert len(GRAPH_COLUMNS) == 2 * EMBEDDING_DIM == 64
    assert len(GRAPH_FEATURE_COLUMNS) == 91
    # The 91 is the 27 with the graph appended — not a reshuffle. A model trained on one order
    # and served on another is the failure this whole module exists to prevent.
    assert GRAPH_FEATURE_COLUMNS[:27] == FEATURE_COLUMNS
    assert GRAPH_FEATURE_COLUMNS[27:] == GRAPH_COLUMNS


def test_the_27_contract_ignores_the_embeddings_entirely(features):
    """
    The model in Production takes 27 features. Handing it embeddings must not widen its vector —
    that is a 91-value list going into a 27-feature model, and LightGBM would raise on every
    request. Which is the GOOD outcome. The bad one is if it silently truncated.
    """
    h = np.arange(EMBEDDING_DIM, dtype=float)
    vector = feature_vector(features, FEATURE_COLUMNS, h_src=h, h_dst=h)

    assert len(vector) == 27
    assert vector == [float(i + 1) for i in range(27)]


def test_the_91_contract_appends_h_src_then_h_dst(features):
    """The ORDER of the two halves is part of the contract, and it is not symmetric: a mule's
    sender vector and its receiver vector mean opposite things."""
    h_src = np.full(EMBEDDING_DIM, 7.0)
    h_dst = np.full(EMBEDDING_DIM, 9.0)

    vector = feature_vector(features, GRAPH_FEATURE_COLUMNS, h_src=h_src, h_dst=h_dst)

    assert len(vector) == 91
    assert vector[:27] == [float(i + 1) for i in range(27)]
    assert vector[27:59] == [7.0] * 32      # h_src
    assert vector[59:91] == [9.0] * 32      # h_dst


def test_a_cold_account_lands_as_zeros_and_still_produces_a_full_vector(features):
    """
    An account with no embedding must be SCORED, not dropped and not 500'd. The trees have a
    learned response to a zero block — and the rules carry the transaction either way.
    """
    vector = feature_vector(features, GRAPH_FEATURE_COLUMNS, h_src=None, h_dst=None)

    assert len(vector) == 91
    assert vector[27:] == [0.0] * 64


def test_a_half_cold_transfer_keeps_the_half_it_has(features):
    """A new account paying an established one. The receiver's embedding is real; only the
    sender's is missing, and only the sender's half goes to zeros."""
    h = np.full(EMBEDDING_DIM, 3.0)
    vector = feature_vector(features, GRAPH_FEATURE_COLUMNS, h_src=None, h_dst=h)

    assert vector[27:59] == [0.0] * 32
    assert vector[59:91] == [3.0] * 32


def test_a_missing_transaction_feature_raises_rather_than_short_changing_the_model(features):
    """
    Silently building a 90-value vector for a 91-feature model is the failure mode this whole
    file exists to prevent: LightGBM would either raise on a shape it can explain, or — if the
    count happened to line up — score against columns shifted by one, forever, confidently.
    """
    del features["log_paid"]
    with pytest.raises(ValueError, match="wants 91 features"):
        feature_vector(features, GRAPH_FEATURE_COLUMNS,
                       h_src=np.zeros(EMBEDDING_DIM), h_dst=np.zeros(EMBEDDING_DIM))


def test_the_registry_accepts_both_contracts_and_nothing_else():
    from services.model_serving.src.services.model_registry import ModelContractError, validate

    class Model:
        def __init__(self, n):
            self.n_features_ = n

    class Ranker:
        def block_rate(self, t):
            return 0.003

    def bundle(columns, n=None):
        return {"model": Model(n if n is not None else len(columns)),
                "feature_columns": list(columns), "threshold": 1.0, "encoders": {},
                "calibrator": object(), "margin_ranker": Ranker(), "margin_threshold": 1.0}

    validate(bundle(FEATURE_COLUMNS), "test")            # 27 — Production today
    validate(bundle(GRAPH_FEATURE_COLUMNS), "test")      # 91 — the graph contract

    # A reordering. The count is right and every name is present, so a count check would pass
    # it — and the model would read `log_recv` where it was trained to read `log_paid`.
    shuffled = [FEATURE_COLUMNS[1], FEATURE_COLUMNS[0], *FEATURE_COLUMNS[2:]]
    with pytest.raises(ModelContractError, match="in count or in order"):
        validate(bundle(shuffled), "test")

    # A contract that is neither.
    with pytest.raises(ModelContractError, match="matches neither"):
        validate(bundle(FEATURE_COLUMNS + ["h_src_0"]), "test")

    # A bundle that disagrees with itself: 91 names, a model built for 27.
    with pytest.raises(ModelContractError, match="disagrees with itself"):
        validate(bundle(GRAPH_FEATURE_COLUMNS, n=27), "test")
