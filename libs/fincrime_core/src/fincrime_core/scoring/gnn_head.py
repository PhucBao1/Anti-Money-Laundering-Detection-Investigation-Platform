"""
The GraphSAGE model, at request time — without the graph.

WHY THIS FILE EXISTS
--------------------
A GNN is not servable the way it is trained, and that is a property of the model, not a
packaging inconvenience. Scoring one payment calls `embed(x, mp)`, which message-passes over
2.07M accounts and 22M transfers. Nobody holds a payment open for that, and the online path
does not have the graph in front of it anyway.

But EdgeSAGE factorises, and it factorises exactly along the seam that matters:

    embed(x, mp) -> h : [n_nodes, 32]     depends ONLY on the graph      BATCH, nightly
    score(h, e)  -> an MLP on [h_src | h_dst | edge]                     ONLINE, ~1 ms

So the convolutions run offline and their output — one 32-vector per account — lands in the
online store next to the velocity features already there. At request time the platform fetches
two vectors by account id and runs the head. No graph. No message passing. No PyTorch: the
head is ~10k parameters and the forward pass below is arithmetic, so the scoring image stays
700 MB lighter than one carrying torch to do four milliseconds of matrix multiply.

WHAT THIS COSTS, SAID PLAINLY
-----------------------------
An embedding is as fresh as the last batch run. An account that changed its behaviour this
morning is scored on last night's graph, and an account that has never transacted has no
embedding at all. Both are real. Both are the standard trade for a sub-5ms graph model. And
both are why the GBM and the rules do not go away — they carry the cold start, and
`ZERO_EMBEDDING` below is exactly what the network was trained to see for an unseen node.
"""
from __future__ import annotations

import numpy as np

# nn.Dropout is the identity at eval, and nn.ReLU is this. That is the whole non-linearity.
def _relu(x: np.ndarray) -> np.ndarray:
    return np.maximum(x, 0.0)


class GNNHead:
    """
    The trained head, as arithmetic.

    `weights` is the .npz the notebook exports; `meta` is its .json. They travel together and
    a head loaded against the wrong meta is not a degraded model, it is a random one: the
    24 numeric columns would be scaled by the wrong constants and fed to the wrong inputs.
    """

    def __init__(self, weights: dict, meta: dict):
        self.hidden = int(meta["hidden"])
        self.numeric = list(meta["gnn_numeric"])
        self.log_features = set(meta["gnn_log_features"])
        # The ENCODED columns (`pay_format_c`, not `pay_format`). fincrime_core.features.aml already
        # produces them, using the bundle's encoders — so the GNN reuses the codes the GBM
        # is scored on rather than re-deriving them and risking a second, different vocabulary.
        self.cat_columns = list(meta["categorical_features"])
        self.cat_vocab = [int(v) for v in meta["cat_vocab"]]
        self.clip = float(meta.get("clip", 10.0))
        # Kept only so the registry can PROVE the two halves were fitted on the same
        # vocabulary. Nothing here uses it to encode; see model_registry.validate().
        self.encoders = {k: dict(v) for k, v in meta["encoders"].items()}

        self._mean = np.asarray(weights["scaler_mean"], dtype=np.float64)
        self._scale = np.asarray(weights["scaler_scale"], dtype=np.float64)
        self._log_idx = [i for i, f in enumerate(self.numeric) if f in self.log_features]

        # nn.Linear holds weight as [out, in] and computes x @ W.T + b. Keep that shape and
        # transpose here, once, rather than at every request.
        self._w0, self._b0 = np.asarray(weights["w0"]).T, np.asarray(weights["b0"])
        self._w1, self._b1 = np.asarray(weights["w1"]).T, np.asarray(weights["b1"])
        self._w2, self._b2 = np.asarray(weights["w2"]).T, np.asarray(weights["b2"])
        self._emb = [np.asarray(weights[f"emb{j}"]) for j in range(len(self.cat_vocab))]

        expected = 2 * self.hidden + len(self.numeric) + sum(e.shape[1] for e in self._emb)
        if self._w0.shape[0] != expected:
            raise ValueError(
                f"the head takes {self._w0.shape[0]} inputs but this configuration builds "
                f"{expected} (2x{self.hidden} embedding + {len(self.numeric)} numeric + "
                f"{sum(e.shape[1] for e in self._emb)} categorical). The weights and the meta "
                f"are from different runs, and the model would score confident nonsense.")

    @property
    def zero_embedding(self) -> np.ndarray:
        """A cold account. What the network saw for every node absent from the train graph."""
        return np.zeros(self.hidden, dtype=np.float64)

    def _edge_vector(self, features: dict) -> np.ndarray:
        """The 24 numerics, preprocessed EXACTLY as training did, plus the three embeddings.

        log1p then standardise, in that order, then clip. The order is not interchangeable:
        standardising is affine and skew is invariant under affine maps, so a scaler applied
        to raw `max_amount_1h` (which reaches 5.5e11) recentres the outliers without taming
        them. That is not a hypothetical — it is what held this GNN at 0.020 PR-AUC until it
        was fixed, and the trees never showed a symptom because trees are scale-invariant.
        """
        num = np.array([float(features.get(f, 0.0)) for f in self.numeric], dtype=np.float64)
        num[self._log_idx] = np.log1p(np.maximum(num[self._log_idx], 0.0))
        num = np.clip((num - self._mean) / self._scale, -self.clip, self.clip)

        embedded = []
        for j, column in enumerate(self.cat_columns):
            # -1 is the train-fitted encoder's "category I have never seen". The network's
            # convention is index = code + 1, so -1 lands on row 0 — which has its own
            # learned vector, because an unknown currency is itself a signal.
            code = int(features.get(column, -1))
            idx = int(np.clip(code + 1, 0, self.cat_vocab[j] - 1))
            embedded.append(self._emb[j][idx])

        return np.concatenate([num, *embedded])

    def margin(self, h_src: np.ndarray, h_dst: np.ndarray, features: dict) -> float:
        """
        The head's logit. A MARGIN, deliberately — never a probability.

        Sigmoid saturates: above 37 it returns exactly 1.0 in float64, and every row above
        that point becomes one indistinguishable value. On the LightGBM half of this platform
        that deleted the ordering of 1,097 of every 400,000 rows — precisely the rows an
        analyst opens first. This model must not repeat it, so nothing here squashes.
        """
        x = np.concatenate([h_src, h_dst, self._edge_vector(features)])
        x = _relu(x @ self._w0 + self._b0)
        x = _relu(x @ self._w1 + self._b1)
        return float(x @ self._w2 + self._b2)

    def margins(self, h_src: np.ndarray, h_dst: np.ndarray,
                numeric: np.ndarray, codes: np.ndarray) -> np.ndarray:
        """
        The same arithmetic, for many rows at once.

        Serving scores one transaction and does not need this. OFFLINE does: the blend gate has
        to score the whole test split to find out whether the ensemble earns its weight, and a
        Python loop over 4.8M rows calling `margin()` is twenty minutes of interpreter overhead
        to do a matrix multiply. Same weights, same preprocessing, same result — the parity test
        holds this against `margin()` row by row.

        `numeric` is [n, 24] RAW (pre-log, pre-scale); `codes` is [n, 3] of the encoder's integer
        codes, where -1 means "never seen" and lands on embedding row 0.
        """
        num = np.asarray(numeric, dtype=np.float64).copy()
        num[:, self._log_idx] = np.log1p(np.maximum(num[:, self._log_idx], 0.0))
        num = np.clip((num - self._mean) / self._scale, -self.clip, self.clip)

        codes = np.asarray(codes, dtype=np.int64)
        embedded = [self._emb[j][np.clip(codes[:, j] + 1, 0, self.cat_vocab[j] - 1)]
                    for j in range(len(self.cat_vocab))]

        x = np.hstack([np.asarray(h_src, dtype=np.float64),
                       np.asarray(h_dst, dtype=np.float64), num, *embedded])
        x = _relu(x @ self._w0 + self._b0)
        x = _relu(x @ self._w1 + self._b1)
        return (x @ self._w2 + self._b2).ravel()
