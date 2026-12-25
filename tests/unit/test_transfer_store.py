"""The local transfer store: built from gold, read by the investigation API."""
import pandas as pd
import pytest

pytest.importorskip("duckdb")

from case_manager import lakehouse
from pipelines.jobs import build_transfers


@pytest.fixture
def history(tmp_path, monkeypatch):
    import numpy as np

    gold = tmp_path / "gold" / "day=1"
    gold.mkdir(parents=True)
    rows = [(1, "2022-09-01 10:00", "020_A", "3_B", 100.0), (2, "2022-09-01 11:00", "3_B", "020_A", 40.0),
            (3, "2022-09-01 12:00", "3_B", "4_C", 60.0), (4, "2022-09-01 13:00", "020_A", "020_A", 5.0)]
    frame = pd.DataFrame(rows, columns=["row_id", "timestamp", "src_node", "dst_node", "amount"])
    frame["timestamp"] = pd.to_datetime(frame["timestamp"])
    frame["log_paid"] = np.log1p(frame.pop("amount")).astype("float32")
    frame = frame.assign(payment_format="wire", pay_currency="Euro", is_laundering=True)
    frame.to_parquet(gold / "part.parquet")
    assert build_transfers.build(str(tmp_path / "gold"), str(tmp_path / "out")) == 7
    monkeypatch.setattr(lakehouse, "SOURCE", "parquet")
    monkeypatch.setattr(lakehouse, "TRANSFERS_PATH", str(tmp_path / "out" / "transfers.parquet"))


@pytest.mark.parametrize("node", ["020_A", "20_A"])
def test_an_account_is_found_with_or_without_leading_zeros(history, node):
    found = lakehouse.account_history(node)
    assert (found["sent"], found["received"]) == (2, 2)
    assert found["total_sent"] == pytest.approx(105.0)
    assert [t["transaction_id"] for t in found["transfers"]] == ["4", "2", "1"], "newest first"


def test_the_answer_never_reaches_an_investigator(history):
    assert "is_laundering" not in lakehouse.account_history("3_B")["transfers"][0]


def test_two_hops_reach_the_next_account(history):
    one, two = (lakehouse.neighbourhood("20_A", hops=n) for n in (1, 2))
    assert one["accounts"] == 2 and two["accounts"] == 3
    assert (one["fan_out"], one["fan_in"]) == (2, 2)


def test_a_missing_store_says_so(monkeypatch):
    monkeypatch.setattr(lakehouse, "SOURCE", "parquet")
    monkeypatch.setattr(lakehouse, "TRANSFERS_PATH", "/nowhere/transfers.parquet")
    with pytest.raises(lakehouse.Unavailable, match="make transfers"):
        lakehouse.account_history("1_A")
