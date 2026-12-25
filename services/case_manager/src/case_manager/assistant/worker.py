"""Answer what the console asked for, one run at a time.

    python -m case_manager.assistant.worker

Its own process: a slow or dead provider cannot hold up a case.
"""
from __future__ import annotations

import logging
import os
import signal
import threading

import psycopg2
from prometheus_client import Counter, start_http_server

from case_manager import llm, regulatory, store
from case_manager.assistant import evidence, flow, render, runs, tasks
from case_manager.assistant.masking import Leak, Masker

logger = logging.getLogger(__name__)

RUNS = Counter("assistant_runs_total", "Finished runs", ["task", "outcome"])
POLL_SECONDS = 1.0


def answer(run: dict, ledger: llm.Ledger) -> None:
    """Do one run and store what came of it. Never raises for the model's sake."""
    failure, draft, result, mark = None, None, None, None
    try:
        row = store.get_row(run["case_id"])
        file = evidence.load(row)
        mark = evidence.fingerprint(file)
        masker = Masker()
        if run["task"] == "question":
            file.documents = regulatory.relevant(file, run["question"], masker, ledger,
                                                 run["run_id"])
        facts = evidence.facts(file, masker)
        draft = flow.run(_task(run, row, facts, masker), facts, masker, ledger, run["run_id"],
                         stopped=lambda: runs.is_stopped(run["run_id"]))
        if draft.answer is None:
            failure = "no_grounded_answer"
        else:
            result = getattr(render, run["task"])(draft.answer, facts, masker)
            result["facts"] = [render.fact(fact, facts, masker) for fact in facts]
    except flow.Stopped:
        failure = "stopped"
    except llm.OverBudget as exc:
        logger.warning("%s: %s", run["run_id"], exc)
        failure = "over_budget"
    except Leak as exc:
        # Nothing was sent. Somebody has to look at why masking missed it.
        logger.error("%s: refused to send, %s", run["run_id"], exc)
        failure = "leak"
    except llm.Unavailable as exc:
        logger.warning("%s: %s", run["run_id"], exc)
        failure = "unavailable"
    stored = runs.finish(run["run_id"], result=result, failure=failure,
                         rejections=draft.rejections if draft else [],
                         attempts=draft.attempts if draft else 0, model=llm.MODEL,
                         prompt=tasks.PROMPT_VERSION, evidence=mark)
    outcome = (failure or "done") if stored else "stopped"
    RUNS.labels(task=run["task"], outcome=outcome).inc()
    logger.info("%s %s: %s", run["run_id"], run["task"], outcome)


def _task(run: dict, row: dict, facts: list, masker: Masker) -> tasks.Task:
    if run["task"] == "question":
        return tasks.question(facts, masker.mask_free_text(run["question"]))
    if run["task"] == "report":
        return tasks.report(facts, masker.mask_free_text(row["outcome_reason"] or ""))
    return tasks.brief(facts)


def work(ledger: llm.Ledger) -> bool:
    """Do the next run, if there is one."""
    run = runs.claim()
    if run is None:
        return False
    try:
        answer(run, ledger)
    except psycopg2.OperationalError:
        raise
    except Exception:
        logger.exception("%s failed", run["run_id"])
        runs.finish(run["run_id"], failure="unavailable")
        RUNS.labels(task=run["task"], outcome="error").inc()
    return True


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    # The client library logs every request it makes.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    stop = threading.Event()
    for name in (signal.SIGTERM, signal.SIGINT):
        signal.signal(name, lambda *_: stop.set())
    if not llm.enabled():
        logger.warning("the assistant is off: set LLM_ENABLED=true and LLM_API_KEY")
        stop.wait()
        return
    store.init_schema()
    regulatory.init_schema()
    start_http_server(int(os.getenv("METRICS_PORT", "9100")))
    logger.info("answering with %s, at most %s USD a day", llm.MODEL, llm.DAILY_BUDGET_USD)
    ledger = llm.PostgresLedger()
    while not stop.is_set():
        try:
            busy = work(ledger)
        except psycopg2.OperationalError:
            logger.warning("case store unavailable, trying again")
            busy = False
        if not busy:
            stop.wait(POLL_SECONDS)


if __name__ == "__main__":
    main()
