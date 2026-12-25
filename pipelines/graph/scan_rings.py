"""Find money that returns to where it started, across every transfer of the bank.

    python -m pipelines.graph.scan_rings --transfers data/gold_parquet --out data/rings.jsonl

Follows each transfer forward in time, hop by hop, while the value stays about the same. Every
quantity used, for the search and for the ranking, was known when the ring closed.
See docs/engineering/DESIGN_NOTES.md#ring-scan.
"""
from __future__ import annotations

import argparse
import json
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numba as nb
import numpy as np

logger = logging.getLogger(__name__)

MINUTES_PER_DAY = 1440
REFERENCE_CURRENCY = "US Dollar"


@dataclass(frozen=True)
class Settings:
    max_hops: int = 13
    window_days: int = 7
    # Largest change in value from one hop to the next, as a log ratio: fees, rounding, rates.
    tolerance: float = 0.25
    # Accounts that sent more than this in the past week are plumbing, not ring members.
    hub_transfers: int = 150
    # Below this, in the reference currency, money coming back is ordinary.
    min_value: float = 500.0
    rings_per_start: int = 8
    # Search steps per starting transfer, so one busy neighbourhood cannot stall the scan.
    max_steps: int = 200_000


@dataclass
class Transfers:
    """Transfers sorted by (sender, time), as arrays. Accounts and currencies are codes."""

    sender: np.ndarray
    receiver: np.ndarray
    minute: np.ndarray                  # since `epoch`
    value: np.ndarray                   # log of the amount in the reference currency
    amount: np.ndarray                  # log1p of the amount in its own currency
    currency: np.ndarray
    transfer_id: np.ndarray
    first: np.ndarray                   # first[a]:first[a + 1] are the transfers sent by `a`
    accounts: list[str]
    currencies: list[str]
    epoch: datetime


def load(path: str) -> Transfers:
    """Read the gold transfers. `is_laundering` is never read."""
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.dataset as ds

    accounts: dict[str, int] = {}
    currencies: dict[str, int] = {}

    def codes(column, known, dtype):
        if not pa.types.is_dictionary(column.type):
            column = column.dictionary_encode()
        values = column.dictionary.to_pylist()
        lookup = np.fromiter((known.setdefault(v, len(known)) for v in values), dtype, len(values))
        return lookup[column.indices.to_numpy()]

    parts: dict[str, list] = {name: [] for name in (
        "sender", "receiver", "minute", "paid", "received", "currency", "to_currency", "id")}
    columns = ["row_id", "timestamp", "src_node", "dst_node", "pay_currency", "recv_currency",
               "log_paid", "log_recv"]
    for batch in ds.dataset(path, format="parquet").to_batches(columns=columns):
        if batch.num_rows == 0:
            continue
        parts["sender"].append(codes(batch["src_node"], accounts, np.int32))
        parts["receiver"].append(codes(batch["dst_node"], accounts, np.int32))
        parts["currency"].append(codes(pc.cast(batch["pay_currency"], pa.string()),
                                       currencies, np.int16))
        parts["to_currency"].append(codes(pc.cast(batch["recv_currency"], pa.string()),
                                          currencies, np.int16))
        seconds = pc.cast(batch["timestamp"], pa.timestamp("s"), safe=False)
        parts["minute"].append(pc.cast(seconds, pa.int64()).to_numpy() // 60)
        parts["paid"].append(batch["log_paid"].to_numpy().astype(np.float32))
        parts["received"].append(batch["log_recv"].to_numpy().astype(np.float32))
        parts["id"].append(batch["row_id"].to_numpy())
    column = {name: np.concatenate(arrays) for name, arrays in parts.items()}
    parts.clear()

    names = list(currencies)
    rates = reference_rates(column["paid"], column["received"], column["currency"],
                            column["to_currency"], names)
    start = int(column["minute"].min())
    return build(column["sender"], column["receiver"], (column["minute"] - start).astype(np.int32),
                 column["paid"], column["currency"], column["id"], rates, list(accounts), names,
                 datetime.fromtimestamp(start * 60, timezone.utc))


def reference_rates(paid, received, currency, to_currency, names: list[str]) -> np.ndarray:
    """Return each currency's log rate to the reference, from the conversions in the data.

    A currency never converted keeps NaN, and its transfers take no part in the search.
    """
    rates = np.full(len(names), np.nan, np.float32)
    if REFERENCE_CURRENCY not in names:
        return rates
    reference = names.index(REFERENCE_CURRENCY)
    rates[reference] = 0.0
    for code in range(len(names)):
        if code == reference:
            continue
        into = (currency == code) & (to_currency == reference)
        out_of = (currency == reference) & (to_currency == code)
        if into.any():
            rates[code] = np.median(received[into] - paid[into])
        elif out_of.any():
            rates[code] = np.median(paid[out_of] - received[out_of])
    return rates


def build(sender, receiver, minute, amount, currency, transfer_id, rates, accounts, currencies,
          epoch) -> Transfers:
    # A transfer to oneself is not a hop, and `amount` is log1p, close enough to log above $1.
    value = amount + rates[currency]
    keep = (sender != receiver) & np.isfinite(value)
    order = np.flatnonzero(keep)
    order = order[np.lexsort((minute[order], sender[order]))]
    sender = sender[order]
    counts = np.bincount(sender, minlength=len(accounts))
    return Transfers(sender, receiver[order], minute[order], value[order].astype(np.float32),
                     amount[order], currency[order], transfer_id[order],
                     np.concatenate(([0], np.cumsum(counts))), accounts, currencies, epoch)


@nb.njit(cache=False)
def _walk(start, sender, receiver, minute, value, first, max_hops, window, tolerance, hub,
          max_steps, found, limit):
    """Depth-first search from one transfer. Write rings to `found`; return (rings, gave_up)."""
    origin = sender[start]
    deadline = minute[start] + window
    hops = np.empty(max_hops, np.int64)
    cursor = np.empty(max_hops, np.int64)
    visited = np.empty(max_hops + 1, np.int32)
    hops[0] = start
    visited[0] = origin
    depth, rings, steps, entering = 0, 0, 0, True

    while depth >= 0:
        arrived = hops[depth]
        account = receiver[arrived]
        begin, end = first[account], first[account + 1]
        if entering:
            visited[depth + 1] = account
            sent = minute[begin:end]
            # Strictly later: money cannot leave before it arrives.
            cursor[depth] = begin + np.searchsorted(sent, minute[arrived], side="right")
            recent = np.searchsorted(sent, minute[arrived] - window, side="left")
            if cursor[depth] - begin - recent > hub:
                depth -= 1
                entering = False
                continue
        advanced = False
        k = cursor[depth]
        while k < end and minute[k] <= deadline:
            steps += 1
            if steps > max_steps:
                return rings, True
            if abs(value[k] - value[arrived]) <= tolerance:
                target = receiver[k]
                if target == origin:
                    if rings < limit:
                        for i in range(depth + 1):
                            found[rings, i] = hops[i]
                        found[rings, depth + 1] = k
                        rings += 1
                    if rings == limit:
                        return rings, False
                elif depth + 2 < max_hops:
                    seen = False
                    for i in range(1, depth + 2):
                        if visited[i] == target:
                            seen = True
                            break
                    if not seen:
                        cursor[depth] = k + 1
                        depth += 1
                        hops[depth] = k
                        advanced = entering = True
                        break
            k += 1
        if not advanced:
            depth -= 1
            entering = False
    return rings, False


@nb.njit(parallel=True, cache=False)
def _count(sender, receiver, minute, value, first, max_hops, window, tolerance, hub, max_steps,
           min_value):
    """Mark the transfers that start a ring, without storing any path."""
    total = len(sender)
    starts = np.zeros(total, np.bool_)
    gave_up = np.zeros(total, np.bool_)
    for i in nb.prange(total):
        if value[i] >= min_value:
            scratch = np.empty((1, max_hops), np.int64)
            rings, stopped = _walk(i, sender, receiver, minute, value, first, max_hops, window,
                                   tolerance, hub, max_steps, scratch, 1)
            starts[i] = rings > 0
            gave_up[i] = stopped
    return starts, gave_up


def scan(t: Transfers, settings: Settings = Settings()) -> list[dict]:
    """Return every ring found, unranked. See `rank`."""
    window = settings.window_days * MINUTES_PER_DAY
    starts, gave_up = _count(t.sender, t.receiver, t.minute, t.value, t.first, settings.max_hops,
                             window, settings.tolerance, settings.hub_transfers,
                             settings.max_steps, np.log(settings.min_value))
    if gave_up.any():
        logger.warning("gave up on %d of %d starting transfers: their neighbourhood is too busy",
                       gave_up.sum(), len(starts))
    rings = []
    for start in np.flatnonzero(starts):
        found = np.full((settings.rings_per_start, settings.max_hops), -1, np.int64)
        count, _ = _walk(start, t.sender, t.receiver, t.minute, t.value, t.first,
                         settings.max_hops, window, settings.tolerance, settings.hub_transfers,
                         settings.max_steps, found, settings.rings_per_start)
        rings.extend(_describe(t, hops[hops >= 0]) for hops in found[:count])
    return rings


def _describe(t: Transfers, hops: np.ndarray) -> dict:
    accounts = [t.accounts[t.sender[h]] for h in hops] + [t.accounts[t.sender[hops[0]]]]
    minutes = t.minute[hops]
    return {
        "accounts": accounts,
        "transfers": [str(t.transfer_id[h]) for h in hops],
        "times": [(t.epoch + timedelta(minutes=int(m))).isoformat() for m in minutes],
        "amounts": [round(float(np.expm1(np.float64(t.amount[h]))), 2) for h in hops],
        "currencies": [t.currencies[t.currency[h]] for h in hops],
        "hops": len(hops),
        "value": round(float(np.exp(t.value[hops[0]])), 2),
        "returned": round(float(np.exp(t.value[hops[-1]] - t.value[hops[0]])), 4),
        "hours": round(float(minutes[-1] - minutes[0]) / 60, 1),
        "banks": len({a.split("_", 1)[0] for a in accounts}),
        # Earlier transfers between the same pairs. Zero means these accounts never dealt before.
        "earlier_dealings": int(sum(_earlier(t, h) for h in hops)),
        "closed_on": (t.epoch + timedelta(minutes=int(minutes[-1]))).date().isoformat(),
    }


def _earlier(t: Transfers, hop: int) -> int:
    begin = t.first[t.sender[hop]]
    return int(np.count_nonzero(t.receiver[begin:hop] == t.receiver[hop]))


def score(ring: dict) -> float:
    """Return how unusual a ring is, 0 to 1. Judgement, not a fitted model or a probability.

    Two companies paying each other close a two-hop ring every week, so length counts most, then
    accounts that never dealt with each other before, then how little of the money was lost.
    """
    length = 1 - 1 / (ring["hops"] - 1) if ring["hops"] > 2 else 0.0
    strangers = 1 / (1 + ring["earlier_dealings"] / ring["hops"])
    kept = min(ring["returned"], 1 / ring["returned"])
    spread = (ring["banks"] - 1) / ring["hops"]
    return round(0.5 * length + 0.25 * strangers + 0.15 * kept + 0.10 * spread, 6)


def rank(rings: list[dict], per_day: int | None = None) -> list[dict]:
    """Keep the best rings of each day, one per closing transfer and one per account loop.

    Days are taken in order, so history gives the same alerts as a run every night would.
    """
    ordered = sorted(({**ring, "score": score(ring)} for ring in rings),
                     key=lambda r: (r["closed_on"], -r["score"], -r["value"], r["transfers"]))
    closing, loops, taken, kept = set(), set(), {}, []
    for ring in ordered:
        loop = tuple(ring["accounts"])
        if ring["transfers"][-1] in closing or loop in loops:
            continue
        day = ring["closed_on"]
        if per_day is None or taken.get(day, 0) < per_day:
            closing.add(ring["transfers"][-1])
            loops.add(loop)
            taken[day] = taken.get(day, 0) + 1
            kept.append(ring)
    return kept


def main() -> None:
    parser = argparse.ArgumentParser(description="Find rings across every transfer")
    parser.add_argument("--transfers", default="data/gold_parquet")
    parser.add_argument("--out", default="data/rings.jsonl")
    parser.add_argument("--per-day", type=int, default=20, help="alerts a day the team can take")
    parser.add_argument("--day", help="keep only rings closed on this date, as a nightly run would")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")

    transfers = load(args.transfers)
    logger.info("%d transfers between %d accounts", len(transfers.sender), len(transfers.accounts))
    rings = rank(scan(transfers), args.per_day)
    if args.day:
        rings = [ring for ring in rings if ring["closed_on"] == args.day]
    with Path(args.out).open("w") as fh:
        fh.writelines(json.dumps(ring) + "\n" for ring in rings)
    logger.info("%d rings -> %s", len(rings), args.out)


if __name__ == "__main__":
    main()
