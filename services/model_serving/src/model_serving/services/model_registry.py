from __future__ import annotations

import logging
import os

from fincrime_core.features.aml import FEATURE_COLUMNS, GRAPH_FEATURE_COLUMNS
from fincrime_core.features.embeddings import EMBEDDING_DIM
from fincrime_core.scoring import bundle as bundle_io
from model_serving.core.config import settings

logger = logging.getLogger(__name__)

# `margin_ranker` and `margin_threshold` are not optional. Without them a bundle can only
# decide on the calibrated probability — the scale that saturates at the top and takes the
# decision boundary with it. A model that reaches production without them looks fine and
# quietly ranks its alert queue at random; see inference_service.block_threshold().
REQUIRED_KEYS = {"model", "threshold", "encoders", "calibrator",
                 "margin_ranker", "margin_threshold"}

# Written into the registered model's artifact directory by ml/aml/train_gbm.log_to_mlflow.
BUNDLE_ARTIFACT = "bundle.pkl"


class ModelContractError(RuntimeError):
    """The loaded model does not match the features this service builds."""


def validate(bundle: dict, origin: str) -> dict:
    """
    Refuse a model this service cannot honestly serve.

    A feature-count mismatch is not a warning: at best it raises on every request, at
    worst — if the counts happen to line up but the ORDER does not — the model scores
    every transaction against the wrong columns and returns confident nonsense. Nothing
    downstream can detect that, so it has to be caught here.
    """
    missing = REQUIRED_KEYS - set(bundle)
    if missing:
        raise ModelContractError(f"{origin}: bundle is missing {sorted(missing)}")

    # TWO CONTRACTS, AND THE BUNDLE SAYS WHICH ONE IT SPEAKS.
    #
    #     27 columns  — the transaction and its two accounts' histories.
    #     91 columns  — the same 27, plus the GraphSAGE node embeddings as h_src(32) + h_dst(32).
    #
    # Both are legitimate. The 27 is what is in Production and what every rollback lands on; the
    # 91 is what the graph signal is worth once a GBM gets to use it instead of an MLP.
    #
    # ANYTHING ELSE IS REFUSED. A count that happens to line up while the ORDER does not is the
    # worst outcome available here: the model scores every transaction against the wrong columns
    # and returns confident nonsense, and nothing downstream can tell.
    declared = list(bundle.get("feature_columns") or [])
    known = {len(FEATURE_COLUMNS): FEATURE_COLUMNS,
             len(GRAPH_FEATURE_COLUMNS): GRAPH_FEATURE_COLUMNS}

    contract = known.get(len(declared))
    if contract is None or declared != list(contract):
        raise ModelContractError(
            f"{origin}: the model declares {len(declared)} feature columns "
            f"{declared[:3]}..., and this service builds either {len(FEATURE_COLUMNS)} "
            f"(transaction only) or {len(GRAPH_FEATURE_COLUMNS)} (with the graph embeddings). "
            f"It matches neither, in count or in order.")

    expected = bundle["model"].n_features_
    if expected != len(declared):
        raise ModelContractError(
            f"{origin}: the model was built for {expected} features but declares {len(declared)} "
            f"column names. The bundle disagrees with itself.")

    if len(declared) == len(GRAPH_FEATURE_COLUMNS):
        logger.info("%s: 91-feature contract — the GBM reads the node embeddings directly",
                    origin)

    # ASK THE BUNDLE WHAT ITS OWN THRESHOLD DOES, BEFORE IT SERVES ANYTHING.
    #
    # This platform has twice shipped a threshold that could not fire, and both times found
    # out by scoring 300,000 rows after the fact. It ships its VAL margin distribution now,
    # so the question is answerable at load: a threshold above every margin it has ever seen
    # blocks nothing, and one below them all blocks everyone. Neither is a decision.
    margin_threshold = float(bundle["margin_threshold"])
    rate = bundle["margin_ranker"].block_rate(margin_threshold)
    if rate <= 0.0:
        raise ModelContractError(
            f"{origin}: margin threshold {margin_threshold:.3f} is at or above every margin "
            f"in the model's own validation set — it would block 0% of traffic. That is not "
            f"a conservative model, it is a disabled one.")
    if rate > settings.BLOCK_RATE_CEILING:
        raise ModelContractError(
            f"{origin}: margin threshold {margin_threshold:.3f} would block {rate:.1%} of all "
            f"traffic (ceiling {settings.BLOCK_RATE_CEILING:.0%}). Refusing to serve it.")

    _validate_gnn(bundle, origin)

    logger.info("loaded model from %s (%d features, margin threshold %.3f -> blocks %.3f%% "
                "of traffic, gnn=%s)", origin, expected, margin_threshold, rate * 100,
                "yes" if bundle.get("gnn") else "no")
    return bundle


def _validate_gnn(bundle: dict, origin: str) -> None:
    """
    The graph half, if it is deployed at all.

    A GNN fails differently from a GBM, and worse. A feature-count mismatch on the trees raises
    on the first request; a mismatched GNN raises nothing. Feed the head an embedding of the
    wrong width and numpy broadcasts. Feed it codes from a different vocabulary and it looks up
    the wrong currency's learned vector. Every request succeeds, every latency is normal, and
    the model is quietly scoring against another account's numbers.

    So the two halves must PROVE they came from one training run.
    """
    gnn = bundle.get("gnn")
    if gnn is None:
        return          # GBM-only. A legitimate deployment, and the one running today.

    missing = {"head", "margin_ranker", "blend_weight_gbm"} - set(gnn)
    if missing:
        raise ModelContractError(f"{origin}: the gnn half is missing {sorted(missing)}")

    head = gnn["head"]
    if head.hidden != EMBEDDING_DIM:
        raise ModelContractError(
            f"{origin}: the head expects {head.hidden}-dim node embeddings, but the online "
            f"store's wire format is {EMBEDDING_DIM}-dim (libs/fincrime_core/src/fincrime_core/features/embeddings.py). Every "
            f"lookup would return the wrong number of floats.")

    # ONE VOCABULARY, OR NEITHER MODEL MEANS ANYTHING.
    #
    # fincrime_core.features.aml encodes the categoricals ONCE, with the GBM's encoders, and both models
    # read those codes. If the GNN was fitted against a different vocabulary then code 3 is the
    # Euro to one model and the Rupee to the other — and the head would index its embedding
    # table with the trees' code, silently.
    if head.encoders != {k: dict(v) for k, v in bundle["encoders"].items()}:
        raise ModelContractError(
            f"{origin}: the GNN and the LightGBM were fitted on DIFFERENT category "
            f"vocabularies. The platform encodes once, with the trees' encoders, so the head "
            f"would look up the wrong currency's vector on every request — with no error.")

    weight = float(gnn["blend_weight_gbm"])
    if not 0.0 <= weight <= 1.0:
        raise ModelContractError(f"{origin}: blend weight {weight} is not in [0, 1]")

    # An ensemble threshold is required ONLY when there is an ensemble. At w=1.0 or w=0.0 the
    # blend gate has ruled that one model decides alone (ml/gates/blend_gate.py), and it drops the
    # threshold with the blend — because that threshold was fitted on a blended score which is
    # no longer computed. Demanding it here would force the rejected blend back into the bundle.
    blended = 0.0 < weight < 1.0
    if blended and "ensemble_threshold" not in gnn:
        raise ModelContractError(
            f"{origin}: blend weight is {weight}, so the decision is taken on the blended score "
            f"— but no threshold for that score was shipped. There is nothing to compare against.")

    if "ensemble_threshold" in gnn:
        threshold = float(gnn["ensemble_threshold"])
        if not 0.0 < threshold < 1.0:
            raise ModelContractError(
                f"{origin}: the ensemble threshold is {threshold}, outside the range the blended "
                f"score can take. It would block everything, or nothing.")


def load_from_registry(name: str, stage: str, tracking_uri: str) -> dict:
    """
    Pull the bundle from the model version currently in `stage`.

    Fetching by STAGE, not by version number, is what closes the retrain loop: the DAG
    promotes a winner to Production, and the next process start serves it, with nobody
    copying a file anywhere.
    """
    import mlflow

    client = mlflow.MlflowClient(tracking_uri=tracking_uri)
    versions = client.get_latest_versions(name, stages=[stage])
    if not versions:
        raise ModelContractError(
            f"no model in stage '{stage}' for '{name}' in the registry at {tracking_uri}")

    version = versions[0]
    local = client.download_artifacts(version.run_id, f"model/{BUNDLE_ARTIFACT}")
    bundle = bundle_io.load(local)
    return validate(bundle, f"registry {name} v{version.version} ({stage})")


def load_from_file(path: str) -> dict:
    if not os.path.exists(path) or os.path.getsize(path) == 0:
        raise ModelContractError(
            f"no model at {path}. Train one: python -m ml.aml.train_gbm")
    return validate(bundle_io.load(path), f"file {path}")


def load_bundle(source: str, path: str, name: str, stage: str, tracking_uri: str) -> dict:
    """
    `source` is explicit — "registry" or "file" — and there is deliberately no silent
    fallback between them. Falling back from an unreachable registry to whatever .pkl
    happens to sit on disk is how a stale model reaches production without anyone
    noticing, which is the exact failure this module exists to prevent. If the registry
    is down, the deploy fails loudly and the previous container keeps serving.
    """
    if source == "registry":
        return load_from_registry(name, stage, tracking_uri)
    if source == "file":
        return load_from_file(path)
    raise ModelContractError(f"unknown MODEL_SOURCE {source!r}: expected 'registry' or 'file'")