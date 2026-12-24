"""
Run the whole v3 notebook on 5,000 synthetic rows.

The last run died three minutes in, on a line I had never executed. A notebook that has only
been read is a notebook that has not been tested — and the cost of finding out on Kaggle is
three hours, not three minutes.

Everything is real except the size: the same cells, the same dtypes, the same joins, the same
LightGBM call. Only n is small enough that this cannot take the machine down.
"""
import json
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

ROWS, ACCOUNTS = 5_000, 400
rng = np.random.default_rng(0)
work = Path(tempfile.mkdtemp())

# ---- a gold export, in miniature -------------------------------------------------------
nodes = [f"{i:05d}_{rng.integers(0, 1e9):09X}" for i in range(ACCOUNTS)]
src = rng.choice(nodes, ROWS)
dst = rng.choice(nodes, ROWS)

gold = pd.DataFrame({
    "row_id": np.arange(ROWS),
    "timestamp": pd.date_range("2022-09-01", periods=ROWS, freq="min"),
    "src_node": src, "dst_node": dst,
    "pay_currency": rng.choice(["US Dollar", "Euro", "Yuan"], ROWS),
    "recv_currency": rng.choice(["US Dollar", "Euro", "Yuan"], ROWS),
    "payment_format": rng.choice(["ACH", "Cheque", "Wire"], ROWS),
    "is_laundering": (rng.random(ROWS) < 0.03).astype(bool),
})
# the 24 numerics, as float64 — exactly as Spark writes them, which is half the bug
for col in ["log_paid", "log_recv", "amt_ratio", "same_currency", "cross_bank", "self_loop",
            "hour", "dow", "src_outdeg", "dst_indeg", "src_amt_cum", "dst_amt_cum",
            "tx_count_1h", "total_amount_1h", "avg_amount_1h", "max_amount_1h",
            "distinct_receivers_1h", "distinct_banks_1h", "cross_bank_ratio_1h",
            "tx_count_in_1h", "total_amount_in_1h", "avg_amount_in_1h",
            "distinct_senders_1h", "distinct_sender_banks_1h"]:
    gold[col] = rng.random(ROWS).astype(np.float64) * 100

(work / "gold").mkdir()
gold.to_parquet(work / "gold" / "part-0.parquet", index=False)

emb = pd.DataFrame(rng.normal(size=(ACCOUNTS, 32)).astype(np.float32),
                   columns=[f"e{i}" for i in range(32)])
emb.insert(0, "node", nodes)
emb.to_parquet(work / "emb.parquet", index=False)

# ---- run the notebook's cells, in order ------------------------------------------------
nb = json.loads(Path("notebooks/aml_v3_gbm_with_graph.ipynb").read_text())
cells = [c for c in nb["cells"] if c["cell_type"] == "code"]

scope: dict = {}
for i, cell in enumerate(cells):
    source = "".join(cell["source"])
    # Only the paths and the budget change. Every line that computes anything is untouched.
    source = (source
              .replace('DATA_PARQUET = "/kaggle/input/aml-gold/gold_parquet"',
                       f'DATA_PARQUET = "{work / "gold"}"')
              .replace('EMBEDDINGS = "/kaggle/input/aml-embeddings/aml_gnn_embeddings.parquet"',
                       f'EMBEDDINGS = "{work / "emb.parquet"}"')
              .replace("N_ESTIMATORS = 12000", "N_ESTIMATORS = 60"))
    try:
        exec(compile(source, f"<cell {i}>", "exec"), scope)
    except Exception as exc:
        print(f"\n!! CELL {i} FAILED: {type(exc).__name__}: {exc}")
        raise

print("\n" + "=" * 70)
print("every cell ran. checking what it produced:")
print("=" * 70)

import joblib                                                          # noqa: E402
bundle = joblib.load("aml_lgbm_graph.pkl")
metrics = json.load(open("aml_lgbm_graph_metrics.json"))

print(f"  feature_columns : {len(bundle['feature_columns'])}")
print(f"  model n_features: {bundle['model'].n_features_}")
print(f"  margin_grid     : {bundle['margin_grid'].shape}")
print(f"  threshold       : {bundle['threshold']:.4f}  (a margin)")
print(f"  metrics keys    : {len(metrics)}")

from fincrime_core.features.aml import GRAPH_FEATURE_COLUMNS                    # noqa: E402
assert bundle["feature_columns"] == list(GRAPH_FEATURE_COLUMNS), \
    "the notebook's column list does not match the platform's 91-feature contract"
assert bundle["model"].n_features_ == 91
print("\n  the bundle matches the platform's 91-feature contract exactly.")

Path("aml_lgbm_graph.pkl").unlink()
Path("aml_lgbm_graph_metrics.json").unlink()
