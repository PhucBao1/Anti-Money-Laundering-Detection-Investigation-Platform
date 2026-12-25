"""The only place that talks to a language model.

Every request is checked for customer data, booked against the day's budget, then sent. Works with
OpenAI and with any server that speaks the same protocol, such as vLLM or Ollama.
"""
from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Protocol

from prometheus_client import Counter, Histogram

from case_manager.assistant.masking import Leak, Masker
from case_manager.store import connect

logger = logging.getLogger(__name__)

BASE_URL = os.getenv("LLM_BASE_URL") or "https://api.openai.com/v1"
MODEL = os.getenv("LLM_MODEL") or "gpt-6-luna"
EMBED_MODEL = os.getenv("LLM_EMBED_MODEL") or "text-embedding-3-small"
EMBED_DIM = 1024
# Set empty for a server that does not know the parameter.
REASONING_EFFORT = os.getenv("LLM_REASONING_EFFORT", "medium")
TIMEOUT = float(os.getenv("LLM_TIMEOUT_SECONDS", "90"))
MAX_OUTPUT_TOKENS = 6000                 # includes the model's reasoning
DAILY_BUDGET_USD = float(os.getenv("LLM_DAILY_BUDGET_USD", "1"))
HOSTED = "api.openai.com" in BASE_URL

# USD per million tokens: input, cached input, output. Checked 2026-12-25.
PRICES = {"gpt-6-luna": (0.10, 0.01, 0.50), "text-embedding-3-small": (0.02, 0.02, 0.0)}

CALLS = Counter("llm_calls_total", "Model calls", ["outcome"])
TOKENS = Counter("llm_tokens_total", "Tokens", ["direction"])
SPENT = Counter("llm_spent_usd_total", "Money spent on model calls")
LATENCY = Histogram("llm_latency_seconds", "Model latency", buckets=(1, 2, 5, 10, 30, 60, 120))


class Unavailable(RuntimeError):
    """No answer: the provider is down, refused, or sent something unreadable."""


class OverBudget(Unavailable):
    """Today's money is spent. Calls work again tomorrow."""


@dataclass
class Usage:
    input: int = 0
    cached: int = 0
    output: int = 0
    seconds: float = 0.0


class Ledger(Protocol):
    def reserve(self, model: str, usd: float, run_id: str | None) -> int: ...
    def settle(self, call_id: int, usd: float, usage: Usage) -> None: ...


class PostgresLedger:
    """Books the worst case before the call and the real cost after it.

    A call that never reports back keeps its worst case, so a crash cannot hide spending.
    """

    _LOCK = 7_240_003

    def reserve(self, model: str, usd: float, run_id: str | None) -> int:
        with connect() as conn, conn.cursor() as cur:
            # Two workers must not both see the last cent.
            cur.execute("SELECT pg_advisory_xact_lock(%s)", (self._LOCK,))
            cur.execute("SELECT COALESCE(sum(usd), 0) FROM assistant_calls"
                        " WHERE at >= date_trunc('day', NOW())")
            spent = float(cur.fetchone()[0])
            if spent + usd > DAILY_BUDGET_USD:
                raise OverBudget(f"spent {spent:.4f} of {DAILY_BUDGET_USD} USD today")
            cur.execute("INSERT INTO assistant_calls (run_id, model, usd) VALUES (%s, %s, %s)"
                        " RETURNING call_id", (run_id, model, usd))
            return cur.fetchone()[0]

    def settle(self, call_id: int, usd: float, usage: Usage) -> None:
        with connect() as conn, conn.cursor() as cur:
            cur.execute("UPDATE assistant_calls SET usd = %s, settled = TRUE, input_tokens = %s,"
                        " cached_tokens = %s, output_tokens = %s, seconds = %s WHERE call_id = %s",
                        (usd, usage.input, usage.cached, usage.output, usage.seconds, call_id))


@dataclass
class MemoryLedger:
    """For the evaluation, which runs without a database."""

    budget: float
    calls: list[float] = field(default_factory=list)

    def reserve(self, model: str, usd: float, run_id: str | None) -> int:
        if sum(self.calls) + usd > self.budget:
            raise OverBudget(f"spent {sum(self.calls):.4f} of {self.budget} USD")
        self.calls.append(usd)
        return len(self.calls) - 1

    def settle(self, call_id: int, usd: float, usage: Usage) -> None:
        self.calls[call_id] = usd


def enabled() -> bool:
    return (os.getenv("LLM_ENABLED", "false").lower() == "true"
            and (not HOSTED or bool(os.getenv("LLM_API_KEY"))))


def cost(model: str, usage: Usage) -> float:
    if model not in PRICES:
        if HOSTED:
            raise Unavailable(f"no price known for {model}; add it to PRICES")
        return 0.0
    fresh, cached, output = PRICES[model]
    return ((usage.input - usage.cached) * fresh + usage.cached * cached
            + usage.output * output) / 1_000_000


@lru_cache(maxsize=1)
def _client():
    from openai import OpenAI

    # Self-hosted servers ignore the key but the SDK insists on one.
    return OpenAI(base_url=BASE_URL, api_key=os.getenv("LLM_API_KEY") or "not-needed",
                  timeout=TIMEOUT, max_retries=2)


def _worst_case(texts: list[str], output: int) -> Usage:
    # A token is at least one byte, and Vietnamese runs close to two.
    return Usage(input=sum(len(text.encode()) for text in texts) // 2, output=output)


def _send(model: str, masker: Masker, texts: list[str], output: int, ledger: Ledger,
          run_id: str | None, request):
    """Check, book, call, settle. `request` makes the actual call."""
    for text in texts:
        try:
            masker.check(text)
        except Leak:
            CALLS.labels(outcome="blocked").inc()
            raise
    call_id = ledger.reserve(model, cost(model, _worst_case(texts, output)), run_id)
    started = time.monotonic()
    try:
        response = request()
    except Exception as exc:
        CALLS.labels(outcome="error").inc()
        # The message can quote the request, so only its type is logged.
        raise Unavailable(type(exc).__name__) from None
    seconds = time.monotonic() - started
    details = getattr(response.usage, "prompt_tokens_details", None)
    usage = Usage(input=response.usage.prompt_tokens,
                  cached=getattr(details, "cached_tokens", 0) or 0,
                  output=getattr(response.usage, "completion_tokens", 0) or 0, seconds=seconds)
    spent = cost(model, usage)
    ledger.settle(call_id, spent, usage)
    LATENCY.observe(seconds)
    SPENT.inc(spent)
    TOKENS.labels(direction="in").inc(usage.input)
    TOKENS.labels(direction="out").inc(usage.output)
    return response


def complete(system: str, content: str, schema: dict, masker: Masker, ledger: Ledger,
             run_id: str | None = None) -> dict:
    """Return the model's answer to masked `content`, in the shape `schema` describes."""
    options = {"reasoning_effort": REASONING_EFFORT} if REASONING_EFFORT else {}
    if HOSTED:
        options["store"] = False
    response = _send(MODEL, masker, [system, content], MAX_OUTPUT_TOKENS, ledger, run_id,
                     lambda: _client().chat.completions.create(
                         model=MODEL, max_completion_tokens=MAX_OUTPUT_TOKENS,
                         messages=[{"role": "system", "content": system},
                                   {"role": "user", "content": content}],
                         response_format={"type": "json_schema", "json_schema": {
                             "name": "answer", "strict": True, "schema": schema}},
                         **options))
    choice = response.choices[0]
    try:
        if choice.finish_reason != "stop":
            raise ValueError(choice.finish_reason)
        answer = json.loads(choice.message.content)
    except (TypeError, ValueError) as exc:
        CALLS.labels(outcome="malformed").inc()
        raise Unavailable("unreadable answer") from exc
    CALLS.labels(outcome="ok").inc()
    return answer


def embed(texts: list[str], masker: Masker, ledger: Ledger,
          run_id: str | None = None) -> list[list[float]]:
    options = {"dimensions": EMBED_DIM} if HOSTED else {}
    response = _send(EMBED_MODEL, masker, texts, 0, ledger, run_id,
                     lambda: _client().embeddings.create(model=EMBED_MODEL, input=texts, **options))
    return [item.embedding for item in response.data]
