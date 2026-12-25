"""The 80 graded cases, built by pipelines/jobs/build_assistant_cases.py.

24 are held out: they are only run to report a result, never to improve a prompt.
"""
from __future__ import annotations

import gzip
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from fincrime_core.contracts.alert import Alert
from case_manager.assistant.evidence import CaseFile

PATH = Path(__file__).with_name("cases.jsonl.gz")


@dataclass(frozen=True)
class Graded:
    id: str
    # laundering, or normal: flagged but innocent.
    truth: str
    kind: str
    held_out: bool
    file: CaseFile


def load() -> list[Graded]:
    return [_case(json.loads(line)) for line in gzip.open(PATH, "rt", encoding="utf-8")]


def _case(row: dict) -> Graded:
    for history in row["histories"].values():
        for transfer in history["transfers"]:
            transfer["event_time"] = datetime.fromisoformat(
                transfer["event_time"]).replace(tzinfo=timezone.utc)
    file = CaseFile(alerts=[Alert(**alert) for alert in row["alerts"]], party=row["party"],
                    histories=row["histories"])
    return Graded(row["id"], row["truth"], row["kind"], row["held_out"], file)
