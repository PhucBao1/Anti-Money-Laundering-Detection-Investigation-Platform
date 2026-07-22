"""
Do CYCLES carry signal? Measure it before building anything to find them with.

WHY THIS QUESTION IS WORTH A JOB OF ITS OWN
-------------------------------------------
Measured, against IBM's own typology answer key: at the deployed alert budget, LightGBM catches
56.4% of CYCLE transactions — its WORST typology of the eight, exactly as the hop count predicts.
A cycle is A -> B -> C -> ... -> A. No feature of one row can see it, and neither can a
2-layer GNN, whose receptive field stops two hops out.

The obvious answer is a graph database. But a graph database finds ALL cycles, and most cycles
in a 2.07M-node graph are innocent: A pays B, B pays A back next month. So the question is not
"can we find cycles" — it is "does being in one MEAN anything", and that is measurable with the
adjacency table that already exists.

If reciprocity and short cycles are enriched for laundering, they are features, and they are the
first features on this platform that no single-row model could ever have computed. If they are
not, a graph database buys narrative and nothing else — still worth having, but a different
argument, and one that should be made honestly.

WHY 2- AND 3-CYCLES, AND NOT THE 12-HOP ONES IBM PLANTS
-------------------------------------------------------
The degree distribution here is brutal: one account reached 5,229 distinct counterparties in an
hour. The number of 2-paths through a node is in_degree x out_degree, so a single hub generates
27 MILLION of them, and a general k-cycle search in Spark is a shuffle that does not finish.
Neo4j exists for exactly this and would do it in seconds.

So this measures what SQL can honestly reach — reciprocity, and triangles through non-hub
nodes — and takes the answer as a lower bound. If the lower bound already shows enrichment, the
full search will show more.

TIME-RESPECTING, ALWAYS. Money moves forward. B paying A back BEFORE A paid B is not a cycle,
it is two unrelated transfers, and counting it would inflate every number below.
"""
from __future__ import annotations

from pyspark.sql import DataFrame
from pyspark.sql import functions as F

from pipelines.spark.session import create_spark_session

GOLD_DB = "lakehouse.gold"
SOURCE_TABLE = f"{GOLD_DB}.transaction_features"
TARGET_TABLE = f"{GOLD_DB}.cycle_features"

# A node this busy is not a participant in a laundering ring, it is a bank's clearing account —
# and putting it in the middle of a path generates in_degree x out_degree candidates, which for
# the worst node here is tens of millions. Capping the MIDDLE of a path costs a few real
# triangles and turns a job that does not finish into one that takes minutes.
HUB_DEGREE = 200

# A ring that takes three weeks to close is not a ring, it is commerce. IBM's planted cycles run
# over days, not weeks (the example in HI-Medium_Patterns.txt closes in about 42 hours).
WINDOW_DAYS = 7


def _edges(features: DataFrame) -> DataFrame:
    return features.select(
        F.col("transaction_id"),
        F.col("src_node").alias("src"),
        F.col("dst_node").alias("dst"),
        F.col("event_time").alias("t"),
        F.col("is_laundering"),
    )


def two_cycles(edges: DataFrame) -> DataFrame:
    """
    A pays B, and B pays A BACK. Reciprocity, time-respecting.

    Cheap — one join on (src, dst) = (dst, src), and no path through a middle node, so no hub
    explosion. This is the honest floor of what a graph query would find.
    """
    back = edges.select(
        F.col("src").alias("b_src"), F.col("dst").alias("b_dst"),
        F.col("t").alias("b_t"), F.col("transaction_id").alias("b_tid"))

    joined = (edges.join(back, (F.col("src") == F.col("b_dst"))
                         & (F.col("dst") == F.col("b_src"))
                         & (F.col("b_t") > F.col("t"))
                         & (F.col("b_t") <= F.expr(f"t + INTERVAL {WINDOW_DAYS} DAYS")), "inner"))

    # Each edge of the pair is IN the cycle, so both transaction_ids are flagged.
    forward = joined.select(F.col("transaction_id").alias("tid"))
    backward = joined.select(F.col("b_tid").alias("tid"))
    return forward.unionByName(backward).distinct().withColumn("in_2cycle", F.lit(True))


def three_cycles(edges: DataFrame) -> DataFrame:
    """
    A -> B -> C -> A, each hop later than the last, closing within the window.

    The middle nodes are degree-capped (see HUB_DEGREE): a clearing account with 5,229
    counterparties is not laundering, it is plumbing, and it would generate more candidate paths
    than the rest of the graph put together.
    """
    degree = (edges.groupBy("src").agg(F.count("*").alias("out_deg"))
              .join(edges.groupBy("dst").agg(F.count("*").alias("in_deg")),
                    F.col("src") == F.col("dst"), "full_outer")
              .select(F.coalesce("src", "dst").alias("node"),
                      F.coalesce("out_deg", F.lit(0)).alias("out_deg"),
                      F.coalesce("in_deg", F.lit(0)).alias("in_deg")))

    ordinary = degree.filter((F.col("out_deg") <= HUB_DEGREE)
                             & (F.col("in_deg") <= HUB_DEGREE)).select("node")

    # The MIDDLE of the path is degree-capped, not the origin: the account under investigation
    # may legitimately be busy. `b` and `c` are the pass-throughs.
    ordinary_nodes = F.broadcast(ordinary)

    hop1 = edges.select(F.col("src").alias("a"), F.col("dst").alias("b"),
                        F.col("t").alias("t1"), F.col("transaction_id").alias("tid1"))
    hop2 = (edges.join(ordinary_nodes, edges["src"] == ordinary_nodes["node"])
            .select(F.col("src").alias("b"), F.col("dst").alias("c"),
                    F.col("t").alias("t2"), F.col("transaction_id").alias("tid2")))
    # `a2`, not `a`: hop1 already owns that name, and Spark would resolve an ambiguous column to
    # whichever side it felt like. The ring CLOSING is then an explicit condition, not a
    # coincidence of naming.
    hop3 = edges.select(F.col("src").alias("c"), F.col("dst").alias("a2"),
                        F.col("t").alias("t3"), F.col("transaction_id").alias("tid3"))

    paths = (hop1.join(hop2, on="b")
             .filter(F.col("t2") > F.col("t1"))                    # time-respecting
             .join(hop3, on="c")
             .filter(F.col("a2") == F.col("a"))                    # the ring closes
             .filter(F.col("t3") > F.col("t2"))
             .filter(F.col("t3") <= F.expr(f"t1 + INTERVAL {WINDOW_DAYS} DAYS"))
             .filter((F.col("a") != F.col("b")) & (F.col("b") != F.col("c"))
                     & (F.col("a") != F.col("c"))))

    flagged = (paths.select(F.col("tid1").alias("tid"))
               .unionByName(paths.select(F.col("tid2").alias("tid")))
               .unionByName(paths.select(F.col("tid3").alias("tid"))))
    return flagged.distinct().withColumn("in_3cycle", F.lit(True))


def measure(features: DataFrame, cycles: DataFrame, column: str) -> None:
    """Is a transaction in a cycle more likely to be laundering? By how much?"""
    joined = (features.select("transaction_id", "is_laundering")
              .join(cycles, features.transaction_id == cycles.tid, "left")
              .fillna({column: False}))

    stats = joined.groupBy(column).agg(
        F.count("*").alias("n"),
        F.sum(F.col("is_laundering").cast("int")).alias("laundering")).collect()

    rows = {bool(r[column]): (r["n"], r["laundering"]) for r in stats}
    n_in, laundering_in = rows.get(True, (0, 0))
    n_out, laundering_out = rows.get(False, (0, 0))

    rate_in = laundering_in / n_in if n_in else 0.0
    rate_out = laundering_out / n_out if n_out else 0.0

    print(f"\n=== {column} ===")
    print(f"  in a cycle     : {n_in:>12,} transactions, {laundering_in:>7,} laundering "
          f"({rate_in:.3%})")
    print(f"  not in a cycle : {n_out:>12,} transactions, {laundering_out:>7,} laundering "
          f"({rate_out:.3%})")
    if rate_out:
        print(f"  ENRICHMENT     : {rate_in / rate_out:>12.1f}x")
    print(f"  coverage       : {n_in / max(n_in + n_out, 1):>12.2%} of all traffic")
    if laundering_in + laundering_out:
        print(f"  recall         : {laundering_in / (laundering_in + laundering_out):>12.1%} "
              f"of all laundering sits in one")


def main() -> None:
    spark = create_spark_session("cycle_features")
    features = spark.read.format("iceberg").load(SOURCE_TABLE)
    edges = _edges(features).cache()

    print(f"{edges.count():,} transfers, window {WINDOW_DAYS} days, "
          f"hub cap {HUB_DEGREE} for intermediate nodes\n")

    two = two_cycles(edges).cache()
    print(f"2-cycles (reciprocity): {two.count():,} transactions involved")
    measure(features, two, "in_2cycle")

    three = three_cycles(edges).cache()
    print(f"\n3-cycles (triangles): {three.count():,} transactions involved")
    measure(features, three, "in_3cycle")

    # The feature table. One row per transaction, two booleans — the first features on this
    # platform that no single-row model could have computed for itself.
    flags = (features.select("transaction_id")
             .join(two, features.transaction_id == two.tid, "left").drop("tid")
             .join(three, features.transaction_id == three.tid, "left").drop("tid")
             .fillna({"in_2cycle": False, "in_3cycle": False}))

    flags.writeTo(TARGET_TABLE).using("iceberg").createOrReplace()
    print(f"\nwrote {TARGET_TABLE}")


if __name__ == "__main__":
    main()
