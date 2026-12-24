"""
Export `gold.transaction_features` to Parquet, for a Kaggle dataset.

WHY EXPORT AT ALL
-----------------
The Kaggle notebook can recompute all 27 features from the raw CSV — it does, and the port
is verified identical to the platform's. But recomputing costs ~20 minutes of every run,
and it means two implementations of one feature definition exist, kept in step by a test.
Handing Kaggle the table the platform already wrote removes both: the notebook stops
computing features and starts *reading* them, and the model trained there is trained on
literally the rows production serves.

WHAT IS DROPPED, AND WHY IT IS SAFE
-----------------------------------
`transaction_id`, `from_bank`/`from_account`/`to_bank`/`to_account` (already folded into
`src_node`/`dst_node`), the raw amounts (already in `log_paid`/`log_recv`/`amt_ratio`), and
Spark's provenance columns. That is 40 columns down to 32.

`row_id` replaces them. The training frame must be in the canonical point-in-time order —
`event_time` then the six identifying fields — because minute-resolution timestamps tie
constantly and an unstable sort would move the split boundaries. Carrying the six tie-break
columns just to re-derive that order would cost more than the features do. So the order is
computed HERE, once, and shipped as a single integer. The notebook sorts by it and is done.

Features are stored float32. That is a STORAGE choice, not a computation one: the cumulative
sums were accumulated in float64 (where a float32 ulp at 7.4e7 is 8, and the error compounds
over thousands of transfers); what is left to store is a log1p'd value around 16, which
float32 holds exactly well enough. Halves the file.
"""
from __future__ import annotations

import argparse

from pyspark.sql import functions as F
from pyspark.sql.window import Window

from fincrime_core.contracts.ids import ID_FIELDS
from pipelines.spark.session import create_spark_session
from pipelines.spark.velocity import VELOCITY_FEATURES

GOLD_TABLE = "lakehouse.gold.transaction_features"

# Everything the notebook needs and nothing else.
KEYS = ["src_node", "dst_node"]                      # the graph, for the GNN
CATEGORICALS = ["pay_currency", "recv_currency", "payment_format"]
BASE_NUMERIC = ["log_paid", "log_recv", "amt_ratio", "same_currency", "cross_bank",
                "self_loop", "hour", "dow", "src_outdeg", "dst_indeg",
                "src_amt_cum", "dst_amt_cum"]
NUMERIC = BASE_NUMERIC + VELOCITY_FEATURES           # 24
TARGET = "is_laundering"

# The canonical point-in-time order — the same tuple ml/aml/data.py and
# pipelines/spark/gold_features.py sort by. Ties on event_time are the rule, not the
# exception (minute resolution), so the tie-break is what makes the order reproducible.
CANONICAL_ORDER = ["event_time", *ID_FIELDS]


def main() -> None:
    parser = argparse.ArgumentParser(description="Export gold to Parquet for Kaggle")
    parser.add_argument("--out", default="data/gold_parquet",
                        help="Output directory (upload this to Kaggle as a Dataset)")
    parser.add_argument("--files", type=int, default=8,
                        help="Number of Parquet part files")
    args = parser.parse_args()

    spark = create_spark_session("export_gold")
    gold = spark.read.table(GOLD_TABLE)

    # One global ordering, materialised as an integer. `orderBy` with no partition is a
    # full sort — expensive, and correct, and done exactly once here instead of on every
    # Kaggle run.
    order = Window.orderBy(*CANONICAL_ORDER)
    out = (gold
           .withColumn("row_id", F.row_number().over(order).cast("int"))
           .select("row_id",
                   F.col("event_time").alias("timestamp"),
                   *KEYS, *CATEGORICALS,
                   *[F.col(c).cast("float").alias(c) for c in NUMERIC],
                   F.col(TARGET).cast("boolean").alias(TARGET)))

    (out.repartition(args.files)
        .write.mode("overwrite")
        .option("compression", "snappy")
        .parquet(args.out))

    n = spark.read.parquet(args.out).count()
    print(f"\nexported {n:,} rows x {len(out.columns)} columns -> {args.out}")
    print(f"  {len(NUMERIC)} numeric features + {len(CATEGORICALS)} categoricals "
          f"+ {len(KEYS)} graph keys + row_id + timestamp + {TARGET}")
    print("\nupload that directory to Kaggle as a Dataset, then in the notebook set")
    print("  DATA_PARQUET = '/kaggle/input/<your-dataset-slug>'")


if __name__ == "__main__":
    main()
