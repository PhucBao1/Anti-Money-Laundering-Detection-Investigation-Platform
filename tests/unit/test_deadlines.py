"""Working days and the 24-hour clock. Dates below were checked against a 2026-2027 calendar."""
from datetime import datetime

import pytest

from case_manager import deadlines
from case_manager.deadlines import VIETNAM


def vn(text):
    return datetime.fromisoformat(text).replace(tzinfo=VIETNAM)


@pytest.mark.parametrize("start,days,expected", [
    ("2026-12-21T10:00", 3, "2026-12-24"),      # Monday to Thursday
    ("2026-12-24T10:00", 3, "2026-12-29"),      # over a weekend
    ("2026-12-31T10:00", 1, "2027-01-04"),      # New Year's Day is a Friday
    ("2027-02-03T10:00", 1, "2027-02-11"),      # the whole Tet break
    ("2026-11-23T10:00", 1, "2026-11-25"),      # Culture Day, new in 2026
    ("2026-08-21T10:00", 1, "2026-08-22"),      # a Saturday worked in exchange
    ("2026-12-26T10:00", 1, "2026-12-28"),      # starting on a Saturday
])
def test_working_days(start, days, expected):
    due = deadlines.after_working_days(vn(start), days)
    assert due == vn(f"{expected}T17:00")


def test_the_day_is_the_vietnamese_one():
    # 18:00 UTC on Monday is already Tuesday in Vietnam.
    due = deadlines.after_working_days(datetime.fromisoformat("2026-12-21T18:00:00+00:00"), 1)
    assert due == vn("2026-12-23T17:00")


def test_a_year_without_a_calendar_is_never_later_than_with_one(caplog):
    deadlines._warn_unknown_year.cache_clear()
    due = deadlines.after_working_days(vn("2031-01-21T10:00"), 3)
    assert due == vn("2031-01-24T17:00") and "no holiday calendar for 2031" in caplog.text


def test_a_transfer_flagged_late_still_gets_a_deadline_ahead():
    due, reason = deadlines.from_evidence(vn("2022-09-01T00:17"), vn("2026-12-21T10:00"))
    assert (due, reason) == (vn("2026-12-22T17:00"), "detection")


def test_the_earliest_clock_wins():
    evidence = vn("2026-12-24T17:00")
    suspicion = vn("2026-12-22T09:00")
    assert deadlines.of_case(evidence, "transfer", None, None) == (evidence, "transfer")
    assert deadlines.of_case(evidence, "transfer", suspicion, None) == (
        vn("2026-12-23T17:00"), "suspicion")
    assert deadlines.of_case(evidence, "transfer", suspicion, suspicion) == (
        vn("2026-12-23T09:00"), "crime_signs")


def test_holidays_do_not_stop_the_24_hour_clock():
    found = vn("2027-02-05T09:00")
    due, reason = deadlines.of_case(vn("2027-02-11T17:00"), "transfer", found, found)
    assert (due, reason) == (vn("2027-02-06T09:00"), "crime_signs")
