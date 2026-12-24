"""Investigation API: the case queue, analyst verdicts, account history and money-flow graph.

Every route needs a Keycloak access token and an AML role. Closing a case records the caller's
verdict, which is the label for future training.
"""
from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from typing import Optional

import psycopg2
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from prometheus_client import make_asgi_app
from pydantic import BaseModel, ConfigDict

from libs.observability.tracing import setup_tracing
from libs.schemas.pydantic_models.case import Case, CaseOutcome, CaseStatus
from services.case_manager.src import auth, lakehouse, qa, store
from services.case_manager.src.auth import AML_READERS, Role, User, require

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Fail at startup, not on the first request.
    auth.get_verifier()
    store.init_schema()
    yield


app = FastAPI(lifespan=lifespan,
              title="Investigation API",
              description="Cases, account history, and the money-flow graph around them.")
router = APIRouter(prefix="/api/v1", dependencies=[Depends(require(*AML_READERS))])

setup_tracing(app, service_name="fraud-case-manager")

# Exposes the counters defined in trace.py and llm.py.
metrics_app = make_asgi_app()
app.mount("/metrics", metrics_app)


@app.exception_handler(psycopg2.OperationalError)
def database_unavailable(_: Request, exc: psycopg2.OperationalError) -> JSONResponse:
    """The database is restarting or unreachable, so the caller should retry."""
    logger.warning("case store unavailable: %s", exc)
    return JSONResponse({"detail": "case store unavailable"}, status_code=503,
                        headers={"Retry-After": "5"})


class CloseRequest(BaseModel):
    # Rejects `analyst`, which callers used to send: the actor comes from the token.
    model_config = ConfigDict(extra="forbid")

    outcome: CaseOutcome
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
        logger.warning("not ready: %s", exc)
        raise HTTPException(status_code=503, detail="case store unreachable") from exc


@router.get("/cases", response_model=list[Case])
def list_cases(status: CaseStatus = CaseStatus.OPEN,
               limit: int = Query(50, le=500)):
    """Return cases with the given status, highest risk first."""
    return store.queue(limit=limit, status=status)


@router.get("/cases/{case_id}", response_model=Case)
def get_case(case_id: str):
    """Return one case with the evidence behind its decision.

    Includes the feature snapshot, SHAP contributions, and each rule with the values that fired it.
    """
    case = store.get(case_id)
    if case is None:
        raise HTTPException(status_code=404, detail=f"no case {case_id}")
    return case


@router.post("/cases/{case_id}/close", response_model=Case)
def close_case(case_id: str, request: CloseRequest,
               user: User = Depends(require(Role.INVESTIGATOR))):
    """Record an analyst's verdict and close the case.

    A closed case cannot be changed: closing it again returns 409.
    """
    case = store.close(case_id, request.outcome, user.username, request.notes)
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
def ask_case(case_id: str, request: AskRequest,
             _: User = Depends(require(Role.INVESTIGATOR, Role.CONTROLLER,
                                       Role.LEGAL_REPRESENTATIVE))):
    """Answer a question about one case, using only that case's evidence.

    Synchronous. Expect 30 seconds to 3 minutes when the model runs on CPU.
    If no grounded answer is found, returns a refusal with `grounded: false`.
    """
    case = store.get(case_id)
    if case is None:
        raise HTTPException(status_code=404, detail=f"no case {case_id}")
    return qa.ask(case, request.question)


@router.get("/accounts/{node}/history")
def account_history(node: str, limit: int = Query(100, le=1000)):
    """Return an account's transfers, newest first, with totals sent and received."""
    return lakehouse.account_history(node, limit=limit)


@router.get("/accounts/{node}/graph")
def account_graph(node: str, hops: int = Query(1, ge=1, le=2),
                  limit: int = Query(200, le=1000)):
    """Return the transfers around an account, up to 2 hops away.

    Limited to 2 hops because a hub account's 3-hop neighbourhood covers most of the data.
    Use `/rings` to find money that returns to the account.
    """
    return lakehouse.neighbourhood(node, hops=hops, limit=limit)


@router.get("/accounts/{node}/rings")
def account_rings(node: str,
                  max_hops: int = Query(6, ge=2, le=8),
                  window_days: int = Query(7, ge=1, le=30)):
    """Return rings and layering chains that pass through the account.

    Rings are ordered by the share of money that came back. A ring is evidence, not proof:
    most rings are ordinary trade.
    """
    from services.case_manager.src import graph

    return graph.ring_summary(node, max_hops=max_hops, window_days=window_days)


@router.get("/accounts/{source}/path-to/{target}")
def path_between(source: str, target: str, max_hops: int = Query(8, ge=1, le=8)):
    """Return the shortest path of transfers from one account to another.

    Returns no path if the hops of the shortest one are not in time order.
    """
    from services.case_manager.src import graph

    return {"source": source, "target": target,
            "paths": graph.shortest_path_between(source, target, max_hops)}


app.include_router(router)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8002")))
