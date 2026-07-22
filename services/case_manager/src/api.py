"""
The investigation API: what an analyst clicks, and what an agent calls.

WHY THESE ENDPOINTS AND NOT OTHERS
----------------------------------
An LLM agent asked to investigate an alert needs TOOLS. Without them it has a case id and
a prompt, and it will do what a language model does with no evidence: write something
fluent and invent the reasoning. In a compliance record that is the worst failure mode
available.

So the endpoints are chosen to be exactly the questions an investigator asks:

    GET  /cases                        what needs looking at, worst first
    GET  /cases/{id}                   why did the platform stop this one
    POST /cases/{id}/close             here is what I concluded          <- the new fact
    GET  /accounts/{node}/history      what has this account been doing
    GET  /accounts/{node}/graph        who does it move money with       <- the ring

`/close` is the endpoint that matters most. It is the only place a fact enters the system
that the platform did not already know, and it is the label the next model trains on.
Everything else here exists to help a human (or an agent) get to it.
"""
from __future__ import annotations

import os
from typing import Optional

from fastapi import APIRouter, FastAPI, HTTPException, Query
from prometheus_client import make_asgi_app
from pydantic import BaseModel

from libs.observability.tracing import setup_tracing
from libs.schemas.pydantic_models.case import Case, CaseOutcome, CaseStatus
from services.case_manager.src import lakehouse, qa, store

app = FastAPI(title="Investigation API",
              description="Cases, account history, and the money-flow graph around them.")
router = APIRouter(prefix="/api/v1")

setup_tracing(app, service_name="fraud-case-manager")

# The counters this platform actually cares about live in trace.py and llm.py —
# llm_investigations_total, llm_ungrounded_total, llm_investigation_seconds, and friends. They were
# being incremented in memory and never read: this is the endpoint that makes them visible, the same
# way every other service in this platform exposes one.
metrics_app = make_asgi_app()
app.mount("/metrics", metrics_app)


class CloseRequest(BaseModel):
    outcome: CaseOutcome
    analyst: str
    notes: Optional[str] = None


class AskRequest(BaseModel):
    question: str


@app.get("/health")
def health():
    return {"status": "UP"}


@app.get("/ready")
def ready():
    try:
        store.queue(limit=1)
        return {"status": "READY"}
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"case store unreachable: {exc}")


@router.get("/cases", response_model=list[Case])
def list_cases(status: CaseStatus = CaseStatus.OPEN,
               limit: int = Query(50, le=500)):
    """The analyst queue, riskiest first. An LLM triage assistant reads exactly this."""
    return store.queue(limit=limit, status=status)


@router.get("/cases/{case_id}", response_model=Case)
def get_case(case_id: str):
    """
    One case, with everything the platform knew when it decided: the feature snapshot, the
    SHAP contributions, and the rules that fired WITH the values that fired them.

    That last part is what makes the case narratable. `rule_score = 1.0` explains nothing;
    "paid 47 distinct counterparties across 30 banks in the last hour" is a case.
    """
    case = store.get(case_id)
    if case is None:
        raise HTTPException(status_code=404, detail=f"no case {case_id}")
    return case


@router.post("/cases/{case_id}/close", response_model=Case)
def close_case(case_id: str, request: CloseRequest):
    """
    An analyst reaches a verdict — the one moment new information enters this system.

    Refuses to re-close a closed case. A compliance record that can be rewritten after the
    fact is not a compliance record, and a training label that moves under the model's feet
    is not a label.
    """
    case = store.close(case_id, request.outcome, request.analyst, request.notes)
    if case is None:
        existing = store.get(case_id)
        if existing is None:
            raise HTTPException(status_code=404, detail=f"no case {case_id}")
        raise HTTPException(
            status_code=409,
            detail=f"{case_id} was already closed as '{existing.outcome}' by "
                   f"{existing.assignee}; a verdict is not editable")
    return case


@router.post("/cases/{case_id}/ask")
def ask_case(case_id: str, request: AskRequest):
    """
    "Why was this flagged?" — or any other question about this ONE case, answered on demand.

    A DIFFERENT thing from the write-up in `llm_triage`: that one is generated automatically,
    the moment the case opens, whether anyone asks or not. This endpoint is for the question an
    analyst actually has RIGHT NOW, over the same evidence and the same grounding guardrail — see
    services/case_manager/src/qa.py. Synchronous: on CPU-only Ollama this can take 30s-3min; on
    vLLM it does not.
    """
    case = store.get(case_id)
    if case is None:
        raise HTTPException(status_code=404, detail=f"no case {case_id}")
    return qa.ask(case, request.question)


@router.get("/accounts/{node}/history")
def account_history(node: str, limit: int = Query(100, le=1000)):
    """
    What this account has actually been doing — from the lakehouse, not from a cache.

    An agent cannot judge whether 47 counterparties in an hour is alarming without knowing
    whether this account normally pays 2 or 200.
    """
    return lakehouse.account_history(node, limit=limit)


@router.get("/accounts/{node}/graph")
def account_graph(node: str, hops: int = Query(1, ge=1, le=2),
                  limit: int = Query(200, le=1000)):
    """
    The money-flow neighbourhood: who pays this account, and who it pays.

    This is the endpoint that makes an AML agent possible rather than decorative. A mule is
    invisible one transaction at a time and obvious as a shape — money in from many, out to
    many. No single-row feature can see two hops away; this can.

    Capped at 2 hops: the graph is edge-heavy (2.09M accounts, 31.9M transfers) and a
    3-hop neighbourhood of a hub account is most of the dataset. Beyond two hops the question
    is not "who is nearby" but "what SHAPE is this", and that is /rings.
    """
    return lakehouse.neighbourhood(node, hops=hops, limit=limit)


@router.get("/accounts/{node}/rings")
def account_rings(node: str,
                  max_hops: int = Query(6, ge=2, le=8),
                  window_days: int = Query(7, ge=1, le=30)):
    """
    Did money leave this account and come back — and how?

    THE ONE QUESTION NEITHER MODEL CAN ANSWER. Measured against IBM's own typology key, at the
    deployed alert budget: LightGBM catches 56.4% of CYCLE transactions, its WORST of the eight
    typologies, exactly as the hop count predicts. A ring is not visible in one row, and it is
    not visible two hops out either, which is where a 2-layer GNN stops looking.

    It is also the only endpoint that returns something a compliance officer can FILE. A model
    says "0.94" and there is nothing to write down. This returns the ring:

        "$2.3M left 66_MULE_OUT, passed through five accounts across four days, and 94% of it
         returned. Path: 66_MULE_OUT -> ... -> 66_MULE_OUT."

    A cycle is NOT proof of laundering — most rings in a 2.07M-account graph are commerce, and
    saying otherwise would bury an analyst in true-but-meaningless findings. It is evidence, and
    the ranking (by how much of the money came back) is what makes it worth reading.
    """
    from services.case_manager.src import graph

    return graph.ring_summary(node)


@router.get("/accounts/{source}/path-to/{target}")
def path_between(source: str, target: str, max_hops: int = Query(8, ge=1, le=8)):
    """
    How are these two accounts connected?

    The question an investigator asks the moment two names appear in the same file — and the one
    that is genuinely impossible in SQL, because the LENGTH of the answer is not known before it
    is found. A recursive CTE over 63.8M edges does not come back.
    """
    from services.case_manager.src import graph

    return {"source": source, "target": target,
            "paths": graph.shortest_path_between(source, target, max_hops)}


app.include_router(router)


if __name__ == "__main__":
    import uvicorn
    store.init_schema()
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8003")))
