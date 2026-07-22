"""IBM AML (anti-money-laundering) modelling package.

Layout:
    config.py  — schema, paths, feature lists, split fractions
    data.py    — loading, point-in-time feature engineering, temporal 3-way split
    train_gbm.py — LightGBM baseline (runs on CPU)
    gnn.py     — GraphSAGE edge classifier (needs a GPU; see notebooks/)
"""
