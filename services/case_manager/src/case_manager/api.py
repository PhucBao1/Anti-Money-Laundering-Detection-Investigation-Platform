"""Investigation API: queues, cases from review to a filed report, customers and money flow.

Every route needs a Keycloak access token and an AML role, and every view and change is recorded
in the audit log. Rules about who may do what live in workflow.py and views.py.
"""
from __future__ import annotations

import logging
import threading
import os
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Literal, Optional

import psycopg2
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from prometheus_client import make_asgi_app
from pydantic import BaseModel, ConfigDict, Field

from fincrime_core.observability.tracing import setup_tracing
from fincrime_core.contracts.case import Case
from fincrime_core.rules import Edits
from case_manager import (audit, auth, lakehouse, llm, parties, report, rules, schemas, simulation,
                          staff, store, views, workflow)
from case_manager.assistant import evidence, runs
from case_manager.auth import AML_READERS, Role, User

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Fail at startup, not on the first request.
    auth.get_verifier()
    store.init_schema()
    rules.ensure_first()
    stop = threading.Event()
    threading.Thread(target=rules.keep_published, args=(stop,), daemon=True).start()
    yield
    stop.set()


app = FastAPI(lifespan=lifespan,
              title="Investigation API",
              description="Cases, account history, and the money-flow graph around them.")


def allowed(*roles: Role):
    """A dependency that returns the caller, or answers 403 and records the refusal."""
    def check(request: Request, user: User = Depends(auth.current_user)) -> User:
        if not user.has(*roles):
            audit.record_now(user, request.scope["route"].name, result="denied",
                             case_id=request.path_params.get("case_id"), why="role")
            raise HTTPException(403, "your role does not allow this")
        return user

    return check


def reader(user: User = Depends(allowed(*AML_READERS))) -> User:
    staff.remember(user)
    return user


router = APIRouter(prefix="/api/v1", dependencies=[Depends(reader)],
                   responses={status: {"model": schemas.Problem} for status in (403, 404, 409)})

setup_tracing(app, service_name="fraud-case-manager")

metrics_app = make_asgi_app()
app.mount("/metrics", metrics_app)


@app.exception_handler(psycopg2.OperationalError)
def database_unavailable(_: Request, exc: psycopg2.OperationalError) -> JSONResponse:
    """The database is restarting or unreachable, so the caller should retry."""
    logger.warning("case store unavailable: %s", exc)
    return JSONResponse({"detail": "case store unavailable", "code": "unavailable", "words": []}, status_code=503,
                        headers={"Retry-After": "5"})


@app.exception_handler(lakehouse.Unavailable)
def transfers_unavailable(_: Request, exc: lakehouse.Unavailable) -> JSONResponse:
    logger.warning("transfer store unavailable: %s", exc)
    return JSONResponse({"detail": "transfer history unavailable", "code": "no_transfers", "words": []}, status_code=503)


@app.exception_handler(simulation.Unavailable)
def history_unavailable(_: Request, exc: simulation.Unavailable) -> JSONResponse:
    logger.warning("rule history unavailable: %s", exc)
    return JSONResponse({"detail": "no history to replay", "code": "no_history", "words": []}, status_code=503)


@app.exception_handler(workflow.Refused)
def action_refused(_: Request, refusal: workflow.Refused) -> JSONResponse:
    return JSONResponse({"detail": str(refusal), "code": refusal.code, "words": refusal.words},
                        status_code=refusal.status)


# Codes for refusals raised with a status alone.
CODES = {401: "sign_in", 403: "role", 404: "not_found", 409: "refused", 503: "unavailable"}


@app.exception_handler(HTTPException)
def http_error(_: Request, exc: HTTPException) -> JSONResponse:
    return JSONResponse({"detail": exc.detail, "words": [],
                         "code": getattr(exc, "code", CODES.get(exc.status_code, "refused"))},
                        status_code=exc.status_code, headers=exc.headers)


class Body(BaseModel):
    # Rejects fields such as `analyst`: the actor comes from the token.
    model_config = ConfigDict(extra="forbid")


class Change(Body):
    # The version the caller was looking at. A stale one gets 409.
    version: int


class Assign(Change):
    username: str


class Assessment(Change):
    leaning: Literal["suspicious", "not_suspicious", "unsure"]
    reason: str


class Conclusion(Change):
    conclusion: Literal["suspicious", "not_suspicious", "inconclusive"]
    reason: str
    crime_signs: bool = False


class Return(Change):
    reason: str


class Filing(Change):
    confirmation_code: str


class Snooze(Change):
    until: datetime
    reason: str


class BranchQuestion(Change):
    recipient: str
    question: str
    due_at: datetime


class BranchAnswer(Body):
    answer: str


class RulesDraft(Body):
    based_on: int


class RulesChange(Body):
    # The revision the caller was looking at.
    revision: int


class RulesEdit(RulesChange):
    edits: Edits


class RulesReason(RulesChange):
    reason: str


class Question(Body):
    question: str = Field(min_length=3, max_length=500)


class ReportEdit(Body):
    # The revision the caller was looking at, 0 before the first save.
    revision: int
    content: report.Content


@app.get("/health")
def health():
    return {"status": "UP"}


@app.get("/ready")
def ready():
    try:
        store.ping()
        return {"status": "READY"}
    except Exception as exc:
        logger.warning("not ready: %s", exc)
        raise HTTPException(status_code=503, detail="case store unreachable") from exc


def _load(case_id: str) -> dict:
    row = store.get_row(case_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"no case {case_id}")
    return row


def _viewed(user: User, action: str, row: dict, **detail) -> None:
    # Before the answer leaves: a view that cannot be recorded does not happen.
    audit.record_now(user, action, case_id=row["case_id"], party_id=row["party_id"], **detail)


@router.get("/home", response_model=schemas.Home)
def home(user: User = Depends(reader)):
    """Return the work waiting for the caller, by role."""
    return views.home(user)


@router.get("/queues/{queue_id}/cases", response_model=list[schemas.CaseSummary])
def list_queue(queue_id: str, limit: int = Query(50, ge=1, le=500), user: User = Depends(reader)):
    """Return a queue, nearest legal deadline first."""
    if queue_id not in views.QUEUES:
        raise HTTPException(404, f"no queue {queue_id}; there are {', '.join(views.QUEUES)}")
    audit.record_now(user, "view_queue", queue=queue_id)
    return views.queue(queue_id, user, limit)


@router.post("/queues/unassigned:claim-next", response_model=Optional[Case])
def claim_next(user: User = Depends(allowed(Role.INVESTIGATOR))):
    """Take the most urgent case nobody has. Returns null when there is none."""
    return workflow.claim_next(user)


@router.get("/cases/{case_id}", response_model=schemas.CaseDetail)
def get_case(case_id: str, user: User = Depends(reader)):
    """Return a case. Its scores are separate: see `/scores`."""
    row = _load(case_id)
    _viewed(user, "view", row)
    return views.case_detail(row, user)


@router.get("/cases/{case_id}/evidence", response_model=list[schemas.Evidence])
def get_evidence(case_id: str, user: User = Depends(reader)):
    """Return the transfers, the rules with the values that fired them, and any ring."""
    _viewed(user, "view_evidence", _load(case_id))
    return views.evidence(case_id)


@router.get("/cases/{case_id}/scores", response_model=list[schemas.Scores])
def get_scores(case_id: str, user: User = Depends(reader)):
    """Return the scores and what drove them.

    An investigator gets 409 until they have recorded their own assessment.
    """
    row = _load(case_id)
    _require_scores(row, user, "view_scores")
    _viewed(user, "view_scores", row)
    return views.scores(row, user)


def _require_scores(row: dict, user: User, action: str) -> None:
    if not views.may_see_scores(row, user):
        audit.record_now(user, action, case_id=row["case_id"], party_id=row["party_id"],
                         result="denied", why="no assessment yet")
        raise workflow.Refused("record your own assessment first", code="assess_first")


@router.get("/cases/{case_id}/timeline", response_model=list[schemas.TimelineEntry])
def get_timeline(case_id: str, user: User = Depends(reader)):
    """Return the transfers and the steps taken, oldest first."""
    _viewed(user, "view_timeline", _load(case_id))
    return views.timeline(case_id)


@router.get("/cases/{case_id}/audit", response_model=list[schemas.AuditEvent])
def get_audit(case_id: str, user: User = Depends(allowed(
        Role.INVESTIGATOR, Role.CONTROLLER, Role.LEGAL_REPRESENTATIVE, Role.AUDITOR))):
    """Return everything recorded about the case, newest first. Investigators: own cases only."""
    row = _load(case_id)
    others = user.has(Role.CONTROLLER, Role.LEGAL_REPRESENTATIVE, Role.AUDITOR)
    if not others and row["assignee_id"] != user.id:
        audit.record_now(user, "view_audit", case_id=case_id, result="denied",
                         why="not the assignee")
        raise HTTPException(403, "you can only read the log of your own cases")
    _viewed(user, "view_audit", row)
    return audit.of_case(case_id)


@router.get("/staff/investigators", response_model=list[str])
def list_investigators(_: User = Depends(allowed(Role.DETECTION_MANAGER))):
    """Return the investigators who have signed in, for assigning a case."""
    return staff.investigators()


@router.post("/cases/{case_id}:assign", response_model=Case)
def assign(case_id: str, body: Assign, user: User = Depends(allowed(Role.DETECTION_MANAGER))):
    """Give the case to an investigator."""
    return workflow.assign(case_id, body.version, body.username, user)


@router.post("/cases/{case_id}:assess", response_model=Case)
def assess(case_id: str, body: Assessment, user: User = Depends(allowed(Role.INVESTIGATOR))):
    """Record what the evidence alone suggests. Final, and opens the scores to the caller."""
    return workflow.assess(case_id, body.version, body.leaning, body.reason, user)


@router.post("/cases/{case_id}:conclude", response_model=Case)
def conclude(case_id: str, body: Conclusion, user: User = Depends(allowed(Role.INVESTIGATOR))):
    """Close the case, or start a report. Signs of a crime start a 24-hour clock."""
    return workflow.conclude(case_id, body.version, body.conclusion, body.reason,
                             body.crime_signs, user)


@router.post("/cases/{case_id}:submit", response_model=Case)
def submit(case_id: str, body: Change, user: User = Depends(allowed(Role.INVESTIGATOR))):
    """Send the saved report to the controller. 422 names the parts still empty."""
    return workflow.submit(case_id, body.version, user)


# The role depends on the step, and a refused attempt is recorded, so workflow.py checks it.
@router.post("/cases/{case_id}:approve", response_model=Case)
def approve(case_id: str, body: Change, user: User = Depends(reader)):
    """Sign as controller, or as legal representative after the controller."""
    return workflow.approve(case_id, body.version, user)


@router.post("/cases/{case_id}:return", response_model=Case)
def send_back(case_id: str, body: Return, user: User = Depends(reader)):
    """Send the report back to its author with a reason."""
    return workflow.send_back(case_id, body.version, body.reason, user)


@router.post("/cases/{case_id}:file", response_model=Case)
def file_report(case_id: str, body: Filing, user: User = Depends(
        allowed(Role.INVESTIGATOR, Role.LEGAL_REPRESENTATIVE))):
    """Record the confirmation code after sending the report through the official channel."""
    return workflow.file_report(case_id, body.version, body.confirmation_code, user)


@router.post("/cases/{case_id}:snooze", response_model=Case)
def snooze(case_id: str, body: Snooze, user: User = Depends(allowed(Role.INVESTIGATOR))):
    """Put the case aside, never past its deadline."""
    return workflow.snooze(case_id, body.version, body.until, body.reason, user)


@router.post("/cases/{case_id}:resume", response_model=Case)
def resume(case_id: str, body: Change, user: User = Depends(allowed(Role.INVESTIGATOR))):
    return workflow.resume(case_id, body.version, user)


@router.post("/cases/{case_id}/information-requests", status_code=201,
             response_model=schemas.InformationRequest)
def ask_branch(case_id: str, body: BranchQuestion,
               user: User = Depends(allowed(Role.INVESTIGATOR))):
    """Ask a branch. Answers 422, naming the words, if the text could reveal the case."""
    return workflow.ask_branch(case_id, body.version, body.recipient, body.question,
                               body.due_at, user)


@router.post("/cases/{case_id}/information-requests/{request_id}:answer",
             response_model=schemas.InformationRequest)
def answer_request(case_id: str, request_id: str, body: BranchAnswer,
                   user: User = Depends(allowed(Role.INVESTIGATOR))):
    return workflow.record_answer(case_id, request_id, body.answer, user)


@router.get("/cases/{case_id}/report", response_model=schemas.Report)
def get_report(case_id: str, user: User = Depends(reader)):
    """Return the report: the draft, or what was submitted once it is with the approvers."""
    row = _load(case_id)
    _viewed(user, "view_report", row)
    return report.read(row)


@router.put("/cases/{case_id}/report", response_model=schemas.Report)
def save_report(case_id: str, body: ReportEdit, user: User = Depends(allowed(Role.INVESTIGATOR))):
    """Save the parts a person writes."""
    report.save(case_id, body.revision, body.content, user)
    return report.read(_load(case_id))


assistant_users = allowed(Role.INVESTIGATOR, Role.CONTROLLER, Role.LEGAL_REPRESENTATIVE)


@router.get("/cases/{case_id}/assistant", response_model=schemas.Assistant)
def get_assistant(case_id: str, user: User = Depends(reader)):
    """Return what the assistant wrote. An investigator gets 409 until they have assessed."""
    row = _load(case_id)
    # The assistant is told the model's score, so what it writes can repeat it.
    _require_scores(row, user, "view_assistant")
    _viewed(user, "view_assistant", row)
    found = runs.of_case(case_id)
    brief = next((run for run in found if run["task"] == "brief" and run["status"] == "done"), None)
    names = {"brief": "brief", "question": "answer", "report": "report"}
    return {"enabled": llm.enabled(),
            "out_of_date": bool(brief) and brief["evidence"] != evidence.fingerprint(
                evidence.load(row, history=False)),
            "runs": [{**run, names[run["task"]]: run["result"]} for run in found]}


@router.get("/cases/{case_id}/assistant/busy")
def assistant_busy(case_id: str, _: User = Depends(reader)) -> bool:
    """Whether an answer is on its way. For a page that waits: it reveals nothing, so it is not
    recorded as a view."""
    return any(run["status"] in ("queued", "running") for run in runs.of_case(case_id))


def _ask(case_id: str, task: str, user: User, question: str | None = None) -> None:
    row = _load(case_id)
    _require_scores(row, user, f"assistant_{task}")
    if not llm.enabled():
        raise workflow.Refused("the assistant is switched off", code="assistant_off")
    if task == "report" and (row["status"] != "drafting" or row["assignee_id"] != user.id):
        raise workflow.Refused("only the person writing the report can have it drafted",
                               code="wrong_step")
    runs.enqueue(case_id, row["party_id"], task, user, question)


@router.post("/cases/{case_id}/assistant:brief", status_code=202)
def write_brief(case_id: str, user: User = Depends(allowed(Role.INVESTIGATOR))) -> None:
    """Weigh the case again, for instance after new evidence."""
    _ask(case_id, "brief", user)


@router.post("/cases/{case_id}/assistant:draft-report", status_code=202)
def draft_report(case_id: str, user: User = Depends(allowed(Role.INVESTIGATOR))) -> None:
    """Draft sections IV.3 and IV.4. The draft changes nothing until a person copies it."""
    _ask(case_id, "report", user)


@router.post("/cases/{case_id}/assistant:ask", status_code=202)
def ask_assistant(case_id: str, body: Question, user: User = Depends(assistant_users)) -> None:
    """Ask about this case. Read the answer from `GET .../assistant`."""
    _ask(case_id, "question", user, body.question)


@router.post("/cases/{case_id}/assistant/runs/{run_id}:stop", status_code=204)
def stop_assistant(case_id: str, run_id: str, user: User = Depends(assistant_users)) -> None:
    runs.stop(case_id, _load(case_id)["party_id"], run_id, user)


@router.get("/parties/{party_id}", response_model=schemas.Party)
def get_party(party_id: str, user: User = Depends(reader)):
    """Return a customer: name, every account, and their cases, newest first."""
    party = parties.profile(party_id)
    if party is None:
        raise HTTPException(404, f"no customer {party_id}")
    audit.record_now(user, "view_party", party_id=party_id)
    return party


@router.get("/accounts/{node}/history", response_model=schemas.AccountHistory)
def account_history(node: str, limit: int = Query(100, le=1000),
                    user: User = Depends(reader)):
    """Return an account's transfers, newest first, with totals sent and received."""
    audit.record_now(user, "view_account", account=node)
    return {**lakehouse.account_history(node, limit=limit), "party_id": parties.owner_of(node)}


@router.post("/accounts/{node}:reveal", status_code=204)
def reveal_account(node: str, case_id: Optional[str] = None, user: User = Depends(reader)) -> None:
    """Record that the caller uncovered an account number the console shows masked."""
    audit.record_now(user, "reveal_account", case_id=case_id, account=node)


@router.get("/accounts/{node}/graph", response_model=schemas.AccountGraph)
def account_graph(node: str, hops: int = Query(1, ge=1, le=2),
                  limit: int = Query(200, le=1000), user: User = Depends(reader)):
    """Return the transfers around an account, up to 2 hops away.

    Limited to 2 hops because a hub account's 3-hop neighbourhood covers most of the data.
    Use `/rings` to find money that returns to the account.
    """
    audit.record_now(user, "view_graph", account=node)
    return lakehouse.neighbourhood(node, hops=hops, limit=limit)


@router.get("/accounts/{node}/rings")
def account_rings(node: str,
                  max_hops: int = Query(6, ge=2, le=8),
                  window_days: int = Query(7, ge=1, le=30), user: User = Depends(reader)):
    """Return rings and layering chains that pass through the account.

    Rings are ordered by the share of money that came back. A ring is evidence, not proof:
    most rings are ordinary trade.
    """
    from case_manager import graph

    audit.record_now(user, "view_rings", account=node)
    return graph.ring_summary(node, max_hops=max_hops, window_days=window_days)


@router.get("/accounts/{source}/path-to/{target}")
def path_between(source: str, target: str, max_hops: int = Query(8, ge=1, le=8),
                 user: User = Depends(reader)):
    """Return the shortest path of transfers from one account to another.

    Returns no path if the hops of the shortest one are not in time order.
    """
    from case_manager import graph

    audit.record_now(user, "view_path", account=source, target=target)
    return {"source": source, "target": target,
            "paths": graph.shortest_path_between(source, target, max_hops)}


manager = allowed(Role.DETECTION_MANAGER)


@router.get("/rules", response_model=list[schemas.RulesSummary])
def list_rules(_: User = Depends(allowed(Role.DETECTION_MANAGER, Role.AUDITOR))):
    """Return every version of the rules, newest first."""
    return rules.versions()


@router.get("/rules/{version}", response_model=schemas.RulesVersion)
def get_rules(version: int,
              user: User = Depends(allowed(Role.DETECTION_MANAGER, Role.AUDITOR))):
    """Return one version, the one it came from, and its simulation."""
    return rules.get(version, user)


@router.post("/rules", response_model=schemas.RulesSummary, status_code=201)
def draft_rules(body: RulesDraft, user: User = Depends(manager)):
    """Start a new version from an existing one."""
    return rules.draft(body.based_on, user)


@router.post("/rules/{version}:edit", response_model=schemas.RulesSummary)
def edit_rules(version: int, body: RulesEdit, user: User = Depends(manager)):
    """Change numbers, relative to the version this one is based on."""
    return rules.edit(version, body.revision, body.edits, user)


@router.post("/rules/{version}:simulate", response_model=schemas.RulesSummary)
def simulate_rules(version: int, body: RulesChange, user: User = Depends(manager)):
    """Replay past transfers under this version and the one in force. Takes a few seconds."""
    return rules.simulate(version, body.revision, user)


@router.post("/rules/{version}:submit", response_model=schemas.RulesSummary)
def submit_rules(version: int, body: RulesReason, user: User = Depends(manager)):
    """Ask for approval. The version must have been simulated against the rules in force."""
    return rules.submit(version, body.revision, body.reason, user)


@router.post("/rules/{version}:approve", response_model=schemas.RulesSummary)
def approve_rules(version: int, body: RulesChange, user: User = Depends(manager)):
    """Put the version in force. Refused for anyone who worked on it."""
    return rules.approve(version, body.revision, user)


@router.post("/rules/{version}:return", response_model=schemas.RulesSummary)
def return_rules(version: int, body: RulesReason, user: User = Depends(manager)):
    """Send the version back to its authors."""
    return rules.send_back(version, body.revision, body.reason, user)


@router.post("/rules/{version}:discard", response_model=schemas.RulesSummary)
def discard_rules(version: int, body: RulesChange, user: User = Depends(manager)):
    """Drop a draft."""
    return rules.discard(version, body.revision, user)


app.include_router(router)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8002")))
