"""
The bytes between the batch job and the scoring API.

The writer (`pipelines/jobs/materialize_gnn_embeddings.py`) and the reader
(`model_serving.redis_feature_service`) never import each other, ship in different images, and
are deployed at different times. That is exactly the shape of two bugs this platform has
already paid for:

  * the velocity sink wrote `feature:velocity:{account}` while the reader read
    `fraud:feature:velocity:{account}`. Every scoring request got zero velocity features.
    Nothing raised, for weeks.
  * the deployed .pkl held 15 features while the code built 27. Every request 500'd — which,
    painful as it was, at least ANNOUNCED itself.

An embedding is the first of those, not the second: 32 floats read back in the wrong dtype are
still 32 floats, and the head will score them, and the response will look normal. So the key,
the dtype and the length live in one module and both sides import them.
"""
import numpy as np
import pytest

from fincrime_core.features.embeddings import (
    EMBEDDING_DIM,
    EMBEDDING_DTYPE,
    build_embedding_key,
    pack_embedding,
    unpack_embedding,
)


def test_a_round_trip_preserves_the_vector():
    vector = np.random.default_rng(0).normal(size=EMBEDDING_DIM).astype(np.float32)
    assert unpack_embedding(pack_embedding(vector)) == pytest.approx(vector, abs=1e-6)


def test_the_wire_format_is_exactly_128_bytes():
    """
    float32, and the number matters. 2.07M accounts x 128 bytes is 265 MB in a Redis capped at
    2 GB that already carries the account state and the velocity hashes. float64 would double
    it for precision the model does not have — it was trained in float32.
    """
    blob = pack_embedding(np.zeros(EMBEDDING_DIM))
    assert len(blob) == 128
    assert np.dtype(EMBEDDING_DTYPE).itemsize == 4


def test_a_float64_blob_is_refused_rather_than_reinterpreted():
    """
    THE failure this module exists for.

    A writer that used float64 produces 256 bytes. np.frombuffer would decode them as 64
    float32 values without a word of complaint, the head would take the first 32, and every
    transaction would be scored against one account's bytes reinterpreted as another's
    numbers. No exception. No log line. Just a model that is quietly wrong.
    """
    wrong = np.zeros(EMBEDDING_DIM, dtype=np.float64).tobytes()
    assert len(wrong) == 256

    # Prove the silent path is real, so the guard below is not theatre.
    reinterpreted = np.frombuffer(wrong, dtype=np.float32)
    assert len(reinterpreted) == 64, "numpy would happily hand this back"

    with pytest.raises(ValueError, match="256 bytes, expected 128"):
        unpack_embedding(wrong)


def test_a_truncated_blob_is_refused():
    with pytest.raises(ValueError):
        unpack_embedding(pack_embedding(np.zeros(EMBEDDING_DIM))[:64])


def test_the_wrong_number_of_dimensions_cannot_be_written():
    with pytest.raises(ValueError, match="shape"):
        pack_embedding(np.zeros(16))


def test_the_key_is_namespaced_to_this_platform():
    """
    `data-network` is shared with other projects — one of them already took the DNS name
    `redis` and our services read its keyspace for an entire debugging session. A bare
    `gnn:{account}` key would be the same mistake at the data layer.
    """
    key = build_embedding_key("66_MULE_OUT")
    assert key == "fraud:feature:gnn:66_MULE_OUT"
    assert key.startswith("fraud:feature:")


def test_the_head_and_the_wire_format_agree_on_the_dimension():
    """
    EMBEDDING_DIM is EdgeSAGE's HIDDEN. If a retrain widens the convolutions and this constant
    is not moved with it, every lookup returns the wrong number of floats — so the registry
    refuses such a bundle at load. This pins the contract the registry checks against.
    """
    from model_serving.services import model_registry
    assert model_registry.EMBEDDING_DIM == EMBEDDING_DIM == 32
