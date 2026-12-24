"""
The real Flink SQL, executed by a real Flink planner.

The previous version of this file simulated a TUMBLE window in Python while the job
actually ran a HOP — it could not have caught any change to the SQL, which is the
only thing it claimed to test. Here the views are the ones the job loads from disk;
only the Kafka source is swapped for an in-memory table, because a window's
semantics do not depend on where the rows came from.
"""
from pathlib import Path

import pytest
from pyflink.table import EnvironmentSettings, TableEnvironment

SQL_ROOT = Path(__file__).resolve().parents[2] / "services" / "streaming_engine" / "core" / "sql"


def load_sql(relative_path: str) -> str:
    return (SQL_ROOT / relative_path).read_text().strip().rstrip(";")


def table_columns(relative_path: str) -> list[str]:
    """Column names of a CREATE TABLE, ignoring comments and the PRIMARY KEY clause."""
    text = "\n".join(line for line in load_sql(relative_path).splitlines()
                     if line.strip() and not line.strip().startswith("--"))
    body = text[text.index("(") + 1:text.rindex(")", 0, text.index("WITH"))]
    return [line.strip().rstrip(",").split()[0] for line in body.splitlines()
            if line.strip() and not line.strip().upper().startswith("PRIMARY KEY")]


def tx(tid, minute, src_bank, src_acc, dst_bank, dst_acc, paid):
    return (f"('{tid}', TIMESTAMP '2022-09-01 00:{minute:02d}:00', '{src_bank}', "
            f"'{src_acc}', '{dst_bank}', '{dst_acc}', CAST({paid} AS DOUBLE), 'US Dollar', "
            f"CAST({paid} AS DOUBLE), 'US Dollar', 'ach', FALSE)")


@pytest.fixture
def t_env():
    """
    Batch mode over a bounded VALUES table, so the windows close and results can be
    collected synchronously. HOP and GROUP BY mean the same thing in both modes;
    what batch drops is only the incremental emission.
    """
    return TableEnvironment.create(EnvironmentSettings.in_batch_mode())


def run_view(t_env, view_file, rows, select, deps=()):
    values = ",\n".join(rows)
    t_env.execute_sql(f"""
        CREATE TEMPORARY VIEW raw_values AS
        SELECT * FROM (VALUES {values}) AS t (
            transaction_id, event_time, from_bank, from_account, to_bank, to_account,
            amount_paid, pay_currency, amount_received, recv_currency,
            payment_format, is_laundering)
    """)
    # src_node/dst_node are computed columns on the real source table; project them
    # here so the view under test sees exactly the schema it expects.
    t_env.execute_sql("""
        CREATE TEMPORARY VIEW raw_transactions AS
        SELECT *, from_bank || '_' || from_account AS src_node,
                  to_bank || '_' || to_account AS dst_node
        FROM raw_values
    """)
    # In production the aggregates read `deduped_transactions`, a ROW_NUMBER over
    # PROCTIME. Batch mode has no processing-time attribute, and these fixtures give
    # every row a distinct id, so dedup is the identity here. What the real view adds
    # — dropping a second copy of a transaction_id — is asserted separately, from the
    # SQL text, and was measured against a live cluster.
    t_env.execute_sql("CREATE TEMPORARY VIEW deduped_transactions AS SELECT * FROM raw_transactions")
    for dep in deps:
        t_env.execute_sql(load_sql(dep))
    t_env.execute_sql(load_sql(view_file))
    view_name = view_file.split("/")[-1].removesuffix(".sql")
    return list(t_env.execute_sql(f"SELECT {select} FROM {view_name}").collect())


def widest(rows, count_index=1, key=None):
    """HOP emits one row per overlapping window; the fullest one holds every event."""
    candidates = [r for r in rows if key is None or r[0] == key]
    return max(candidates, key=lambda r: r[count_index])


def test_sender_velocity_counts_only_that_account(t_env):
    rows = [tx("t1", 0, "01", "AAA", "02", "X", 100),
            tx("t2", 5, "01", "AAA", "02", "Y", 200),
            tx("t3", 6, "01", "BBB", "02", "X", 999)]
    got = run_view(t_env, "views/sender_velocity_1h.sql", rows,
                   "account, tx_count_1h, total_amount_1h, distinct_receivers_1h")

    aaa = widest(got, key="01_AAA")
    assert aaa[1] == 2
    assert aaa[2] == 300.0
    assert aaa[3] == 2                       # fan-out: X and Y
    assert widest(got, key="01_BBB")[1] == 1  # BBB's 999 never enters AAA's window


def test_node_identity_separates_same_account_at_different_banks(t_env):
    # Account "AAA" at bank 01 and at bank 02 must never share velocity state.
    rows = [tx("t1", 0, "01", "AAA", "03", "X", 100),
            tx("t2", 1, "02", "AAA", "03", "X", 100)]
    got = run_view(t_env, "views/sender_velocity_1h.sql", rows, "account, tx_count_1h")

    assert {r[0] for r in got} == {"01_AAA", "02_AAA"}
    assert all(r[1] == 1 for r in got)


def test_cross_bank_ratio(t_env):
    rows = [tx("t1", 0, "01", "AAA", "01", "X", 100),   # stays in bank
            tx("t2", 1, "01", "AAA", "02", "Y", 100),   # crosses
            tx("t3", 2, "01", "AAA", "03", "Z", 100),   # crosses
            tx("t4", 3, "01", "AAA", "04", "W", 100)]   # crosses
    got = run_view(t_env, "views/sender_velocity_1h.sql", rows,
                   "tx_count_1h, cross_bank_ratio_1h")

    full = widest(got, count_index=0)
    assert full[0] == 4
    assert full[1] == pytest.approx(0.75)


def test_receiver_fanin_sees_many_senders(t_env):
    # A mule: three distinct senders at three distinct banks pay one account. No
    # sender-side feature can see this — each sender alone looks unremarkable.
    rows = [tx("t1", 0, "01", "A", "09", "MULE", 100),
            tx("t2", 1, "02", "B", "09", "MULE", 100),
            tx("t3", 2, "03", "C", "09", "MULE", 100)]
    got = run_view(t_env, "views/receiver_fanin_1h.sql", rows,
                   "account, tx_count_in_1h, distinct_senders_1h, distinct_sender_banks_1h")

    mule = widest(got, key="09_MULE")
    assert (mule[1], mule[2], mule[3]) == (3, 3, 3)


def test_the_two_velocity_sinks_have_identical_columns():
    """
    The Kafka sink feeds serving; the Iceberg sink feeds training. If their columns
    diverge, the model trains on one feature set and scores with another.
    """
    assert table_columns("sink/velocity_features_kafka_sink.sql") == \
           table_columns("sink/velocity_features_iceberg_sink.sql")


def test_no_sql_references_the_retired_nigerian_schema():
    stale = ("sender_account", "receiver_account", "amount_ngn", "device_hash",
             "ip_address", "payment_channel", "is_fraud")
    offenders = {p.name: [t for t in stale if t in p.read_text()]
                 for p in SQL_ROOT.rglob("*.sql")}
    offenders = {k: v for k, v in offenders.items() if v}
    assert not offenders, f"stale v1 columns still referenced: {offenders}"


def test_alert_tiers_follow_the_typologies(t_env):
    # SCATTER: 12 receivers, every payment crossing a bank boundary.
    rows = [tx(f"t{i}", i, "01", "AAA", f"{i+10:02d}", f"R{i}", 100) for i in range(12)]
    got = run_view(t_env, "views/sender_alerts.sql", rows, "account, fraud_risk",
                   deps=("views/sender_velocity_1h.sql",))
    assert "HIGH_RISK" in {r[1] for r in got}


def test_a_quiet_account_is_low_risk(t_env):
    rows = [tx("t1", 0, "01", "AAA", "01", "X", 100)]
    got = run_view(t_env, "views/sender_alerts.sql", rows, "fraud_risk",
                   deps=("views/sender_velocity_1h.sql",))
    assert {r[0] for r in got} == {"LOW_RISK"}


def test_only_alerts_reach_iceberg():
    """
    The Kafka sink carries every window (the dashboard needs to know an account is
    quiet); the Iceberg table must carry only alerts, or every downstream count is
    diluted by the LOW_RISK majority.
    """
    kafka = load_sql("transformations/alerts_to_kafka.sql")
    iceberg = load_sql("transformations/alerts_to_iceberg.sql")
    assert "WHERE" not in kafka.upper()
    assert "WHERE fraud_risk <> 'LOW_RISK'" in iceberg


def test_alert_classification_is_defined_once():
    # The CASE must live in the view, not be copy-pasted into each INSERT.
    for insert in ("transformations/alerts_to_kafka.sql", "transformations/alerts_to_iceberg.sql"):
        assert "CASE" not in load_sql(insert).upper()
    assert "CASE" in load_sql("views/sender_alerts.sql").upper()


# ---------------------------------------------------------------- audit trail

def test_audit_insert_keeps_only_decisions(t_env):
    """
    The audit topic also carries shadow scores. Counting a shadow score as a
    decision would inflate every precision number computed from the audit table.
    """
    t_env.execute_sql("""
        CREATE TEMPORARY VIEW raw_audit_events AS
        SELECT * FROM (VALUES
            ('tx1', 'A', 'B', 'BLOCK',   0.91, MAP['log_paid', 1.0],
             TIMESTAMP '2022-09-01 00:00:00', 'audit'),
            ('tx2', 'A', 'B', 'APPROVE', 0.02, MAP['log_paid', 1.0],
             TIMESTAMP '2022-09-01 00:01:00', 'audit'),
            ('tx3', 'A', 'B', 'BLOCK',   0.77, MAP['log_paid', 1.0],
             TIMESTAMP '2022-09-01 00:02:00', 'shadow'),
            (CAST(NULL AS STRING), 'A', 'B', 'BLOCK', 0.5, MAP['log_paid', 1.0],
             TIMESTAMP '2022-09-01 00:03:00', 'audit')
        ) AS t (transaction_id, sender_node, receiver_node, decision, risk_score,
                feature_snapshot, `timestamp`, event_type)
    """)
    insert = load_sql("transformations/audit_to_iceberg.sql")
    select = insert[insert.upper().index("SELECT"):]
    rows = list(t_env.execute_sql(select).collect())

    ids = {r[0] for r in rows}
    assert ids == {"tx1", "tx2"}          # shadow dropped, null id dropped
    # `timestamp` is reserved; the insert must alias it to the sink's column name.
    assert "decided_at" in select


def test_the_audit_source_reads_the_time_the_scorer_writes(t_env, tmp_path):
    """Every decision used to land with a NULL time: Flink cannot read "+00:00"."""
    import json

    from tests.factories import decision_event

    (tmp_path / "events.json").write_text(json.dumps(
        decision_event(timestamp="2026-12-25T01:02:03.456789+00:00")) + "\n")
    ddl = load_sql("source/audit_source.sql")
    columns = ddl[:ddl.index("WITH (")]
    t_env.get_config().set("table.local-time-zone", "UTC")
    t_env.execute_sql(columns + f"""WITH (
        'connector' = 'filesystem', 'path' = '{tmp_path}', 'format' = 'json',
        'json.timestamp-format.standard' = 'ISO-8601',
        'json.ignore-parse-errors' = 'true')""")

    select = load_sql("transformations/audit_to_iceberg.sql")
    select = select[select.index("SELECT"):]
    rows = list(t_env.execute_sql(
        f"SELECT CAST(decided_at AS STRING), risk_score FROM ({select})").collect())
    assert [tuple(r) for r in rows] == [("2026-12-25 01:02:03.456", 0.2227)]


def test_the_audit_sink_upserts_rather_than_appends():
    """
    Kafka is at-least-once and Flink replays from its last checkpoint. An
    append-only sink would write a decision twice and halve every downstream
    precision number.
    """
    ddl = load_sql("sink/fraud_audit_iceberg_sink.sql")
    assert "PRIMARY KEY (transaction_id) NOT ENFORCED" in ddl
    assert "'write.upsert.enabled' = 'true'" in ddl
    assert "'format-version' = '2'" in ddl   # upsert needs v2 equality deletes


def test_the_audit_source_starts_from_the_beginning():
    # The audit trail is a compliance record; `latest` would silently drop whatever
    # the topic still held on a fresh deployment.
    ddl = load_sql("source/audit_source.sql")
    assert "'scan.startup.mode' = 'earliest-offset'" in ddl
    assert "'json.ignore-parse-errors' = 'true'" in ddl


# ------------------------------------------------- running per-account state

def test_account_state_folds_both_roles_into_one_row(t_env):
    """
    An account sends and receives. The view unions both roles under one key, so the
    sink emits one state row per account rather than forcing serving to read two.
    """
    rows = [tx("t1", 0, "01", "A", "02", "B", 100),
            tx("t2", 1, "02", "B", "03", "C", 40)]
    got = run_view(t_env, "views/account_state.sql", rows,
                   "account, out_degree, out_amount, in_degree, in_amount")

    by_account = {r[0]: r for r in got}
    assert set(by_account) == {"01_A", "02_B", "03_C"}

    # B received 100 and sent 40 — one row, both halves.
    b = by_account["02_B"]
    assert (b[1], b[2], b[3], b[4]) == (1, 40.0, 1, 100.0)

    # A only sends; C only receives. Neither is dropped.
    assert by_account["01_A"][3] == 0
    assert by_account["03_C"][1] == 0


def test_account_state_accumulates_without_a_window(t_env):
    # Three sends from one account, spread over two hours: a HOP window would put
    # them in different buckets. An unbounded aggregate keeps one running total.
    rows = [tx("t1", 0, "01", "A", "02", "X", 100),
            tx("t2", 30, "01", "A", "02", "Y", 200),
            tx("t3", 59, "01", "A", "02", "Z", 400)]
    got = run_view(t_env, "views/account_state.sql", rows,
                   "account, out_degree, out_amount")

    a = next(r for r in got if r[0] == "01_A")
    assert a[1] == 3
    assert a[2] == 700.0


def test_the_account_state_view_uses_no_window():
    # A HOP/TUMBLE/CUMULATE here would reset the totals and drop late events.
    sql = load_sql("views/account_state.sql").upper()
    for windowing in ("HOP(", "TUMBLE(", "CUMULATE("):
        assert windowing not in sql


def test_the_account_state_sink_upserts():
    """
    An unbounded GROUP BY emits a changelog: each new transaction retracts the
    account's previous row. The plain kafka connector rejects update streams with
    "Table sink doesn't support consuming update changes".
    """
    ddl = load_sql("sink/account_state_kafka_sink.sql")
    assert "'connector' = 'upsert-kafka'" in ddl
    assert "PRIMARY KEY (account) NOT ENFORCED" in ddl


@pytest.mark.parametrize("sink", [
    "sink/bronze_iceberg_sink.sql",
    "sink/velocity_features_iceberg_sink.sql",
    "sink/fraud_alerts_iceberg_sink.sql",
    "sink/fraud_audit_iceberg_sink.sql",
])
def test_every_iceberg_sink_upserts(sink):
    """
    Flink's sinks default to at-least-once: on recovery the job replays from its last
    checkpoint and re-emits rows it had already written. An append-only Iceberg table
    then holds each of them twice — and these tables are what the model trains on and
    what dbt counts. Upsert on a primary key absorbs the replay.
    """
    ddl = load_sql(sink)
    assert "'write.upsert.enabled' = 'true'" in ddl
    assert "PRIMARY KEY" in ddl
    assert "'format-version' = '2'" in ddl   # equality deletes need v2


def test_the_two_alert_streams_have_distinct_names():
    """
    `fraud.alerts` (velocity alerts) and `fraud_alerts` (the scoring API's audit
    trail) differed by one character, meant different things, and two Settings classes
    both called the topic FRAUD_ALERT_TOPIC. A consumer on the wrong one would have
    parsed plausible JSON and measured the wrong stream.
    """
    velocity = load_sql("sink/velocity_alerts_kafka_sink.sql")
    audit = load_sql("source/audit_source.sql")

    assert "'topic' = 'fraud.alerts.velocity'" in velocity
    assert "'topic' = 'fraud.decisions.audit'" in audit
    # Neither old name survives as a TOPIC. `gold.fraud_alerts` is still a legitimate
    # Iceberg table name, which is precisely why the topic needed a different one.
    topics = set()
    for path in SQL_ROOT.rglob("*.sql"):
        for line in path.read_text().splitlines():
            stripped = line.strip()
            if stripped.startswith("'topic'"):
                topics.add(stripped.split("=", 1)[1].strip().strip("',"))

    assert "fraud_alerts" not in topics
    assert "fraud.alerts" not in topics
    assert {"fraud.alerts.velocity", "fraud.decisions.audit"} <= topics


# ------------------------------------------------------------------- bronze

def test_bronze_keeps_every_row(t_env):
    """
    Bronze is the record of what arrived. The windowed views drop events that fall
    outside their watermark; this projection has no window, so nothing is filtered —
    which is exactly why Flink may own bronze at all.
    """
    insert = load_sql("transformations/raw_to_bronze.sql")
    body = "\n".join(line for line in insert.splitlines()
                      if not line.strip().startswith("--"))

    assert "WHERE" not in body.upper(), "bronze must not filter"
    for windowing in ("HOP(", "TUMBLE(", "CUMULATE(", "GROUP BY"):
        assert windowing not in body.upper()


def test_bronze_records_where_each_row_came_from():
    # Kafka Connect's S3 sink stored the payload alone. Without partition and offset,
    # bronze cannot answer "where did this row come from" during an investigation.
    source = load_sql("source/kafka_source.sql")
    assert "METADATA FROM 'partition'" in source
    assert "METADATA FROM 'offset'" in source
    assert "METADATA FROM 'timestamp'" in source

    sink = table_columns("sink/bronze_iceberg_sink.sql")
    assert {"kafka_partition", "kafka_offset", "ingest_time"} <= set(sink)


def test_bronze_upserts_on_the_deterministic_id():
    # Flink replays from its last checkpoint after a restart. The id is a hash of the
    # row, so a replayed row upserts onto itself instead of duplicating.
    ddl = load_sql("sink/bronze_iceberg_sink.sql")
    assert "PRIMARY KEY (transaction_id) NOT ENFORCED" in ddl
    assert "'write.upsert.enabled' = 'true'" in ddl


def test_bronze_does_not_store_derived_columns():
    # src_node/dst_node are bank||account. Silver recomputes them; bronze stores what
    # came off the wire.
    columns = set(table_columns("sink/bronze_iceberg_sink.sql"))
    assert "src_node" not in columns
    assert "dst_node" not in columns


@pytest.mark.parametrize("sink", [
    "sink/bronze_iceberg_sink.sql",
    "sink/velocity_features_iceberg_sink.sql",
    "sink/fraud_alerts_iceberg_sink.sql",
    "sink/fraud_audit_iceberg_sink.sql",
])
def test_iceberg_sinks_name_their_target_table(sink):
    """
    Flink's Iceberg connector reads `catalog-database` / `catalog-table`. It ignores
    `database-name` / `table-name` SILENTLY and falls back to the Flink table's own
    name, so the job wrote `default_database.bronze_transactions` while Spark read
    `lakehouse.bronze.raw_transactions`. Two tables, no error, no data.
    """
    ddl = load_sql(sink)
    assert "'catalog-database'" in ddl
    assert "'catalog-table'" in ddl
    assert "'database-name'" not in ddl
    assert "'table-name'" not in ddl


def test_iceberg_sinks_use_catalog_impl_for_jdbc():
    # Flink's connector accepts only hive/hadoop/rest as `catalog-type`.
    for path in (SQL_ROOT / "sink").glob("*iceberg*.sql"):
        ddl = path.read_text()
        assert "'catalog-type' = 'jdbc'" not in ddl, path.name
        assert "org.apache.iceberg.jdbc.JdbcCatalog" in ddl, path.name


def test_no_credential_is_hardcoded_in_the_sql():
    # The DDL used to carry `'jdbc.password' = 'password'` in plain text. main.py
    # expands ${VARS} from the environment and fails loudly on an unset one.
    for path in SQL_ROOT.rglob("*.sql"):
        body = "\n".join(line for line in path.read_text().splitlines()
                          if not line.strip().startswith("--"))
        assert "= 'password'" not in body, path.name
        assert "= 'admin'" not in body, path.name


# --------------------------------------------------- deduplication

def test_the_aggregates_read_the_deduped_stream_not_the_raw_topic():
    """
    MEASURED. Replaying the same 3,000 CSV rows twice put 6,000 records on
    transactions.raw. Bronze survived — upsert on the deterministic transaction_id
    collapsed them. The aggregates did not: account 070_100428660 reported
    out_degree=110 against a true 55, out_amount 283,332,196 against 141,666,098.
    Exactly 2.0x, on two of the four features the model leans on hardest.
    """
    for view in ("views/sender_velocity_1h.sql", "views/receiver_fanin_1h.sql",
                 "views/account_state.sql"):
        sql = load_sql(view)
        assert "deduped_transactions" in sql, view
        assert "raw_transactions" not in sql, f"{view} still counts duplicate records"


def test_bronze_reads_the_raw_stream():
    # Bronze records what ARRIVED, duplicates included; its upsert collapses them by
    # transaction_id. Reading the deduped view would hide the arrival from provenance.
    assert "FROM raw_transactions" in load_sql("transformations/raw_to_bronze.sql")


def test_dedup_keeps_the_first_arrival_per_transaction():
    sql = load_sql("views/deduped_transactions.sql")

    assert "ROW_NUMBER() OVER (PARTITION BY transaction_id ORDER BY proc_time ASC)" in sql
    assert "WHERE row_num = 1" in sql
    # proc_time, not event_time: both copies of a duplicate carry the same event_time
    # by construction, so ordering by it would keep an arbitrary one.
    assert "ORDER BY event_time" not in sql


def test_the_source_exposes_a_processing_time_attribute():
    assert "proc_time AS PROCTIME()" in load_sql("source/kafka_source.sql")


def test_no_job_wide_state_ttl_is_set():
    """
    `table.exec.state.ttl` is job-wide. It would bound the dedup operator, but it
    would equally expire `account_state` — and Flink never reads Redis, it only
    overwrites it, so an expired account resumes at zero and upserts out_degree=1 over
    the true 1,240. Forget and lie, with the job still healthy.
    """
    main = (SQL_ROOT.parents[1] / "src" / "main.py").read_text()
    assert 'set("table.exec.state.ttl", "0")' in main
