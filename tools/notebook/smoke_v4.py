"""
Run the whole v4 temporal notebook on 6,000 synthetic rows + a real-shaped GNN checkpoint.

The last notebook died three minutes into a Kaggle run on a line nobody had executed. A notebook
that has only been read has not been tested, and the cost of finding out on Kaggle is fifteen
minutes, not fifteen seconds.

Everything is real except size and GPU: the temporal snapshots, the embedding forward passes, the
downsampling, the dtype handling, the LightGBM call (CPU here). Only n is small.
"""
import json
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd
import torch
import torch.nn as nn

ROWS, ACCOUNTS = 6_000, 300
rng = np.random.default_rng(0)
work = Path(tempfile.mkdtemp())

# ---- a gold export in miniature, spread across 28 days ---------------------------------
nodes = [f"{i:05d}_{rng.integers(0, 1e9):09X}" for i in range(ACCOUNTS)]
gold = pd.DataFrame({
    "row_id": np.arange(ROWS),
    "timestamp": pd.date_range("2022-09-01", periods=ROWS, freq="7min"),
    "src_node": rng.choice(nodes, ROWS), "dst_node": rng.choice(nodes, ROWS),
    "pay_currency": rng.choice(["US Dollar", "Euro", "Yuan"], ROWS),
    "recv_currency": rng.choice(["US Dollar", "Euro", "Yuan"], ROWS),
    "payment_format": rng.choice(["ACH", "Cheque", "Wire"], ROWS),
    "is_laundering": (rng.random(ROWS) < 0.04),
})
for col in ["log_paid", "log_recv", "amt_ratio", "same_currency", "cross_bank", "self_loop",
            "hour", "dow", "src_outdeg", "dst_indeg", "src_amt_cum", "dst_amt_cum",
            "tx_count_1h", "total_amount_1h", "avg_amount_1h", "max_amount_1h",
            "distinct_receivers_1h", "distinct_banks_1h", "cross_bank_ratio_1h",
            "tx_count_in_1h", "total_amount_in_1h", "avg_amount_in_1h",
            "distinct_senders_1h", "distinct_sender_banks_1h"]:
    gold[col] = rng.random(ROWS).astype(np.float64) * 100
(work / "gold").mkdir()
gold.to_parquet(work / "gold" / "part-0.parquet", index=False)

# ---- a real-shaped GNN checkpoint: conv1, conv2, and a node scaler in the meta ----------
HIDDEN = 32


class Conv(nn.Module):
    def __init__(self, i, o):
        super().__init__()
        self.lin_root = nn.Linear(i, o)
        self.lin_neigh = nn.Linear(i, o, bias=False)


state = {}
for name, conv in (("conv1", Conv(10, HIDDEN)), ("conv2", Conv(HIDDEN, HIDDEN))):
    for k, v in conv.state_dict().items():
        state[f"{name}.{k}"] = v
# plus the head/embedding keys a real checkpoint carries and this notebook ignores
state["head.0.weight"] = torch.zeros(64, 112)
torch.save(state, work / "aml_graphsage.pt")
# Kaggle EXTRACTS a .zip dataset into a directory. Reproduce that — it is exactly what broke.
import zipfile as _zf  # noqa: E402
_ckpt_dir = work / "extracted"
with _zf.ZipFile(work / "aml_graphsage.pt") as z:
    z.extractall(_ckpt_dir)

# no meta.json — v4 re-derives HIDDEN and the node scaler itself

# ---- run the notebook cells in order ----------------------------------------------------
nb = json.loads(Path("notebooks/aml_v4_temporal.ipynb").read_text())
code = [c for c in nb["cells"] if c["cell_type"] == "code"]

scope: dict = {}
for i, cell in enumerate(code):
    src = ("".join(cell["source"])
           .replace('DATA_PARQUET = "/kaggle/input/aml-gold/gold_parquet"',
                    f'DATA_PARQUET = "{work / "gold"}"')
           .replace('GNN_CHECKPOINT = "/kaggle/input/aml-gnn/aml_graphsage"',
                    f'GNN_CHECKPOINT = "{_ckpt_dir / "aml_graphsage"}"')
           .replace("N_ESTIMATORS = 12000", "N_ESTIMATORS = 40")
           .replace('device_type="gpu",', 'device_type="cpu",'))   # no GPU in CI
    try:
        exec(compile(src, f"<cell {i}>", "exec"), scope)
    except Exception as exc:
        print(f"\n!! CELL {i} FAILED: {type(exc).__name__}: {exc}")
        raise

# ---- what it produced -------------------------------------------------------------------
import joblib  # noqa: E402

bundle = joblib.load("aml_lgbm_temporal.pkl")
metrics = json.load(open("aml_lgbm_temporal_metrics.json"))
from fincrime_core.features.aml import GRAPH_FEATURE_COLUMNS  # noqa: E402

print("\n" + "=" * 60)
assert bundle["feature_columns"] == list(GRAPH_FEATURE_COLUMNS)
assert bundle["model"].n_features_ == 91
assert bundle["negative_rate"] == 0.15
assert bundle["margin_grid"].shape == (10_000,)
print("bundle: 91 features, negative_rate 0.15, margin grid present")
print(f"metrics: {len(metrics)} keys, graph_importance_share = "
      f"{metrics['graph_importance_share']}")

Path("aml_lgbm_temporal.pkl").unlink()
Path("aml_lgbm_temporal_metrics.json").unlink()
print("\nevery cell ran; the bundle matches the platform's 91-feature contract.")
