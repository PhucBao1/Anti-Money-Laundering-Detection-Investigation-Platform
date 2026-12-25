"""The ring scan on small graphs whose answer is known."""
from datetime import datetime, timezone

import numpy as np
import pytest

pytest.importorskip("numba")

from pipelines.graph import scan_rings
from pipelines.graph.evaluate_rings import planted_cycles

DAY = 1440


def transfers(*rows, currencies=("US Dollar",), rates=(0.0,)):
    """rows: (sender, receiver, minute, amount[, currency code])"""
    names = sorted({name for row in rows for name in row[:2]})
    code = {name: i for i, name in enumerate(names)}
    return scan_rings.build(
        np.array([code[r[0]] for r in rows], np.int32), np.array([code[r[1]] for r in rows], np.int32),
        np.array([r[2] for r in rows], np.int32),
        np.log1p(np.array([r[3] for r in rows], np.float32)),
        np.array([r[4] if len(r) > 4 else 0 for r in rows], np.int16),
        np.arange(len(rows)), np.array(rates, np.float32), names, list(currencies),
        datetime(2022, 9, 1, tzinfo=timezone.utc))


def loops(*rows, settings=scan_rings.Settings(), **kwargs):
    return [ring["accounts"] for ring in scan_rings.scan(transfers(*rows, **kwargs), settings)]


def test_a_ring_is_found_with_its_transfers_in_order():
    [ring] = scan_rings.scan(transfers(
        ("1_A", "2_B", 0, 10_000), ("2_B", "3_C", 60, 9_800), ("3_C", "1_A", 180, 9_700)))
    assert ring["accounts"] == ["1_A", "2_B", "3_C", "1_A"]
    assert ring["transfers"] == ["0", "1", "2"]
    assert (ring["hops"], ring["banks"], ring["hours"]) == (3, 3, 3.0)
    assert ring["returned"] == pytest.approx(0.97, abs=0.001)
    assert ring["closed_on"] == "2022-09-01"


def test_money_cannot_leave_before_it_arrives():
    assert loops(("1_A", "2_B", 60, 10_000), ("2_B", "3_C", 0, 10_000),
                 ("3_C", "1_A", 120, 10_000)) == []
    assert loops(("1_A", "2_B", 60, 10_000), ("2_B", "1_A", 60, 10_000)) == []


def test_a_ring_slower_than_the_window_is_ignored():
    assert loops(("1_A", "2_B", 0, 10_000), ("2_B", "1_A", 8 * DAY, 10_000)) == []


def test_unrelated_amounts_are_not_the_same_money():
    assert loops(("1_A", "2_B", 0, 10_000), ("2_B", "1_A", 60, 500)) == []


def test_amounts_are_compared_across_currencies():
    # 100 units of the second currency are worth one dollar.
    ring = (("1_A", "2_B", 0, 10_000, 0), ("2_B", "1_A", 60, 990_000, 1))
    assert loops(*ring, currencies=("US Dollar", "Yen"), rates=(0.0, -np.log(100))) == [
        ["1_A", "2_B", "1_A"]]
    assert loops(*ring, currencies=("US Dollar", "Yen"), rates=(0.0, np.nan)) == [], (
        "a currency with no known rate cannot be compared")


def test_a_ring_as_long_as_the_limit_is_found_and_one_longer_is_not():
    def chain(n):
        return [(f"1_{i:02}", f"1_{(i + 1) % n:02}", i * 60, 10_000) for i in range(n)]
    assert [len(loop) - 1 for loop in loops(*chain(13))] == [13]
    assert loops(*chain(14)) == []


def test_a_busy_account_is_not_followed():
    noise = [("9_HUB", f"5_{i:03}", 30, 10_000) for i in range(200)]
    ring = [("1_A", "9_HUB", 40, 10_000), ("9_HUB", "1_A", 50, 10_000)]
    assert loops(*ring, *noise) == []
    assert loops(*ring) == [["1_A", "9_HUB", "1_A"]]


def test_the_ranking_puts_long_rings_between_strangers_first():
    history = [("1_A", "2_B", i, 50) for i in range(20)]
    rings = scan_rings.scan(transfers(
        *history, ("1_A", "2_B", 100, 10_000), ("2_B", "1_A", 200, 10_000),
        ("3_C", "4_D", 100, 10_000), ("4_D", "5_E", 200, 10_000), ("5_E", "3_C", 300, 10_000)))
    ranked = scan_rings.rank(rings)
    assert [r["hops"] for r in ranked] == [3, 2]
    assert ranked[1]["earlier_dealings"] == 20
    assert all(0 <= r["score"] <= 1 for r in ranked)
    assert len(scan_rings.rank(rings, per_day=1)) == 1


def test_an_earlier_day_is_not_changed_by_what_comes_later():
    first = [("1_A", "2_B", 0, 10_000), ("2_B", "1_A", 60, 9_000)]
    # The same loop three days on, a better match.
    later = [("1_A", "2_B", 3 * DAY, 10_000), ("2_B", "1_A", 3 * DAY + 60, 10_000)]
    alone = scan_rings.rank(scan_rings.scan(transfers(*first)))
    both = scan_rings.rank(scan_rings.scan(transfers(*first, *later)))
    assert [r["transfers"] for r in both if r["closed_on"] == "2022-09-01"] == [["0", "1"]]
    assert [r["transfers"] for r in alone] == [["0", "1"]]


def test_the_scan_never_reads_the_answer():
    source = open(scan_rings.__file__).read()
    assert source.count("is_laundering") == 1, "only the docstring that says it is not read"


def test_planted_cycles_are_read_as_account_loops(tmp_path):
    path = tmp_path / "patterns.txt"
    path.write_text(
        "BEGIN LAUNDERING ATTEMPT - CYCLE:  Max 2 hops\n"
        "2022/09/01 00:01,01,A,02,B,1.0,US Dollar,1.0,US Dollar,ACH,1\n"
        "2022/09/01 00:02,02,B,01,A,1.0,US Dollar,1.0,US Dollar,ACH,1\n"
        "END LAUNDERING ATTEMPT - CYCLE\n\n"
        "BEGIN LAUNDERING ATTEMPT - STACK\n"
        "2022/09/01 00:01,01,A,02,B,1.0,US Dollar,1.0,US Dollar,ACH,1\n"
        "END LAUNDERING ATTEMPT - STACK\n")
    assert planted_cycles(str(path)) == [("01_A", "02_B", "01_A")]
