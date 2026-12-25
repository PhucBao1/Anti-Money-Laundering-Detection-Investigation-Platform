"""
The nightly half of the graph model: 2.07M node embeddings -> the online store.

This is the job that makes a GNN servable. The convolutions ran in batch and produced one
32-vector per account; this puts them where a 4 ms request can reach them. Nothing here is
clever — it is a bulk load — but two things about it are load-bearing:

NO TTL. An embedding is not a cache of something else; it IS the value, and it stays correct
until the next batch run replaces it. Give it a TTL and the graph model silently switches
itself off somewhere in the small hours, one key at a time, while every request keeps
returning 200. Redis is configured `volatile-ttl`, so under memory pressure it evicts keys
that HAVE a TTL — which is exactly the protection this relies on.

PIPELINED. 2.07M individual SETs against a network round trip each is an hour of waiting.
Batched, it is a couple of minutes.

    python pipelines/jobs/materialize_gnn_embeddings.py --embeddings Kaggle/aml_gnn_embeddings.parquet
"""
from __future__ import annotations

import argparse
import os
import time

import numpy as np
import pyarrow.parquet as pq
import redis

from fincrime_core.features.embeddings import EMBEDDING_DIM, build_embedding_key, pack_embedding


def connect() -> redis.Redis:
    return redis.Redis(
        host=os.getenv("REDIS_HOST", "localhost"),
        port=int(os.getenv("REDIS_PORT", "6379")),
        password=os.getenv("REDIS_PASSWORD"),
        ssl=os.getenv("REDIS_SSL", "false").lower() == "true",
        # The embeddings are raw float32. A decoding client would either raise or, worse,
        # mangle them — see libs/fincrime_core/src/fincrime_core/features/embeddings.py.
        decode_responses=False,
    )


def materialize(path: str, client: redis.Redis, batch: int = 20_000) -> int:
    reader = pq.ParquetFile(path)
    columns = reader.schema_arrow.names
    dims = [c for c in columns if c.startswith("e") and c[1:].isdigit()]
    dims.sort(key=lambda c: int(c[1:]))

    if len(dims) != EMBEDDING_DIM:
        raise SystemExit(
            f"{path} carries {len(dims)}-dim embeddings, but serving reads {EMBEDDING_DIM} "
            f"(libs/fincrime_core/src/fincrime_core/features/embeddings.py). Loading these would leave every account holding "
            f"the wrong number of floats — and the head would score them without complaining.")
    if "node" not in columns:
        raise SystemExit(
            f"{path} has no `node` column. The notebook's node ids are integers from "
            f"pd.factorize and the platform knows accounts by name; without the mapping these "
            f"are anonymous vectors that can never be looked up.")

    written = cold = 0
    started = time.time()

    for record in reader.iter_batches(batch_size=batch, columns=["node"] + dims):
        frame = record.to_pandas()
        nodes = frame["node"].to_numpy()
        vectors = frame[dims].to_numpy(dtype=np.float32)

        # An all-zero row is an account the training graph never saw. It is a legitimate
        # embedding — the network has a learned response to it — but writing 2 million of them
        # would spend Redis memory to say "I know nothing", which is what a MISS already says,
        # for free. Skip them, and let the reader's cold-start path handle it.
        keep = np.abs(vectors).sum(axis=1) > 0
        cold += int((~keep).sum())

        pipe = client.pipeline(transaction=False)
        for node, vector in zip(nodes[keep], vectors[keep]):
            pipe.set(build_embedding_key(str(node)), pack_embedding(vector))
        pipe.execute()
        written += int(keep.sum())

        if written % 200_000 < batch:
            rate = written / max(time.time() - started, 1e-9)
            print(f"  {written:>9,} written  ({rate:,.0f}/s)")

    elapsed = time.time() - started
    print(f"\n{written:,} embeddings in {elapsed:.1f}s ({written / max(elapsed, 1e-9):,.0f}/s)")
    print(f"{cold:,} accounts skipped — never seen in the training graph, so an all-zero "
          f"vector. A cache miss says the same thing and costs nothing.")
    return written


def main() -> None:
    ap = argparse.ArgumentParser(description="Load GraphSAGE node embeddings into Redis")
    ap.add_argument("--embeddings", required=True,
                    help="aml_gnn_embeddings.parquet from the Kaggle Output tab")
    ap.add_argument("--batch", type=int, default=20_000)
    args = ap.parse_args()

    client = connect()
    client.ping()

    before = client.dbsize()
    written = materialize(args.embeddings, client, args.batch)
    print(f"\nredis keys: {before:,} -> {client.dbsize():,}")

    # Prove a round trip. The write path and the read path are in different images and are
    # deployed at different times, and a dtype disagreement between them has no symptom: 32
    # floats read back wrong are still 32 floats, and the head will score them.
    from fincrime_core.features.embeddings import unpack_embedding
    sample = next(iter(client.scan_iter(match="fraud:feature:gnn:*", count=1)), None)
    if sample:
        vector = unpack_embedding(client.get(sample))
        print(f"read-back check: {sample.decode()} -> {vector.shape} "
              f"|v| = {np.linalg.norm(vector):.3f}   ok")
    elif written:
        raise SystemExit("wrote embeddings but cannot read one back — check the key prefix")


if __name__ == "__main__":
    main()
