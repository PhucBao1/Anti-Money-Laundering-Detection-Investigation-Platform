"""Build the cases the assistant is graded on, from the dataset's transfers.

    python -m pipelines.jobs.build_assistant_cases

Half are accounts from planted laundering schemes, five of each kind. The other half never
laundered anything but would still be flagged: money came back to them, a rule fired, or only the
model was suspicious. Every case stops at the moment of its last alert, as it would in the queue.
"""
from __future__ import annotations

import argparse
import gzip
import json
import random
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import duckdb

from fincrime_core.contracts.alert import Alert, RuleHitRecord, make_alert_id
from fincrime_core.rules import BUILT_IN, FIELDS
from pipelines.jobs.build_rule_history import planted_chains

OUT = Path("services/case_manager/src/case_manager/eval/cases.jsonl.gz")
PER_TYPOLOGY = 5
RINGS = 16
RULE_HITS = 15
MODEL_ONLY = 9
# Given to every alert from the scorer. Real scores would need the model, and leaving them out of
# half the cases would give the answer away.
MODEL_RISK = 0.995
HELD_OUT = 24
ALERTS = 5
HISTORY = 300


def key(node: str) -> str:
    return node.lstrip("0") if not node.startswith("0_") else node


def canonical_sql(column: str) -> str:
    return f"regexp_replace({column}, '^0+(?=\\d)', '')"


class Source:
    """The gold transfers, looked up by account."""

    def __init__(self, gold: str, transfers: str):
        self.con = duckdb.connect()
        self.con.execute("SET memory_limit = '4GB'")
        self.con.execute(f"CREATE VIEW gold AS SELECT * FROM read_parquet('{gold}/*.parquet')")
        self.con.execute(f"CREATE VIEW transfers AS SELECT * FROM read_parquet('{transfers}')")

    def rows(self, sql: str, *parameters) -> list[dict]:
        cursor = self.con.execute(sql, list(parameters))
        names = [column[0] for column in cursor.description]
        return [dict(zip(names, row)) for row in cursor.fetchall()]

    def gold(self, ids: list[str]) -> list[dict]:
        # Numeric fields arrive as float32; the JSON needs plain floats.
        fields = ", ".join(f"CAST({name} AS DOUBLE) AS {name}" for name in FIELDS
                           if name != "amount_paid")
        return self.rows(
            f"SELECT CAST(row_id AS VARCHAR) AS id, timestamp AS at, src_node, dst_node,"
            f" exp(CAST(log_paid AS DOUBLE)) - 1 AS amount_paid, pay_currency, payment_format,"
            f" is_laundering, {fields} FROM gold WHERE CAST(row_id AS VARCHAR) IN"
            " (SELECT unnest(?)) ORDER BY timestamp", ids)

    def history(self, account: str, until) -> dict:
        rows = self.rows(
            "SELECT DISTINCT transaction_id, event_time, src_node, dst_node, payment_format,"
            " pay_currency, round(exp(CAST(log_paid AS DOUBLE)) - 1, 2) AS amount FROM transfers"
            " WHERE account_key = ? AND event_time <= ? ORDER BY event_time DESC LIMIT ?",
            key(account), until, HISTORY)
        return {"transfers": rows}


def alert(row: dict) -> Alert:
    _, hits = BUILT_IN.evaluate(SimpleNamespace(amount_paid=row["amount_paid"]), row, row)
    return Alert(
        alert_id=make_alert_id(row["id"]), transaction_id=row["id"], sender_node=row["src_node"],
        receiver_node=row["dst_node"], decision="REVIEW",
        risk_score=MODEL_RISK, model_risk=MODEL_RISK,
        event_time=f"{row['at'].isoformat()}+00:00", decided_at=f"{row['at'].isoformat()}+00:00",
        amount_paid=round(row["amount_paid"], 2), pay_currency=row["pay_currency"],
        payment_format=row["payment_format"],
        rule_hits=[RuleHitRecord(**hit.__dict__) for hit in hits])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--gold", default="data/gold_parquet")
    parser.add_argument("--transfers", default="data/transfers/transfers.parquet")
    parser.add_argument("--patterns", default="data/HI-Medium_Patterns.txt")
    parser.add_argument("--rings", default="data/rings.jsonl")
    parser.add_argument("--accounts", default="data/HI-Medium_accounts.csv")
    args = parser.parse_args()
    pick = random.Random(20261225)
    source = Source(args.gold, args.transfers)

    chains: dict[int, list] = {}
    for chain, typology, at, src, dst, _ in planted_chains(args.patterns):
        chains.setdefault(chain, []).append((typology, at, src, dst))
    dirty = {key(row["node"]) for row in source.rows(
        "SELECT DISTINCT unnest([src_node, dst_node]) AS node FROM gold WHERE is_laundering")}
    rings = [json.loads(line) for line in open(args.rings)]
    cases = []

    def add(truth: str, kind: str, account: str, alerts: list[Alert]) -> None:
        last = max(a.event_time for a in alerts)
        cases.append({"truth": truth, "kind": kind, "account": account, "last": last,
                      "alerts": alerts})

    planted_rings = {tuple(key(row[2]) for row in rows) for rows in chains.values()
                     if rows[0][0] == "CYCLE"}
    used_rings = [r for r in rings if tuple(key(a) for a in r["accounts"][:-1]) in planted_rings]
    for ring in pick.sample(used_rings, PER_TYPOLOGY):
        found = Alert.from_ring(ring, _utc(ring["times"][-1]))
        add("laundering", "CYCLE", ring["accounts"][0], [found])

    for typology in sorted({rows[0][0] for rows in chains.values()} - {"CYCLE"}):
        candidates = sorted(c for c, rows in chains.items()
                            if rows[0][0] == typology and len(rows) >= 4)
        pick.shuffle(candidates)
        taken = 0
        for chain in candidates:
            rows = chains[chain]
            account = Counter(n for _, _, s, d in rows for n in {s, d}).most_common(1)[0][0]
            ids = [r["id"] for r in source.rows(
                "SELECT CAST(row_id AS VARCHAR) AS id FROM gold WHERE is_laundering AND"
                " (src_node = ? OR dst_node = ?)", account, account)]
            found = source.gold(ids)[-ALERTS:]
            if not found:
                continue
            add("laundering", typology, account, [alert(row) for row in found])
            taken += 1
            if taken == PER_TYPOLOGY:
                break

    clean_rings = [r for r in rings if not dirty & {key(a) for a in r["accounts"]}]
    for ring in pick.sample(clean_rings, min(RINGS, len(clean_rings))):
        add("normal", "ring", ring["accounts"][0], [Alert.from_ring(ring, _utc(ring["times"][-1]))])

    # Rules fire mostly on a few huge accounts, so take the same number from every size.
    flagged = source.rows(
        """
        WITH hits AS (
            SELECT src_node, CAST(row_id AS VARCHAR) AS id, timestamp AS paid_at FROM gold
             WHERE NOT is_laundering AND NOT self_loop::BOOLEAN
               AND (distinct_receivers_1h >= 5 OR distinct_senders_1h >= 10 OR tx_count_1h >= 20
                    OR (src_outdeg = 0 AND log_paid > ln(100001)))),
        sizes AS (SELECT src_node, count(DISTINCT dst_node) AS receivers FROM gold GROUP BY 1)
        SELECT src_node, receivers, list(id ORDER BY paid_at DESC)[1:5] AS ids
          FROM hits JOIN sizes USING (src_node) GROUP BY 1, 2 ORDER BY src_node
        """)
    flagged = [row for row in flagged if key(row["src_node"]) not in dirty]
    buckets = {"few": (1, 5), "some": (6, 20), "many": (21, 10**9)}
    for name, (low, high) in buckets.items():
        group = [row for row in flagged if low <= row["receivers"] <= high]
        for row in pick.sample(group, min(RULE_HITS // len(buckets), len(group))):
            add("normal", f"rules_{name}", row["src_node"],
                [alert(found) for found in source.gold(row["ids"])])

    quiet = source.rows(
        """
        SELECT src_node, list(CAST(row_id AS VARCHAR) ORDER BY timestamp DESC) AS ids FROM gold
         WHERE src_node <> dst_node AND distinct_receivers_1h < 5 AND distinct_senders_1h < 10
           AND tx_count_1h < 20 AND log_paid > ln(1000) AND src_outdeg > 0
         GROUP BY 1 HAVING count(*) BETWEEN 2 AND 60 AND hash(src_node) % 1000 = 0
         ORDER BY src_node
        """)
    quiet = [row for row in quiet if key(row["src_node"]) not in dirty]
    for row in pick.sample(quiet, MODEL_ONLY):
        ids = row["ids"][:pick.choice((1, 2, ALERTS))]
        add("normal", "model_only", row["src_node"], [alert(found) for found in source.gold(ids)])

    accounts = source.rows(
        "SELECT CAST(\"Bank ID\" AS VARCHAR) || '_' || \"Account Number\" AS account,"
        " \"Entity ID\" AS party_id, \"Entity Name\" AS name FROM read_csv(?, all_varchar=true)",
        args.accounts)
    owner = {key(row["account"]): row for row in accounts}
    owned = Counter(row["party_id"] for row in accounts)

    held_out = set(_stratified(cases, pick))
    lines = []
    for i, case in enumerate(cases):
        party = owner.get(key(case["account"]), {"party_id": case["account"], "name": None})
        lines.append({
            "id": f"{case['kind'].lower().replace('-', '_')}_{i:02d}", "truth": case["truth"],
            "kind": case["kind"], "held_out": i in held_out,
            "party": {"party_id": party["party_id"], "name": party["name"],
                      "kind": (party["name"] or "").split("#")[0].strip() or None,
                      "accounts": [key(case["account"])] * max(owned[party["party_id"]], 1)},
            "alerts": [a.model_dump(mode="json", exclude_defaults=True) for a in case["alerts"]],
            "histories": {key(case["account"]): source.history(
                case["account"], case["last"].replace(tzinfo=None))}})
    with gzip.GzipFile(OUT, "wb", mtime=0) as fh:
        fh.write("".join(json.dumps(line, ensure_ascii=False, default=str) + "\n"
                         for line in lines).encode())
    print(Counter((c["truth"], c["kind"]) for c in cases))
    print(f"{len(lines)} cases, {len(held_out)} held out, {OUT.stat().st_size / 1e3:.0f} kB")


def _utc(iso: str):
    from datetime import datetime

    return datetime.fromisoformat(iso)


def _stratified(cases: list[dict], pick: random.Random) -> list[int]:
    """The same share of each truth, spread over the kinds."""
    chosen = []
    for truth in ("laundering", "normal"):
        by_kind: dict[str, list[int]] = {}
        for i, case in enumerate(cases):
            if case["truth"] == truth:
                by_kind.setdefault(case["kind"], []).append(i)
        for group in by_kind.values():
            pick.shuffle(group)
        order = [i for turn in range(RINGS) for group in by_kind.values() for i in group[turn:turn + 1]]
        chosen += order[:HELD_OUT // 2]
    return chosen


if __name__ == "__main__":
    main()
