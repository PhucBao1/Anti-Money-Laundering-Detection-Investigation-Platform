"""
Flink streaming job: windowed velocity and fan-in features for the AML stream.

Shape of the job
----------------
    transactions.raw (Avro v2)
        -> sender_velocity_1h   (view)  -> Kafka fraud.velocity.features
                                        -> Iceberg gold_serving.velocity_features
                                        -> Kafka fraud.alerts.velocity
        -> receiver_fanin_1h    (view)  -> Kafka fraud.fanin.features

The aggregates live in VIEWS, and every sink selects from a view. Writing the same
aggregate twice — once for the online sink, once for the offline one — is precisely
how the online and offline feature definitions drift apart.

All inserts go into a single StatementSet, so Flink plans them as ONE job sharing
one scan of the Kafka source. Submitting them separately would open four consumer
groups over the same topic.
"""
import os
import re
from pathlib import Path

from pyflink.common.restart_strategy import RestartStrategies
from pyflink.datastream import CheckpointingMode, StreamExecutionEnvironment
from pyflink.table import EnvironmentSettings, StreamTableEnvironment

from services.streaming_engine.core.config.config import settings

SQL_ROOT = Path(__file__).resolve().parents[1] / "core" / "sql"

# Order matters: sources, then views built on them, then sinks, then the inserts.
#
# The audit pipeline (fraud.decisions.audit -> Iceberg) shares this job rather than
# running as a second deployment. It reads a different topic and writes a different
# table, so it is an independent dataflow; keeping it here means operating one Flink
# cluster instead of two, at the cost of a shared failure domain — restarting the
# velocity pipeline also restarts the audit sink. Both resume from their own
# checkpointed offsets, so nothing is lost, only delayed. This would be a poor trade
# at a scale where the two need to be tuned or scaled apart.
ICEBERG_ENABLED = os.getenv("ICEBERG_ENABLED", "true").lower() == "true"

SOURCE_DDL = ["source/kafka_source.sql"]
if ICEBERG_ENABLED:
    SOURCE_DDL.append("source/audit_source.sql")

VIEW_DDL = ["views/deduped_transactions.sql",  # every aggregate reads this, not the raw topic
            "views/sender_velocity_1h.sql", "views/receiver_fanin_1h.sql",
            "views/sender_alerts.sql",   # reads sender_velocity_1h
            "views/account_state.sql"]   # unbounded aggregate, not a window

SINK_DDL = [
    "sink/velocity_features_kafka_sink.sql",
    "sink/fanin_features_kafka_sink.sql",
    "sink/account_state_kafka_sink.sql",
    "sink/velocity_alerts_kafka_sink.sql",
]
INSERTS = [
    "transformations/velocity_to_kafka.sql",
    "transformations/fanin_to_kafka.sql",
    "transformations/account_state_to_kafka.sql",
    "transformations/alerts_to_kafka.sql",
]
if ICEBERG_ENABLED:
    SINK_DDL += [
        "catalog/lakehouse.sql",
        "catalog/bronze.sql",
        "catalog/gold.sql",
        "catalog/gold_serving.sql",
        "sink/bronze_iceberg_sink.sql",
        "sink/velocity_features_iceberg_sink.sql",
        "sink/fraud_alerts_iceberg_sink.sql",
        "sink/fraud_audit_iceberg_sink.sql",
    ]
    INSERTS += [
        "transformations/raw_to_bronze.sql",
        "transformations/velocity_to_iceberg.sql",
        "transformations/alerts_to_iceberg.sql",
        "transformations/audit_to_iceberg.sql",
    ]


PLAIN_LOGIN_MODULE = ("org.apache.flink.kafka.shaded.org.apache.kafka.common.security"
                      ".plain.PlainLoginModule")


def _configure_kafka_auth() -> None:
    """
    Fill in the ${KAFKA_*} placeholders the SQL files now reference, before load_sql() expands
    them. Event Hubs' Kafka endpoint needs SASL_SSL with the connection string as the password
    and the literal string "$ConnectionString" as the username — Terraform hands this job the
    connection string alone (KAFKA_SASL_PASSWORD, the same secret every other service reads), and
    the JAAS line is assembled here rather than in Terraform, which has no clean way to
    interpolate a secret into the middle of a larger string.
    """
    if os.getenv("KAFKA_SECURITY_PROTOCOL", "PLAINTEXT") == "SASL_SSL":
        os.environ["KAFKA_SASL_MECHANISM"] = "PLAIN"
        os.environ["KAFKA_SASL_JAAS_CONFIG"] = (
            f'{PLAIN_LOGIN_MODULE} required '
            f'username="$ConnectionString" password="{os.environ["KAFKA_SASL_PASSWORD"]}";')
    else:
        # Local dev: PLAINTEXT ignores these, but load_sql() still requires every ${VAR} in the
        # SQL to resolve to something.
        os.environ.setdefault("KAFKA_SECURITY_PROTOCOL", "PLAINTEXT")
        os.environ.setdefault("KAFKA_SASL_MECHANISM", "PLAIN")
        os.environ.setdefault(
            "KAFKA_SASL_JAAS_CONFIG",
            f'{PLAIN_LOGIN_MODULE} required username="unused" password="unused";')


def load_sql(relative_path: str) -> str:
    """
    Read one statement, expand ${VARS} from the environment, strip the trailing
    semicolon — Flink's execute_sql and add_insert_sql take a single statement and
    reject the terminator.
    """
    text = (SQL_ROOT / relative_path).read_text()
    expanded = os.path.expandvars(text)

    unresolved = set(re.findall(r"\$\{(\w+)\}", expanded))
    if unresolved:
        raise RuntimeError(
            f"{relative_path}: unset environment variables {sorted(unresolved)}")

    return expanded.strip().rstrip(";")


def build_streaming_job():
    _configure_kafka_auth()

    env = StreamExecutionEnvironment.get_execution_environment()
    env.set_restart_strategy(RestartStrategies.fixed_delay_restart(3, 10000))
    env.enable_checkpointing(settings.CHECKPOINT_INTERVAL_MS, CheckpointingMode.EXACTLY_ONCE)

    t_env = StreamTableEnvironment.create(
        env, environment_settings=EnvironmentSettings.new_instance().in_streaming_mode().build())

    t_env.get_config().set("table.exec.state.ttl", "0")
    # Casting TIMESTAMP_LTZ to TIMESTAMP uses the session zone; every stored time is UTC.
    t_env.get_config().set("table.local-time-zone", "UTC")

    for statement in SOURCE_DDL + VIEW_DDL + SINK_DDL:
        t_env.execute_sql(load_sql(statement))

    stmt = t_env.create_statement_set()
    for insert in INSERTS:
        stmt.add_insert_sql(load_sql(insert))
    result = stmt.execute()
    result.wait()


if __name__ == "__main__":
    build_streaming_job()
