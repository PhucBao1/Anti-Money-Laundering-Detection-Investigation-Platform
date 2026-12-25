"""What the API answers. The console's TypeScript client is generated from these."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel

from fincrime_core.contracts.alert import FeatureContribution, RuleHitRecord
from fincrime_core.contracts.case import Case, CaseOutcome, CaseStatus
from fincrime_core.rules import RuleSet

RoleName = Literal["investigator", "controller", "legal_representative", "fraud_analyst",
                   "kyc_analyst", "detection_manager", "auditor"]


class Problem(BaseModel):
    """Every refusal. `code` is stable; `detail` is for a developer."""

    detail: str
    code: str
    words: list[str] = []


class Reason(BaseModel):
    """A rule that fired, with the values that fired it. No score."""

    rule_id: str
    typology: str
    description: str
    evidence: dict[str, Any] = {}


class CaseSummary(BaseModel):
    case_id: str
    party_id: str
    party_name: Optional[str]
    status: CaseStatus
    version: int
    opened_at: datetime
    due_at: datetime
    due_reason: str
    overdue: bool
    assignee: Optional[str]
    outcome: Optional[CaseOutcome]
    previous_case_id: Optional[str]
    snoozed_until: Optional[datetime]
    alerts: int
    reasons: list[Reason]
    # Totals of the flagged transfers, by currency.
    amounts: dict[str, float]


class InformationRequest(BaseModel):
    request_id: str
    case_id: str
    recipient: str
    question: str
    due_at: datetime
    asked_by: str
    asked_at: datetime
    answer: Optional[str]
    answered_at: Optional[datetime]


class CaseDetail(CaseSummary, Case):
    information_requests: list[InformationRequest]
    scores_visible: bool
    # Whether the caller has recorded their own assessment.
    assessed: bool
    # Only for those allowed to know: `sample` means it was drawn at random.
    origin: Optional[Literal["alert", "sample"]] = None


class Section(BaseModel):
    queue: str
    count: int
    cases: list[CaseSummary]


class Workload(BaseModel):
    assignee: str
    open: int
    overdue: int


class AuditEvent(BaseModel):
    event_id: int
    at: datetime
    actor: str
    action: str
    result: Literal["done", "denied"] = "denied"
    case_id: Optional[str] = None
    detail: dict[str, Any]


class Home(BaseModel):
    user: str
    roles: list[RoleName]
    sections: list[Section]
    workload: Optional[list[Workload]] = None
    refused_actions: Optional[list[AuditEvent]] = None


class Ring(BaseModel):
    accounts: list[str]
    amounts: list[float]
    hops: int
    opened: datetime
    days: int
    closing_hop: str
    # Only a ring found by the nightly scan names its transfers.
    transfers: Optional[list[str]] = None
    times: Optional[list[datetime]] = None
    currencies: Optional[list[str]] = None


class Evidence(BaseModel):
    alert_id: str
    source: Literal["scoring", "ring_scan"]
    transaction_id: str
    sender_node: str
    receiver_node: str
    event_time: Optional[datetime]
    amount_paid: Optional[float]
    pay_currency: Optional[str]
    amount_received: Optional[float]
    recv_currency: Optional[str]
    payment_format: Optional[str]
    rule_hits: list[RuleHitRecord]
    rules_version: Optional[int]
    ring: Optional[Ring]
    feature_snapshot: dict[str, Any]
    missing_features: list[str]


class Scores(BaseModel):
    alert_id: str
    risk_score: float
    model_risk: Optional[float]
    model_score: Optional[float]
    rule_score: Optional[float]
    top_features: list[FeatureContribution]
    decision: Optional[str] = None


class TextPart(BaseModel):
    """A stretch of text. An account number is apart, so the console can keep it masked."""

    text: str
    account: Optional[str]


class AssistantFact(BaseModel):
    id: str
    kind: str
    segments: list[TextPart]
    alerts: list[str]
    transactions: list[str]
    # Typed by somebody outside the platform.
    untrusted: bool


class Point(BaseModel):
    segments: list[TextPart]
    evidence: list[str]


class Unknown(BaseModel):
    segments: list[TextPart]
    next_step: list[TextPart]


class Brief(BaseModel):
    supporting: list[Point]
    against: list[Point]
    unknown: list[Unknown]
    pattern: str
    suggestion: Literal["report", "look_further", "close"]
    reason: list[TextPart]
    facts: list[AssistantFact]


class Answer(BaseModel):
    # False when the case's evidence does not hold the answer.
    answered: bool
    sentences: list[Point]
    facts: list[AssistantFact]


class ReportDraft(BaseModel):
    description: str
    grounds: str
    crimes: list[str]
    clauses: list[str]


class AssistantRun(BaseModel):
    run_id: str
    task: Literal["brief", "question", "report"]
    status: Literal["queued", "running", "done", "failed", "stopped"]
    failure: Optional[str]
    question: Optional[str]
    asked_by: str
    created_at: datetime
    finished_at: Optional[datetime]
    # One of these when `status` is done, by task.
    brief: Optional[Brief] = None
    answer: Optional[Answer] = None
    report: Optional[ReportDraft] = None


class Assistant(BaseModel):
    enabled: bool
    # Evidence was added after the brief was written.
    out_of_date: bool
    runs: list[AssistantRun]


class ReportContent(BaseModel):
    clauses: list[str]
    description: str
    grounds: str
    crimes: list[str]
    completed: Optional[bool]


class ReportCustomer(BaseModel):
    party_id: str
    name: Optional[str]
    kind: Optional[str]
    accounts: list[str]
    # What the form asks for and the platform does not have.
    missing: list[str]


class RelatedAccount(BaseModel):
    account: str
    party_id: Optional[str]
    name: Optional[str]


class Flow(BaseModel):
    direction: Literal["in", "out", "internal", "between_others"]
    accounts: list[str]
    currency: str
    count: int
    amount: float


class FlowTotal(BaseModel):
    direction: Literal["in", "out"]
    currency: str
    amount: float


class ReportTransactions(BaseModel):
    count: int
    first: Optional[datetime]
    last: Optional[datetime]
    flows: list[Flow]
    totals: list[FlowTotal]


class ReportStep(BaseModel):
    at: datetime
    action: str
    actor: str


class Statement(BaseModel):
    first: Optional[datetime]
    last: Optional[datetime]
    covers_six_months: bool


class Attachments(BaseModel):
    statement: Statement
    has_ring: bool


class Reporter(BaseModel):
    bank: str


class Signatures(BaseModel):
    drafter: Optional[str]
    controller: Optional[str]
    signer: Optional[str]


class Report(BaseModel):
    revision: int
    content: ReportContent
    # Required parts still empty.
    missing: list[str]
    reporter: Reporter
    previous_case_id: Optional[str]
    signatures: Signatures
    customer: ReportCustomer
    related: list[RelatedAccount]
    transactions: ReportTransactions
    detected_at: datetime
    done: list[ReportStep]
    attachments: Attachments


class TimelineEntry(BaseModel):
    at: datetime
    what: str
    actor: Optional[str]
    detail: dict[str, Any]


class PartyCase(BaseModel):
    case_id: str
    status: CaseStatus
    outcome: Optional[CaseOutcome]
    opened_at: datetime
    closed_at: Optional[datetime]
    assignee: Optional[str]
    previous_case_id: Optional[str]


class Party(BaseModel):
    party_id: str
    name: Optional[str]
    kind: Optional[str]
    provisional: bool
    accounts: list[str]
    cases: list[PartyCase]


class Transfer(BaseModel):
    transaction_id: str
    event_time: datetime
    src_node: str
    dst_node: str
    amount: float
    pay_currency: Optional[str]
    payment_format: Optional[str]


class AccountHistory(BaseModel):
    """Counts and totals cover the transfers returned, not the account's whole life."""

    account: str
    party_id: Optional[str] = None
    sent: int
    received: int
    distinct_receivers: int = 0
    distinct_senders: int = 0
    # By currency: adding yen to dollars means nothing.
    sent_totals: dict[str, float] = {}
    received_totals: dict[str, float] = {}
    transfers: list[Transfer]


class AccountGraph(BaseModel):
    centre: str
    hops: int
    accounts: int
    transfers: int
    fan_out: int
    fan_in: int
    edges: list[Transfer]


class RulesSummary(BaseModel):
    version: int
    status: Literal["draft", "simulated", "pending", "active", "retired", "discarded"]
    revision: int
    based_on: Optional[int]
    reason: Optional[str]
    return_reason: Optional[str]
    created_by: str
    created_at: datetime
    simulated_against: Optional[int]
    submitted_by: Optional[str]
    submitted_at: Optional[datetime]
    approved_by: Optional[str]
    activated_at: Optional[datetime]
    retired_at: Optional[datetime]


class Compared(BaseModel):
    current: int
    proposed: int


class ComparedDay(Compared):
    day: date


class ComparedRule(Compared):
    rule_id: str


class ComparedChains(Compared):
    total: int
    lost: int
    gained: int


class ComparedTypology(ComparedChains):
    typology: str


class Simulation(BaseModel):
    transfers: int
    days: int
    alerts: Compared
    # Accounts the flagged transfers came from.
    senders: Compared
    laundering: Compared
    by_day: list[ComparedDay]
    by_rule: list[ComparedRule]
    chains: ComparedChains
    by_typology: list[ComparedTypology]


class RulesVersion(RulesSummary):
    active_version: int
    # The caller created, edited or submitted it, so somebody else has to approve it.
    worked_on: bool
    rules: RuleSet
    # What the numbers are compared with on screen.
    base_rules: RuleSet
    simulation: Optional[Simulation]
