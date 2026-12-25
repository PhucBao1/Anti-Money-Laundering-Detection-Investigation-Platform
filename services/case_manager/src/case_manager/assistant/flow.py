"""Write, check, and once more if the check fails. A second failure means no answer at all.

A rejected draft is never shown, not even with a warning: someone in a hurry would trust it.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from case_manager import llm
from case_manager.assistant import checks
from case_manager.assistant.evidence import Fact
from case_manager.assistant.masking import Masker
from case_manager.assistant.tasks import Task

MAX_ATTEMPTS = 2


class Stopped(Exception):
    """Someone pressed stop."""


@dataclass
class Draft:
    answer: dict | None                                  # None when no attempt passed
    attempts: int = 0
    rejections: list[str] = field(default_factory=list)


class State(TypedDict):
    task: Task
    facts: list[Fact]
    masker: Masker
    ledger: llm.Ledger
    run_id: str | None
    stopped: Callable[[], bool]
    answer: dict | None
    attempts: int
    problems: list[str]
    rejections: list[str]


def _write(state: State) -> dict:
    if state["stopped"]():
        raise Stopped
    content = state["task"].content
    if state["problems"]:
        content += ("\n\nCâu trả lời trước của bạn bị từ chối vì:\n"
                    + "\n".join(f"- {problem}" for problem in state["problems"])
                    + "\nViết lại toàn bộ và sửa các lỗi này.")
    answer = llm.complete(state["task"].system, content, state["task"].schema, state["masker"],
                          state["ledger"], state["run_id"])
    return {"answer": answer, "attempts": state["attempts"] + 1}


def _check(state: State) -> dict:
    task, masker = state["task"], state["masker"]
    tokens = set(checks.TOKEN.findall(task.content))
    problems = checks.problems_in(map(checks.clean, task.texts(state["answer"])),
                                  state["facts"], tokens)
    problems += task.check(state["answer"])
    # The model repeats typed text now and then; it must come back as masked as it left.
    return {"problems": problems,
            "rejections": state["rejections"] + [masker.mask(p) for p in problems]}


def _next(state: State) -> str:
    return "write" if state["problems"] and state["attempts"] < MAX_ATTEMPTS else END


@lru_cache(maxsize=1)
def _graph():
    graph = StateGraph(State)
    graph.add_node("write", _write)
    graph.add_node("check", _check)
    graph.add_edge(START, "write")
    graph.add_edge("write", "check")
    graph.add_conditional_edges("check", _next, ["write", END])
    return graph.compile()


def run(task: Task, facts: list[Fact], masker: Masker, ledger: llm.Ledger,
        run_id: str | None = None, stopped: Callable[[], bool] = lambda: False) -> Draft:
    final = _graph().invoke({
        "task": task, "facts": facts, "masker": masker, "ledger": ledger, "run_id": run_id,
        "stopped": stopped, "answer": None, "attempts": 0, "problems": [], "rejections": []})
    accepted = None if final["problems"] else final["answer"]
    return Draft(accepted, final["attempts"], final["rejections"])
