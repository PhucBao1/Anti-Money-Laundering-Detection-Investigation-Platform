"""
Cross-engine constants of the transaction contract. Dependency-free on purpose:
the Spark image imports this and has no pydantic, and the ML code imports it and
has no pyspark.
"""

# The fields that identify a transaction, in the order `make_transaction_id`
# hashes them.
#
# Also THE tie-break for point-in-time ordering. Source timestamps are
# minute-resolution and nearly every row ties with another (199,970 of the first
# 200,000), so ordering by event_time alone leaves the point-in-time window
# boundary to the engine — pandas' default sort is not even stable, and Spark's
# is arbitrary. Two individually-correct implementations then emit different
# features for the same transaction, which is train/serve skew that testing
# either side alone cannot catch.
#
# Consumers prepend their own time column: pandas "timestamp", Spark "event_time".
# Rows still tied after these columns are identical on every id field, i.e. the
# same transaction_id, which silver has already deduplicated.
ID_FIELDS = ("from_bank", "from_account", "to_bank", "to_account",
             "amount_paid", "pay_currency")

# Amounts must be read as float64. They reach 7.4e7, where one float32 ulp is 8:
# 73_966_883.0 rounds to 73_966_880.0. Since the id hashes f"{amount_paid:.2f}",
# a float32 reader derives a different id for ~9% of rows, and the idempotent
# MERGE on transaction_id stops being idempotent. The Avro contract says `double`.
AMOUNT_DTYPE = "float64"
