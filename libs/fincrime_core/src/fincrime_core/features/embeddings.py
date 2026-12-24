"""
The wire format of a node embedding, in ONE place.

The writer is a batch job (`pipelines/jobs/materialize_gnn_embeddings.py`) and the reader is a FastAPI
process (`model_serving.redis_feature_service`). They never import each other, they ship in
different images, and they are deployed at different times — which is exactly the shape of the
bug this platform has already hit twice:

  * the velocity sink wrote `feature:velocity:{account}` while the reader read
    `fraud:feature:velocity:{account}`. Every scoring request silently got zero velocity
    features, and nothing raised.
  * the deployed .pkl held 15 features while the code built 27. Every request 500'd.

An embedding is worse than either, because a WRONG one is indistinguishable from a right one:
32 floats read back in the wrong dtype are still 32 floats, and the head will score them
without complaint. So the key, the dtype and the length live here, and both sides import them.
"""
from __future__ import annotations

import numpy as np

# float32, not float64: 128 bytes per account rather than 256. Across 2.07M accounts that is
# 265 MB in Redis instead of 530 MB, against a 2 GB maxmemory that already carries the account
# state and the velocity hashes. There is no precision to lose — the network was trained in
# float32 and its weights are float32.
EMBEDDING_DTYPE = np.float32
EMBEDDING_DIM = 32          # EdgeSAGE HIDDEN, checked against the head's meta on load.


def build_embedding_key(node: str) -> str:
    return f"fraud:feature:gnn:{node}"


def pack_embedding(vector) -> bytes:
    """
    A 32-float row -> the exact bytes Redis stores.

    `tobytes()` and nothing else. Not pickle — a pickle in a cache is remote code execution
    waiting for anyone who can write to Redis. Not JSON — three times the size, and a parse on
    the hot path.
    """
    array = np.asarray(vector, dtype=EMBEDDING_DTYPE)
    if array.shape != (EMBEDDING_DIM,):
        raise ValueError(f"expected an embedding of shape ({EMBEDDING_DIM},), got {array.shape}")
    return array.tobytes()


def unpack_embedding(blob: bytes) -> np.ndarray:
    """
    The bytes -> a 32-float row, widened to float64 for the head's arithmetic.

    The length check is the load-bearing line. Without it, a blob written as float64 (256
    bytes) comes back as 64 float32 values and `np.frombuffer` returns them without a murmur;
    the head would take the first 32 and score every transaction against one account's bytes
    reinterpreted as another's. No exception, no log line — just a model that is quietly wrong.
    """
    expected = EMBEDDING_DIM * np.dtype(EMBEDDING_DTYPE).itemsize
    if len(blob) != expected:
        raise ValueError(
            f"embedding blob is {len(blob)} bytes, expected {expected} "
            f"({EMBEDDING_DIM} x {np.dtype(EMBEDDING_DTYPE).name}). The writer and this reader "
            f"disagree about the wire format.")
    return np.frombuffer(blob, dtype=EMBEDDING_DTYPE).astype(np.float64)
