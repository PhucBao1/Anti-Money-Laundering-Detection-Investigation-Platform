"""Compare the ring scan with the rings IBM planted. The answers are read here and nowhere else.

    python -m pipelines.graph.evaluate_rings
"""
from __future__ import annotations

import argparse
from collections import Counter

from pipelines.graph import scan_rings

BUDGETS = (10, 20, 50, 100, None)


def planted_cycles(path: str) -> list[tuple[str, ...]]:
    """Return the account loop of each planted cycle, first account repeated at the end."""
    loops, loop = [], None
    with open(path) as fh:
        for line in fh:
            if line.startswith("BEGIN LAUNDERING ATTEMPT"):
                loop = [] if "CYCLE" in line else None
            elif line.startswith("END LAUNDERING ATTEMPT"):
                if loop:
                    loops.append(tuple(loop))
                loop = None
            elif loop is not None and line.strip():
                _, from_bank, sender, to_bank, receiver = line.split(",")[:5]
                loop = loop or [f"{from_bank}_{sender}"]
                loop.append(f"{to_bank}_{receiver}")
    return loops


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--transfers", default="data/gold_parquet")
    parser.add_argument("--patterns", default="data/HI-Medium_Patterns.txt")
    args = parser.parse_args()

    planted = planted_cycles(args.patterns)
    lengths = Counter(len(loop) - 1 for loop in planted)
    rings = scan_rings.scan(scan_rings.load(args.transfers))
    print(f"{len(planted)} planted cycles\n")
    print("| Alerts a day | Alerts | Planted found | Share of alerts planted |")
    print("|---:|---:|---:|---:|")
    for budget in BUDGETS:
        kept = {tuple(r["accounts"]) for r in scan_rings.rank(rings, budget)}
        found = [loop for loop in planted if loop in kept]
        print(f"| {budget or 'no limit'} | {len(kept)} | {len(found)}"
              f" ({len(found) / len(planted):.0%}) | {len(set(found)) / len(kept):.1%} |")
        by_length = Counter(len(loop) - 1 for loop in found)
        table = "  ".join(f"{n}:{by_length[n]}/{lengths[n]}" for n in sorted(lengths))
        print(f"<!-- hops found/planted  {table} -->")


if __name__ == "__main__":
    main()
