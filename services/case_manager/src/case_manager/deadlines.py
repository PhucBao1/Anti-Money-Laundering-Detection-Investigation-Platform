"""Legal deadlines of a case. Sources: docs/product/BUSINESS_WORKFLOWS.md, section 7.

- Report within 3 working days of the transfer, or 1 working day of finding it suspicious.
- With signs of a crime, tell the authorities within 24 hours. Holidays do not stop that clock.

Working-day deadlines end at the close of business in Vietnam, so a report can still be filed.
"""
from __future__ import annotations

import json
import logging
from datetime import date, datetime, time, timedelta
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)

VIETNAM = ZoneInfo("Asia/Ho_Chi_Minh")
CLOSE_OF_BUSINESS = time(17, 0)

DAYS_FROM_TRANSFER = 3
DAYS_FROM_SUSPICION = 1
HOURS_FROM_CRIME_SIGNS = 24


@lru_cache(maxsize=1)
def _calendar() -> tuple[frozenset[date], frozenset[date], frozenset[int]]:
    raw = json.loads((Path(__file__).parent / "data" / "working_days_vn.json").read_text())
    return (frozenset(map(date.fromisoformat, raw["holidays"])),
            frozenset(map(date.fromisoformat, raw["working_weekends"])),
            frozenset(raw["years"]))


@lru_cache(maxsize=None)
def _warn_unknown_year(year: int) -> None:
    logger.warning("no holiday calendar for %d: its deadlines may fall on a holiday", year)


def is_working_day(day: date) -> bool:
    """A year without a calendar counts weekends only, which can only make a deadline earlier."""
    holidays, working_weekends, years = _calendar()
    if day.year not in years:
        _warn_unknown_year(day.year)
    return day in working_weekends or (day.weekday() < 5 and day not in holidays)


def after_working_days(moment: datetime, days: int) -> datetime:
    """Close of business `days` working days after the Vietnamese date of `moment`."""
    day = moment.astimezone(VIETNAM).date()
    while days > 0:
        day += timedelta(days=1)
        days -= is_working_day(day)
    return datetime.combine(day, CLOSE_OF_BUSINESS, VIETNAM)


def from_evidence(event_time: datetime, detected_at: datetime) -> tuple[datetime, str]:
    """The deadline an alert sets, before anyone has judged it.

    A transfer flagged after its own deadline leaves one working day from the alert.
    """
    from_transfer = after_working_days(event_time, DAYS_FROM_TRANSFER)
    if from_transfer > detected_at:
        return from_transfer, "transfer"
    return after_working_days(detected_at, DAYS_FROM_SUSPICION), "detection"


def of_case(evidence_due: datetime, evidence_reason: str, suspected_at: datetime | None,
            crime_signs_at: datetime | None) -> tuple[datetime, str]:
    """The earliest of the clocks running on a case, and which one it is."""
    clocks = [(evidence_due, evidence_reason)]
    if suspected_at:
        clocks.append((after_working_days(suspected_at, DAYS_FROM_SUSPICION), "suspicion"))
    if crime_signs_at:
        clocks.append((crime_signs_at + timedelta(hours=HOURS_FROM_CRIME_SIGNS), "crime_signs"))
    return min(clocks, key=lambda clock: clock[0])
