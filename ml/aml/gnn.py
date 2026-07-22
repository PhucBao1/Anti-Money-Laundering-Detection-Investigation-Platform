"""
EdgeSAGE — the architecture that is actually trained and served.

WHY THIS FILE WAS REWRITTEN
---------------------------
It used to hold a DIFFERENT network under the same class name: four node features, no
categorical embeddings, a 32-unit head. The model in production has ten node features, three
`nn.Embedding` tables and a 64-unit head. Nothing imported this file, so nothing broke — it
simply sat there, named `EdgeSAGE`, ready to load a checkpoint whose every shape it would
have got wrong.

That is the same failure this repository has already paid for three times: three feature
stores, three Spark trees, a velocity function that disagreed with itself. A second copy is
not a mistake because it is a copy — it is a mistake because nobody checks it.

WHY THERE IS A COPY AT ALL
--------------------------
Kaggle cannot import this repo, so the notebook must carry its own definition. And a
`state_dict` is only weights: loading it anywhere else needs a class with the same module
names and the same shapes. So the duplication is real, and it is CHECKED —
tests/unit/test_gnn_parity.py builds this class from the exported meta and fails if a single
key or shape has drifted from the checkpoint.

WHAT RUNS WHERE
---------------
    embed(x, mp) -> h : [n_nodes, 32]   the convolutions. BATCH, nightly, on the whole graph.
    score(h, e)  -> a logit             the head. ONLINE, in numpy, in the scoring API.

This module owns the first. services/model_serving/src/services/gnn_head.py owns the second,
reimplemented in numpy, so the scoring image never installs torch.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import torch
import torch.nn as nn
import torch.nn.functional as F

# The ten node features, in the order the network was trained on. The ORDER is part of the
# contract: index 2 is "distinct counterparties out", and a network handed "distinct banks"
# there would score confidently and wrongly, with nothing to show for it.
#
# Ten, not four. The original four (degree and money, in and out) describe HOW MUCH an account
# moves and say nothing about WHO it moves it with — and a mule is defined by its
# counterparties, not by its volume.
NODE_FEATURES = ["out_deg", "out_amt", "out_distinct", "out_banks", "out_mean",
                 "in_deg", "in_amt", "in_distinct", "in_banks", "in_mean"]

NODE_CLIP = 10.0
EDGE_CHUNK = 4_000_000


class ChunkedSAGEConv(nn.Module):
    """
    out_i = W_root x_i + W_neigh * mean_{j in N(i)} x_j

    Mean aggregation accumulated over edge CHUNKS with in-place `index_add_` into one [N, F]
    buffer, so nothing of size [E, F] is ever allocated — that tensor is ~8 GB at full scale
    and OOMs a 16 GB card. Numerically identical to torch_geometric's SAGEConv (verified
    forward and backward to 5e-7), and needs only torch: no pyg-lib, no torch-sparse.
    """

    def __init__(self, in_dim: int, out_dim: int, chunk: int = EDGE_CHUNK):
        super().__init__()
        self.lin_root = nn.Linear(in_dim, out_dim, bias=True)
        self.lin_neigh = nn.Linear(in_dim, out_dim, bias=False)
        self.chunk = chunk

    def forward(self, x: torch.Tensor, edge_index: torch.Tensor) -> torch.Tensor:
        src, dst = edge_index[0], edge_index[1]
        agg = x.new_zeros(x.shape)
        deg = x.new_zeros(x.size(0))
        for i in range(0, src.numel(), self.chunk):
            s, d = src[i:i + self.chunk], dst[i:i + self.chunk]
            agg.index_add_(0, d, x.index_select(0, s))
            deg.index_add_(0, d, x.new_ones(s.numel()))
        agg = agg / deg.clamp(min=1).unsqueeze(-1)
        return self.lin_root(x) + self.lin_neigh(agg)


class EdgeSAGE(nn.Module):
    """
    Two graph convolutions, then a head that scores an EDGE from its two endpoints.

    CATEGORICALS ARE EMBEDDED, not one-hot and not raw codes. A raw `pay_currency_c` teaches a
    Linear layer that Euro(1) < Yuan(2) — a magnitude that does not exist. One-hot fixes that
    and costs 40 float columns over 22M edges (5.7 GB, all of it copied to the GPU); an
    embedding is leaner AND stronger, because the network can learn that two currencies behave
    alike, which one-hot forbids by construction.

    THE HEAD IS WIDER THAN THE CONVOLUTIONS, deliberately. Memory is dominated by the conv
    buffers, which are O(N_nodes x hidden) over 2.07M accounts — so `hidden` is the expensive
    dial. The head runs on an edge batch, so its width is nearly free, and it needs the width:
    a 32-unit single layer scored 8% minority-F1 while the benchmark's plain tabular MLP
    scores 24%.
    """

    def __init__(self, n_node_feat: int, n_numeric: int, cat_vocab, hidden: int = 32,
                 emb_dim: int = 8, head_hidden: int = 64):
        super().__init__()
        self.conv1 = ChunkedSAGEConv(n_node_feat, hidden)
        self.conv2 = ChunkedSAGEConv(hidden, hidden)
        self.embeddings = nn.ModuleList(nn.Embedding(v, emb_dim) for v in cat_vocab)

        edge_dim = n_numeric + emb_dim * len(cat_vocab)
        self.head = nn.Sequential(
            nn.Linear(2 * hidden + edge_dim, head_hidden), nn.ReLU(),
            nn.Dropout(0.2),
            nn.Linear(head_hidden, head_hidden // 2), nn.ReLU(),
            nn.Dropout(0.2),
            nn.Linear(head_hidden // 2, 1))

    def embed(self, x: torch.Tensor, mp: torch.Tensor) -> torch.Tensor:
        """The only part the nightly job runs. The head is the scoring API's business."""
        return self.conv2(F.relu(self.conv1(x, mp)), mp)

    def score(self, h, ei, num, cat):
        embedded = [emb(cat[:, j]) for j, emb in enumerate(self.embeddings)]
        edge = torch.cat([num, *embedded], dim=1)
        return self.head(torch.cat([h[ei[0]], h[ei[1]], edge], dim=1)).squeeze(-1)


def message_passing_graph(src: np.ndarray, dst: np.ndarray) -> torch.Tensor:
    """
    Undirected, because an account's CONTEXT includes who paid it.

    Money flows one way and the direction is not thrown away — it stays in the edge features
    and in the node features, which are split into an `out_` half and an `in_` half. But a
    mule that only ever RECEIVES would, on a directed graph, aggregate from nobody: it would
    have no neighbours to embed from, and the one structure that defines it — many senders —
    would be invisible to the convolution.
    """
    edges = torch.from_numpy(np.vstack([src, dst]).astype(np.int64))
    return torch.cat([edges, edges.flip(0)], dim=1)


def scale_node_features(raw: np.ndarray, mean: np.ndarray, scale: np.ndarray) -> np.ndarray:
    """
    Raw per-account aggregates -> what the convolutions were trained on.

    log1p is applied UPSTREAM, where the sums are computed, because you cannot sum logs to get
    the log of a sum. What is left is standardise, then clip, and both halves earn their keep:
    standardising is affine, and skew is invariant under affine maps, so a scaler alone leaves
    a 5.5e11 outlier sitting 5.5e11 sigmas out. The clip stops one hub account from owning an
    entire convolution.

    THE MEAN AND SCALE MUST BE THE TRAINING ONES. Refitting them on tonight's graph would move
    every embedding relative to a head trained against last month's distribution — silently.
    No error, no metric, just a model scoring against numbers that drifted out from under it.
    """
    z = (np.asarray(raw, dtype=np.float64) - np.asarray(mean)) / np.asarray(scale)
    return np.clip(z, -NODE_CLIP, NODE_CLIP).astype(np.float32)


def node_features_from_edges(frame: pd.DataFrame, n_nodes: int) -> np.ndarray:
    """
    The ten per-account aggregates, log1p'd, from a frame of (src, dst, amounts, banks).

    Kept here rather than in the Spark job so that TRAINING and the NIGHTLY REFRESH cannot
    drift apart — this is the function both of them mean, and the parity test proves that the
    embeddings it produces reproduce the ones the notebook exported.
    """
    x = np.zeros((n_nodes, len(NODE_FEATURES)), dtype=np.float32)

    out = frame.groupby("src").agg(deg=("amount_paid", "size"),
                                   amt=("amount_paid", "sum"),
                                   distinct=("dst", "nunique"),
                                   banks=("to_bank", "nunique"),
                                   mean=("amount_paid", "mean"))
    inn = frame.groupby("dst").agg(deg=("amount_received", "size"),
                                   amt=("amount_received", "sum"),
                                   distinct=("src", "nunique"),
                                   banks=("from_bank", "nunique"),
                                   mean=("amount_received", "mean"))

    for j, col in enumerate(("deg", "amt", "distinct", "banks", "mean")):
        x[out.index.to_numpy(), j] = np.log1p(out[col].to_numpy())
        x[inn.index.to_numpy(), j + 5] = np.log1p(inn[col].to_numpy())

    return x


def train_gnn(x, mp, splits, cat_vocab, hidden: int = 32, steps: int = 2000,
              lr: float = 5e-3, edge_batch: int = 250_000, pos_weight_cap: float = 50.0,
              eval_every: int = 25, patience: int = 8, device: str | None = None):
    """
    Train the convolutions and the head together.

    THE REPO MUST BE ABLE TO DO THIS, even though the model that is deployed today came out of
    a Kaggle notebook. A model whose only training path is somebody's browser tab is a model
    that cannot be retrained by a DAG, cannot be reproduced from the repository, and cannot be
    rolled forward when the graph shifts. The notebook is a convenience — a free T4 and 30 GB
    of RAM — and it must not be the only way.

    `steps` counts OPTIMISER STEPS, not epochs. Each step needs a fresh forward through the
    convolutions, because that is the only path by which the graph weights receive gradient:
    reusing one `h` across several edge mini-batches does not work, since after `opt.step()`
    the weights have moved and `h` is stale, and detaching it leaves the convs with no gradient
    at all. One forward, one update. An earlier version counted these as "epochs" and ran 40 of
    them — the model never left its initialisation (test PR-AUC 0.0009 against a 0.0007 base
    rate; lift@top1% of 0.9x, which is literally worse than picking at random).

    `pos_weight` is CAPPED. The raw negative/positive ratio here is in the thousands, and the
    unweighted BCE explodes at that — observed loss ~1e7, with val ROC drifting DOWNWARD.

    `edge_batch` is 250k, not a million. The head runs on the edge batch, so its activations
    are [B, 64] + [B, 32] and backward doubles them; at a 1M batch that alone was half a
    gigabyte and put the first attempt 490 MB over a 15.6 GB card. A smaller batch costs a
    noisier gradient. It does not cost signal — 250k edges still carry ~240 positives here.
    """
    from sklearn.metrics import average_precision_score

    device = device or ("cuda" if torch.cuda.is_available() else "cpu")
    x, mp = x.to(device), mp.to(device)

    ei_tr, num_tr, cat_tr, y_tr = (t.to(device) for t in splits["train"])
    ei_va, num_va, cat_va, y_va = splits["val"]          # scored in chunks, kept on the host

    n_edges = ei_tr.size(1)
    n_pos = float(y_tr.sum())
    pw = torch.tensor([min((n_edges - n_pos) / max(n_pos, 1.0), pos_weight_cap)], device=device)

    model = EdgeSAGE(n_node_feat=x.size(1), n_numeric=num_tr.size(1),
                     cat_vocab=cat_vocab, hidden=hidden).to(device)
    opt = torch.optim.Adam(model.parameters(), lr=lr, weight_decay=1e-5)

    @torch.no_grad()
    def score_host(h, ei, num, cat, chunk: int = 500_000):
        """LOGITS, not probabilities. sigmoid(37) is exactly 1.0 in float64, and average
        precision is a RANKING metric — a saturated probability ties the top of the ranking,
        which is the only part of it anyone cares about."""
        out = [model.score(h, ei[:, i:i + chunk].to(device),
                           num[i:i + chunk].to(device), cat[i:i + chunk].to(device)).cpu()
               for i in range(0, ei.size(1), chunk)]
        return torch.cat(out).numpy()

    best, best_state, bad = -1.0, None, 0
    for step in range(1, steps + 1):
        model.train()
        opt.zero_grad(set_to_none=True)
        h = model.embed(x, mp)
        sel = torch.randint(0, n_edges, (min(edge_batch, n_edges),), device=device)
        loss = F.binary_cross_entropy_with_logits(
            model.score(h, ei_tr[:, sel], num_tr[sel], cat_tr[sel]), y_tr[sel], pos_weight=pw)
        loss.backward()
        opt.step()
        del h, loss, sel                      # drop the activation graph before evaluating

        if step % eval_every and step != 1:
            continue

        model.eval()
        with torch.no_grad():
            pr = average_precision_score(
                y_va.numpy(), score_host(model.embed(x, mp), ei_va, num_va, cat_va))
        if pr > best:
            # .cpu(): a checkpoint held on the GPU is a checkpoint competing with the
            # activations for the memory that OOM'd this once already.
            best, bad = pr, 0
            best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
        else:
            bad += 1
        print(f"   step {step:04d}  val_pr_auc={pr:.4f}{'  *' if bad == 0 else ''}")
        if bad >= patience:
            print(f"   early stop at step {step} (best val PR-AUC={best:.4f})")
            break

    model.load_state_dict(best_state)
    return model.eval(), best
