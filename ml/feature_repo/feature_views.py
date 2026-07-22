"""
Feast views over the Iceberg gold tables.

The account's cumulative money-flow history — the four features
the trained LightGBM actually consumes, materialised from the same aggregation the
training frame computes with a prior-rows-only window.
"""
from datetime import timedelta

from feast import FeatureView, Field
from feast.infra.offline_stores.contrib.spark_offline_store.spark_source import SparkSource
from feast.types import Float64, Int64

from entities import account

# Written by pipelines/spark/gold_features.py: account_features().
account_source = SparkSource(
    name="account_source",
    table="lakehouse.gold_serving.account_features",
    timestamp_field="updated_at",
)

# ttl slightly over 24h so a late batch run does not blank the online store.
# A miss is not neutral here: it looks like an account with no history at all.
account_features_view = FeatureView(
    name="account_features",
    entities=[account],
    ttl=timedelta(hours=25),
    schema=[
        # Feeds src_outdeg / src_amt_cum when this account is the sender.
        Field(name="out_degree", dtype=Int64),
        Field(name="out_amount", dtype=Float64),
        # Feeds dst_indeg / dst_amt_cum when it is the receiver.
        Field(name="in_degree", dtype=Int64),
        Field(name="in_amount", dtype=Float64),
        # Not model inputs today; used by the rules engine and investigations.
        Field(name="distinct_receivers", dtype=Int64),
        Field(name="distinct_senders", dtype=Int64),
    ],
    source=account_source,
    online=True,
)