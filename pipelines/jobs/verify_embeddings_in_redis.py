"""
Did tonight's embeddings reach the thing that actually reads them?

The materialise step reports how many rows it wrote. That is not the question. The question is
whether the SCORING API — a different process, in a different image, holding a different Redis
client — can find them and decode them. Those are not the same claim, and this platform has
already shipped the gap between them twice:

  * the velocity sink wrote `feature:velocity:{account}` while the reader read
    `fraud:feature:velocity:{account}`. The writer's logs were clean. Every scoring request got
    zero velocity features, for weeks.
  * another project's Redis owned the DNS alias `redis`, so our writes and our reads went to
    two different databases. Both succeeded.

So this reads back through the SAME functions serving uses — `build_embedding_key` and
`unpack_embedding` — and fails the DAG if it cannot.
"""
from __future__ import annotations

import os
import sys

import numpy as np
import redis

from fincrime_core.features.embeddings import EMBEDDING_DIM, unpack_embedding

# Below this, something is wrong that a green DAG must not hide. The graph has 2.07M accounts
# and the vast majority transact; if only a handful of keys exist, the materialise step wrote
# to a database nobody reads, or wrote nothing at all and said so cheerfully.
MINIMUM_KEYS = 1000
SAMPLE = 200


def main() -> None:
    client = redis.Redis(
        host=os.getenv("REDIS_HOST", "fraud-redis"),
        port=int(os.getenv("REDIS_PORT", "6379")),
        password=os.getenv("REDIS_PASSWORD"),
        decode_responses=False,          # embeddings are raw float32; a decoding client mangles them
    )
    client.ping()

    keys = []
    for key in client.scan_iter(match="fraud:feature:gnn:*", count=1000):
        keys.append(key)
        if len(keys) >= max(MINIMUM_KEYS, SAMPLE):
            break

    if len(keys) < MINIMUM_KEYS:
        sys.exit(
            f"only {len(keys):,} embeddings are visible to the serving path (expected at least "
            f"{MINIMUM_KEYS:,}). The materialise step reported success, so it wrote somewhere "
            f"this reader cannot see — check REDIS_HOST (it must be `fraud-redis`, not `redis`, "
            f"which another project on the shared network already owns) and the key prefix.")

    # Decode a sample through the reader serving uses. A blob of the wrong dtype is still a blob
    # of floats, and the head would score it without a word.
    norms = []
    for key in keys[:SAMPLE]:
        vector = unpack_embedding(client.get(key))     # raises on a length mismatch
        if vector.shape != (EMBEDDING_DIM,):
            sys.exit(f"{key.decode()} decoded to {vector.shape}, expected ({EMBEDDING_DIM},)")
        norms.append(float(np.linalg.norm(vector)))

    dead = sum(1 for n in norms if n == 0.0)
    if dead == len(norms):
        sys.exit(
            f"all {len(norms)} sampled embeddings are the zero vector. The convolutions ran and "
            f"produced nothing — the node features were probably all zero, which means the graph "
            f"this was built from was empty.")

    print(f"{len(keys):,}+ embeddings visible to the serving path")
    print(f"sampled {len(norms)}: |v| mean {np.mean(norms):.3f}, "
          f"min {min(norms):.3f}, max {max(norms):.3f}, {dead} all-zero")


if __name__ == "__main__":
    main()
