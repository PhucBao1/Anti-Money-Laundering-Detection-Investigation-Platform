"""
Where the two models meet, and where the graph model quietly switches itself off.

Serving carries a GBM and a GraphSAGE head. Neither of the two failure modes here raises:

  * a blend that reads the wrong scale scores every transaction, forever, with a number that
    is in [0, 1] and therefore looks entirely reasonable;
  * a missing embedding falls back to the zero vector — correctly — and the GNN simply stops
    contributing, while latency, status code and response shape all stay exactly the same.

The second one is why `GNN_EMBEDDING_MISSES` exists. If the nightly materialisation dies, the
best model on this platform turns off and nothing else changes.
"""
import numpy as np
import pytest

from fincrime_core.scoring.calibration import MarginRanker


class FakeHead:
    """The real interface, arithmetic simple enough to assert against by hand."""

    hidden = 32
    numeric = ["log_paid"]
    encoders = {}

    @property
    def zero_embedding(self):
        return np.zeros(self.hidden)

    def margin(self, h_src, h_dst, features):
        # A cold account (both vectors zero) therefore scores exactly 0.0 — which is what
        # makes the fallback observable in the assertions below.
        return float(h_src.sum() + h_dst.sum())


@pytest.fixture
def ensemble(monkeypatch):
    import model_serving.services.ensemble_service as module

    from fincrime_core.features.aml import FEATURE_COLUMNS

    rng = np.random.default_rng(0)
    bundle = {
        "model": _Trees(),
        "calibrator": _Flat(),
        "margin_ranker": MarginRanker(np.sort(rng.normal(0, 5, 10_000))),
        "encoders": {},
        # The 27-feature contract — what is in Production, and what every rollback lands on. A
        # bundle without this key is not a bundle the registry would ever have let through, so a
        # fixture without it is testing a shape that cannot exist.
        "feature_columns": list(FEATURE_COLUMNS),
        "gnn": {
            "head": FakeHead(),
            "margin_ranker": MarginRanker(np.sort(rng.normal(0, 5, 10_000))),
            "blend_weight_gbm": 0.35,
            "ensemble_threshold": 0.9,
        },
    }
    # The real 27 columns: feature_vector() reads every one of them, and a fixture that
    # short-changed it would be testing a different function than the one that ships.
    from fincrime_core.features.aml import FEATURE_COLUMNS
    features = {name: 1.0 for name in FEATURE_COLUMNS}

    monkeypatch.setattr(module, "get_bundle", lambda: bundle)
    monkeypatch.setattr(module, "model_features", lambda tx, fb: dict(features))
    monkeypatch.setattr(module, "evaluate_rules", lambda tx, f, v: (0.0, []))
    return module, bundle


class _Trees:
    def predict(self, X, raw_score=False):
        return np.array([2.0])


class _Flat:
    def predict_one(self, p):
        return 0.001


class _Transaction:
    sender_node = "66_MULE_OUT"
    receiver_node = "77_MULE_IN"


def _embeddings(monkeypatch, module, warm):
    monkeypatch.setattr(module, "get_embeddings",
                        lambda *nodes: tuple(np.full(32, 0.1) if warm else None
                                             for _ in nodes))


def test_the_blend_is_a_weighted_average_of_two_percentiles(ensemble, monkeypatch):
    """
    Percentiles, not margins. LightGBM's margins reach 338 and the graph head's are single
    digits — averaging them raw would hand every decision to the tree, not because it is the
    better model but because it is the louder one. Percentiles put both on the same scale,
    which is also the only reason a GBM-only bundle and an ensemble bundle can share one
    threshold and one line in classify().
    """
    module, bundle = ensemble
    _embeddings(monkeypatch, module, warm=True)

    result = module.compute_final_risk(_Transaction(), {})

    gbm_pct = bundle["margin_ranker"].predict_one(result["model_margin"])
    gnn_pct = bundle["gnn"]["margin_ranker"].predict_one(result["gnn_margin"])
    w = bundle["gnn"]["blend_weight_gbm"]

    assert result["gbm_risk"] == pytest.approx(gbm_pct)
    assert result["gnn_risk"] == pytest.approx(gnn_pct)
    assert result["model_risk"] == pytest.approx(w * gbm_pct + (1 - w) * gnn_pct)
    assert 0.0 <= result["model_risk"] <= 1.0


def test_a_missing_embedding_falls_back_to_the_zero_vector_and_still_scores(ensemble, monkeypatch):
    """
    A cold account must be SCORED, not dropped and not 500'd. The zero vector is exactly what
    the network saw for every node absent from the training graph, so it has a learned response
    to it — and the trees and the rules carry the transaction regardless, which is the whole
    reason they stay after the GNN beats them by 3x.
    """
    module, _ = ensemble
    _embeddings(monkeypatch, module, warm=False)

    result = module.compute_final_risk(_Transaction(), {})

    assert result["gnn_margin"] == 0.0        # FakeHead: sum of two zero vectors
    assert result["gnn_risk"] is not None
    assert np.isfinite(result["model_risk"])


def test_a_cold_account_and_a_warm_one_do_not_get_the_same_score(ensemble, monkeypatch):
    """
    The fallback must not be so graceful that it is invisible. If a missing embedding produced
    the same score as a real one, a dead materialisation job would be undetectable by looking
    at the output — which is precisely how the platform's other silent failures survived.
    """
    module, _ = ensemble

    _embeddings(monkeypatch, module, warm=True)
    warm = module.compute_final_risk(_Transaction(), {})
    _embeddings(monkeypatch, module, warm=False)
    cold = module.compute_final_risk(_Transaction(), {})

    assert warm["gnn_margin"] != cold["gnn_margin"]
    assert warm["model_risk"] != cold["model_risk"]
    # The GBM half is identical — only the graph half moved.
    assert warm["gbm_risk"] == cold["gbm_risk"]


def test_a_bundle_without_a_gnn_still_serves(ensemble, monkeypatch):
    """
    GBM-only is a legitimate deployment — it is the one running in Production right now, and
    it is what every rollback lands on. The graph path must be additive, not load-bearing.
    """
    module, bundle = ensemble
    bundle.pop("gnn")
    monkeypatch.setattr(module, "get_embeddings",
                        lambda *n: pytest.fail("a GBM-only bundle must not read embeddings"))

    result = module.compute_final_risk(_Transaction(), {})

    assert result["gnn_margin"] is None
    assert result["gnn_risk"] is None
    assert result["model_risk"] == pytest.approx(result["gbm_risk"])


def test_a_91_feature_model_is_handed_the_embeddings(ensemble, monkeypatch):
    """
    The 91-feature contract: the trees read the node embeddings directly, instead of a
    three-layer MLP reading them for the trees.

    The two Redis reads are NOT duplicated — the same h_src and h_dst go to the GBM's feature
    vector and to the GraphSAGE head. A bundle that wants neither pays for neither.
    """
    from fincrime_core.features.aml import GRAPH_FEATURE_COLUMNS

    module, bundle = ensemble
    bundle["feature_columns"] = list(GRAPH_FEATURE_COLUMNS)

    seen = {}

    class Wide:
        def predict(self, X, raw_score=False):
            seen["width"] = len(X[0])
            seen["tail"] = X[0][27:]
            return np.array([2.0])

    bundle["model"] = Wide()
    _embeddings(monkeypatch, module, warm=True)     # every dim is 0.1

    module.compute_final_risk(_Transaction(), {})

    assert seen["width"] == 91
    assert seen["tail"] == [0.1] * 64, "the trees did not receive the graph"


def test_a_27_feature_model_is_not_handed_them(ensemble, monkeypatch):
    """
    A 91-value vector into a 27-feature model raises on every request — which is the GOOD
    outcome. The bad one is a silent truncation, and this pins that it cannot happen.
    """
    module, bundle = ensemble
    seen = {}

    class Narrow:
        def predict(self, X, raw_score=False):
            seen["width"] = len(X[0])
            return np.array([2.0])

    bundle["model"] = Narrow()
    _embeddings(monkeypatch, module, warm=True)

    module.compute_final_risk(_Transaction(), {})
    assert seen["width"] == 27


def test_a_missing_embedding_is_counted(monkeypatch):
    """
    The ONLY signal that the nightly materialisation stopped. The request still succeeds, the
    latency is normal, the response shape is unchanged — the graph model simply goes quiet.
    A few percent is healthy (genuinely new accounts). Ninety percent is a dead batch job.
    """
    from model_serving.core.metrics import GNN_EMBEDDING_MISSES
    from model_serving.services import redis_feature_service as svc

    class Empty:
        def mget(self, keys):
            return [None] * len(keys)

    monkeypatch.setattr(svc, "redis_binary_client", Empty())

    before = GNN_EMBEDDING_MISSES._value.get()
    assert svc.get_embeddings("a", "b") == (None, None)
    assert GNN_EMBEDDING_MISSES._value.get() == before + 2
