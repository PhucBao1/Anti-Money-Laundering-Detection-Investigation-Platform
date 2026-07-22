"""
Great Expectations quality gate, between Bronze->Silver and Silver->Gold.

Called by pipelines/airflow/dags/daily_batch_etl.py. Raises on failure, which fails
the task, which stops gold from being rebuilt out of dirty silver.
"""
import great_expectations as gx
import great_expectations.expectations as gxe

# The seven payment formats present in the source, normalised to lower case by the
# ingestion contract before they reach Kafka.
VALID_PAYMENT_FORMATS = [
    "ach", "bitcoin", "cash", "cheque", "credit card", "reinvestment", "wire",
]

# Any per-account aggregate of the label is target leakage. Gold must never carry one.
FORBIDDEN_SUBSTRINGS = ("fraud_rate", "laundering_rate", "target_enc")


def _validate(spark_df, suite_name: str, expectations: list):
    context = gx.get_context(mode="ephemeral")
    source = context.data_sources.add_spark(name=f"{suite_name}_source")
    asset = source.add_dataframe_asset(name=suite_name)
    batch = asset.add_batch_definition_whole_dataframe("batch").get_batch(
        batch_parameters={"dataframe": spark_df})

    suite = context.suites.add(gx.ExpectationSuite(name=suite_name))
    for expectation in expectations:
        suite.add_expectation(expectation)
    return batch.validate(suite)


def _raise_on_failure(results, label: str) -> bool:
    if not results.success:
        failed = [r.expectation_config.type for r in results.results if not r.success]
        raise RuntimeError(f"{label} validation FAILED — {len(failed)} expectation(s): {failed}")
    print(f"{label} validation PASSED — {len(results.results)} expectations checked")
    return True


def run_silver_validation(spark_df) -> bool:
    """
    Silver is the contract-conformant copy of bronze. What we assert is what the
    rest of the platform is entitled to assume.
    """
    results = _validate(spark_df, "silver_transactions", [
        # Uniqueness is the load-bearing one: the id is a deterministic hash, and the
        # MERGE into silver is idempotent only if it really identifies a transaction.
        gxe.ExpectColumnValuesToNotBeNull(column="transaction_id"),
        gxe.ExpectColumnValuesToBeUnique(column="transaction_id"),

        gxe.ExpectColumnValuesToNotBeNull(column="event_time"),
        gxe.ExpectColumnValuesToNotBeNull(column="src_node"),
        gxe.ExpectColumnValuesToNotBeNull(column="dst_node"),

        # No upper bound invented here: the source genuinely contains transfers of
        # 7.4e7 and up, and a made-up ceiling would fail the gate on real data.
        gxe.ExpectColumnValuesToBeBetween(column="amount_paid", min_value=0.01),
        gxe.ExpectColumnValuesToBeBetween(column="amount_received", min_value=0.01),

        gxe.ExpectColumnValuesToBeInSet(column="payment_format",
                                        value_set=VALID_PAYMENT_FORMATS),
        gxe.ExpectColumnValuesToBeInSet(column="is_laundering", value_set=[True, False]),
    ])
    return _raise_on_failure(results, "Silver")


def assert_no_label_leakage(columns) -> None:
    """
    A gold table must not carry a feature derived from `is_laundering`.

    This is not a data-quality nicety. The previous gold job emitted
    `historical_fraud_rate = fraud_tx_count / total_tx_count` over rows that
    included the row being scored, and a model trained on it reported a fake
    ROC-AUC of 0.90 on a dataset whose honest ceiling was 0.60.
    """
    offenders = [c for c in columns
                 if any(bad in c.lower() for bad in FORBIDDEN_SUBSTRINGS)]
    if offenders:
        raise RuntimeError(f"label leakage: gold carries target-derived columns {offenders}")


def run_gold_validation(spark_df, table_name: str) -> bool:
    assert_no_label_leakage(spark_df.columns)

    stamped = next((c for c in ("processed_at", "updated_at") if c in spark_df.columns), None)
    if stamped is None:
        raise RuntimeError(f"gold table {table_name} carries no write timestamp")
    expectations = [gxe.ExpectColumnValuesToNotBeNull(column=stamped)]

    if "account" in spark_df.columns:          # gold_serving.account_features
        expectations += [
            gxe.ExpectColumnValuesToNotBeNull(column="account"),
            gxe.ExpectColumnValuesToBeBetween(column="out_degree", min_value=0),
            gxe.ExpectColumnValuesToBeBetween(column="in_degree", min_value=0),
        ]

    if "src_outdeg" in spark_df.columns:       # gold.transaction_features
        # A prior-rows-only window cannot produce a negative count, and a first
        # transaction must be zero, not null.
        expectations += [
            gxe.ExpectColumnValuesToBeBetween(column="src_outdeg", min_value=0),
            gxe.ExpectColumnValuesToNotBeNull(column="src_amt_cum"),
        ]

    results = _validate(spark_df, f"gold_{table_name}", expectations)
    return _raise_on_failure(results, f"Gold [{table_name}]")


GOLD_TABLES = {
    "transaction_features": "lakehouse.gold.transaction_features",
    "account_features": "lakehouse.gold_serving.account_features",
}


if __name__ == "__main__":
    import sys

    from pipelines.spark.session import create_spark_session

    # `silver` guards the MERGE output; `gold` guards what the model trains on, and
    # is the only place assert_no_label_leakage runs outside the unit tests.
    layer = sys.argv[1] if len(sys.argv) > 1 else "silver"
    spark = create_spark_session(f"gx_{layer}_gate")

    if layer == "silver":
        run_silver_validation(spark.read.table("lakehouse.silver.transactions"))
    elif layer == "gold":
        for name, table in GOLD_TABLES.items():
            run_gold_validation(spark.read.table(table), name)
    else:
        raise SystemExit(f"unknown layer {layer!r}: expected 'silver' or 'gold'")
