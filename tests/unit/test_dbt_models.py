"""
Static checks on the dbt layer — no warehouse required.

These catch the class of bug that had lived here unnoticed: models selecting from a
`{{ source() }}` that no job ever writes, `{{ ref() }}` to a deleted model, and
schema.yml documenting columns the SQL stopped producing. dbt itself only surfaces
these at `dbt run` against a live warehouse, which nothing in CI does.
"""
import re
from pathlib import Path

import pytest
import yaml

DBT = Path(__file__).resolve().parents[2] / "pipelines" / "dbt" / "models"

MODEL_FILES = sorted(DBT.rglob("*.sql"))
SCHEMA_FILES = sorted(DBT.rglob("schema.yml"))

# Columns of the retired Nigerian schema. None may reappear.
STALE_COLUMNS = ("amount_ngn", "sender_account", "receiver_account", "payment_channel",
                 "merchant_category", "device_hash", "device_used", "is_fraud",
                 "ip_address")


def model_names():
    return {p.stem for p in MODEL_FILES}


def declared_sources():
    names = set()
    for path in SCHEMA_FILES:
        doc = yaml.safe_load(path.read_text()) or {}
        for source in doc.get("sources", []):
            for table in source.get("tables", []):
                names.add((source["name"], table["name"]))
    return names


@pytest.mark.parametrize("path", MODEL_FILES, ids=lambda p: p.stem)
def test_every_ref_points_at_a_model_that_exists(path):
    refs = re.findall(r"{{\s*ref\(\s*['\"]([^'\"]+)['\"]\s*\)\s*}}", path.read_text())
    missing = set(refs) - model_names()
    assert not missing, f"{path.name} refs deleted models: {missing}"


@pytest.mark.parametrize("path", MODEL_FILES, ids=lambda p: p.stem)
def test_every_source_is_declared(path):
    sources = re.findall(
        r"{{\s*source\(\s*['\"]([^'\"]+)['\"]\s*,\s*['\"]([^'\"]+)['\"]\s*\)\s*}}",
        path.read_text())
    missing = set(sources) - declared_sources()
    assert not missing, f"{path.name} selects from undeclared sources: {missing}"


@pytest.mark.parametrize("path", MODEL_FILES, ids=lambda p: p.stem)
def test_no_model_references_the_retired_schema(path):
    # Comments explain what was removed, so only look at the SQL.
    sql = "\n".join(line for line in path.read_text().splitlines()
                    if not line.strip().startswith("--"))
    found = [c for c in STALE_COLUMNS if c in sql]
    assert not found, f"{path.name} still uses Nigerian columns: {found}"


@pytest.mark.parametrize("path", SCHEMA_FILES, ids=lambda p: p.parent.name)
def test_schema_yml_documents_only_models_that_exist(path):
    doc = yaml.safe_load(path.read_text()) or {}
    documented = {m["name"] for m in doc.get("models", [])}
    missing = documented - model_names()
    assert not missing, f"{path} documents deleted models: {missing}"


def test_the_risk_tier_is_not_computed_from_the_label():
    """
    laundering_tx_count may be reported, but a tier derived from it would only ever
    re-identify accounts already caught — and it is the same target leakage that
    took the old model to a fake ROC-AUC of 0.90.
    """
    sql = (DBT / "marts" / "dim_account_risk_tier.sql").read_text()
    tier_expression = sql[sql.index("structural_risk_tier") - 600:sql.index("structural_risk_tier")]
    assert "laundering" not in tier_expression.lower()


def test_only_alerting_windows_are_staged():
    # The Iceberg alert table holds no LOW_RISK rows, so nothing downstream should
    # claim to accept them.
    doc = yaml.safe_load((DBT / "staging" / "schema.yml").read_text())
    alerts = next(m for m in doc["models"] if m["name"] == "stg_fraud_alerts")
    risk = next(c for c in alerts["columns"] if c["name"] == "fraud_risk")
    accepted = next(t for t in risk["tests"] if isinstance(t, dict))
    assert "LOW_RISK" not in accepted["accepted_values"]["values"]
