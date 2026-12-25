"""Grade the assistant on the 80 cases, and stop a change that makes it worse.

    python -m case_manager.eval.run                 # the 56 open cases
    python -m case_manager.eval.run --held-out      # the 24 kept for reporting

Costs money: about 0.1 USD for all 80 cases, three times each. Needs LLM_API_KEY.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

from case_manager import llm
from case_manager.assistant import evidence, flow, tasks
from case_manager.assistant.masking import Masker
from case_manager.eval import cases

# What a run must reach. A miss is a laundering case waved through; that is the worse mistake.
MAX_MISSED = 0.05
MIN_ANSWERED = 0.95
MIN_STEADY = 0.70


def run_one(case: cases.Graded, ledger: llm.Ledger) -> dict:
    masker = Masker()
    facts = evidence.facts(case.file, masker)
    started = time.monotonic()
    try:
        draft = flow.run(tasks.brief(facts), facts, masker, ledger)
    except llm.OverBudget:
        raise
    except llm.Unavailable as exc:
        return {"case": case.id, "truth": case.truth, "kind": case.kind, "suggestion": None,
                "attempts": 0, "rejections": [f"unavailable: {exc}"], "seconds": 0.0}
    return {"case": case.id, "truth": case.truth, "kind": case.kind,
            "suggestion": draft.answer["suggestion"] if draft.answer else None,
            "against": len(draft.answer["against"]) if draft.answer else 0,
            "attempts": draft.attempts, "rejections": draft.rejections,
            "seconds": time.monotonic() - started, "answer": draft.answer}


def summary(rows: list[dict]) -> dict:
    """Shares over runs, except `steady`, which is over cases."""
    def share(group: list[dict], match) -> float:
        return round(sum(map(match, group)) / len(group), 3) if group else 0.0

    laundering = [row for row in rows if row["truth"] == "laundering"]
    normal = [row for row in rows if row["truth"] == "normal"]
    by_case = defaultdict(set)
    for row in rows:
        by_case[row["case"]].add(row["suggestion"])
    return {
        "runs": len(rows), "cases": len(by_case),
        "answered": share(rows, lambda r: r["suggestion"] is not None),
        "first_try": share(rows, lambda r: r["attempts"] == 1),
        "missed": share(laundering, lambda r: r["suggestion"] == "close"),
        "laundering_reported": share(laundering, lambda r: r["suggestion"] == "report"),
        "normal_reported": share(normal, lambda r: r["suggestion"] == "report"),
        "normal_closed": share(normal, lambda r: r["suggestion"] == "close"),
        "steady": round(sum(len(s) == 1 for s in by_case.values()) / len(by_case), 3),
        "seconds": round(statistics.median(row["seconds"] for row in rows), 1),
    }


def verdict(result: dict) -> list[str]:
    """Return what falls short, empty when the run is good enough."""
    short = []
    if result["missed"] > MAX_MISSED:
        short.append(f"waved through {result['missed']:.0%} of laundering, limit {MAX_MISSED:.0%}")
    if result["answered"] < MIN_ANSWERED:
        short.append(f"answered {result['answered']:.0%}, needs {MIN_ANSWERED:.0%}")
    if result["steady"] < MIN_STEADY:
        short.append(f"same suggestion every time in {result['steady']:.0%} of cases, "
                     f"needs {MIN_STEADY:.0%}")
    if result["normal_reported"] >= result["laundering_reported"]:
        short.append("suggests a report no more often for laundering than for normal cases")
    return short


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--held-out", action="store_true")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--budget", type=float, default=0.5, help="USD for the whole run")
    parser.add_argument("--limit", type=int, help="only the first cases of each truth")
    parser.add_argument("--out", help="write every answer to this JSON file")
    args = parser.parse_args()

    chosen = [case for case in cases.load() if case.held_out == args.held_out]
    if args.limit:
        chosen = [case for truth in ("laundering", "normal")
                  for case in [c for c in chosen if c.truth == truth][:args.limit]]
    ledger = llm.MemoryLedger(args.budget)
    with ThreadPoolExecutor(8) as pool:
        rows = list(pool.map(lambda case: run_one(case, ledger), chosen * args.repeats))
    result = {**summary(rows), "usd": round(sum(ledger.calls), 4), "model": llm.MODEL,
              "prompt": tasks.PROMPT_VERSION}
    print(json.dumps(result, indent=2))
    if args.out:
        with open(args.out, "w") as fh:
            json.dump({"summary": result, "rows": rows}, fh, ensure_ascii=False, indent=1)
    short = verdict(result)
    print("\n".join(f"FAIL: {line}" for line in short) or "PASS")
    sys.exit(bool(short))


if __name__ == "__main__":
    main()
