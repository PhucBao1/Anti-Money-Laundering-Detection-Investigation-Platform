"""Turn the rings found by pipelines/graph/scan_rings.py into alerts.

    python -m case_manager.rings data/rings.jsonl
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone

from case_manager import store
from fincrime_core.contracts.alert import Alert


def load(path: str, dsn: str = None) -> dict:
    """Add one alert per ring, worst first. Safe to run again."""
    with open(path) as fh:
        rings = [json.loads(line) for line in fh if line.strip()]
    now = datetime.now(timezone.utc)
    cases, already_there = set(), 0
    for ring in sorted(rings, key=lambda r: -r["score"]):
        case_id = store.add_alert(Alert.from_ring(ring, now), dsn=dsn)
        if case_id is None:
            already_there += 1
        else:
            cases.add(case_id)
    return {"rings": len(rings), "already_there": already_there, "cases": len(cases)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path")
    store.init_schema()
    print(load(parser.parse_args().path))


if __name__ == "__main__":
    main()
