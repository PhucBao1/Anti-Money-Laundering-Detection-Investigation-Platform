"""A case: every open alert about one customer, and what people decided about it."""
from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel


class CaseStatus(str, Enum):
    """The life cycle in docs/ui/UI_UX.md, section 6."""

    NEW = "new"                                # nobody has taken it
    IN_REVIEW = "in_review"
    WAITING_INFO = "waiting_info"              # asked a branch, or put off to a date
    DRAFTING = "drafting"                      # suspicion recorded, report being written
    PENDING_CONTROL = "pending_control"        # waiting for the second person
    PENDING_SIGNATURE = "pending_signature"    # waiting for the legal representative
    READY_TO_FILE = "ready_to_file"
    FILED = "filed"                            # sent, confirmation code recorded
    CLOSED = "closed"                          # closed without a report


# A customer never has two cases outside these states. Mirrored by the index `cases_one_open`.
FINISHED = frozenset({CaseStatus.FILED, CaseStatus.CLOSED})


class CaseOutcome(str, Enum):
    """How the case ended.

    Only CONFIRMED and FALSE_POSITIVE are training labels. A filed report is a suspicion, not a
    confirmation, and an inconclusive case says nothing either way.
    """

    CONFIRMED = "confirmed_laundering"
    FALSE_POSITIVE = "false_positive"
    INCONCLUSIVE = "inconclusive"
    ESCALATED = "escalated"                    # a suspicious transaction report was filed


class Case(BaseModel):
    case_id: str
    party_id: str
    status: CaseStatus = CaseStatus.NEW
    # Grows with every change. A write must name the version it was based on.
    version: int = 1

    opened_at: datetime
    due_at: datetime
    # Which clock set `due_at`: transfer, detection, suspicion or crime_signs.
    due_reason: str
    suspected_at: Optional[datetime] = None
    crime_signs_at: Optional[datetime] = None
    snoozed_until: Optional[datetime] = None

    assignee_id: Optional[str] = None
    assignee: Optional[str] = None
    drafter_id: Optional[str] = None
    drafter: Optional[str] = None
    controller_id: Optional[str] = None
    controller: Optional[str] = None
    signer_id: Optional[str] = None
    signer: Optional[str] = None

    outcome: Optional[CaseOutcome] = None
    outcome_reason: Optional[str] = None
    report_summary: Optional[str] = None
    return_reason: Optional[str] = None
    confirmation_code: Optional[str] = None

    # The customer's last finished case, when new evidence came after it.
    previous_case_id: Optional[str] = None
    updated_at: datetime
    closed_at: Optional[datetime] = None

    @property
    def finished(self) -> bool:
        return self.status in FINISHED
