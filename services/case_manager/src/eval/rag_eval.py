"""Evaluate the case Q&A prompt (qa.py) on the frozen RAG golden set.

Every case must pass the deterministic checks and reach the DeepEval thresholds.
Needs a model server at LLM_BASE_URL, but no Postgres or pgvector.
Run: python -m services.case_manager.src.eval.rag_eval
"""
from __future__ import annotations

import argparse
import json
import os

from deepeval.metrics import AnswerRelevancyMetric, ContextualRelevancyMetric, FaithfulnessMetric
from deepeval.models.base_model import DeepEvalBaseLLM
from deepeval.test_case import LLMTestCase

from services.case_manager.src import guardrails
from services.case_manager.src.eval.rag_golden import RAG_GOLDEN, expected


class LocalJudge(DeepEvalBaseLLM):
    """Use the self-hosted model as the DeepEval judge, so evidence stays in our network."""

    def __init__(self, model_name: str | None = None):
        self._model_name = model_name or os.getenv("LLM_MODEL", "qwen2.5:7b-instruct-q4_K_M")
        super().__init__(model=self._model_name)

    def load_model(self):
        from services.case_manager.src.llm import _client
        return _client()

    def generate(self, prompt: str) -> str:
        response = self.model.chat.completions.create(
            model=self._model_name,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.0,
        )
        return response.choices[0].message.content or ""

    async def a_generate(self, prompt: str) -> str:
        return self.generate(prompt)

    def get_model_name(self) -> str:
        return self._model_name


def _ask(question: str, pack: dict) -> dict:
    """Call the model as qa.ask() does on its first attempt, but with a frozen evidence pack."""
    from services.case_manager.src.llm import complete_with
    from services.case_manager.src.qa import SYSTEM

    user_content = (
        json.dumps({"evidence": pack, "question": question}, default=str)
        + "\n\nAnswer in Vietnamese. \"answer\" must be Vietnamese prose, not English.")
    return complete_with(SYSTEM, user_content)


def run(judge: DeepEvalBaseLLM | None = None) -> dict:
    """Score every RAG_GOLDEN case and return the results."""
    judge = judge or LocalJudge()
    metrics = {
        "faithfulness": FaithfulnessMetric(threshold=0.7, model=judge, include_reason=True),
        "answer_relevancy": AnswerRelevancyMetric(threshold=0.7, model=judge, include_reason=True),
        "context_relevancy": ContextualRelevancyMetric(threshold=0.5, model=judge, include_reason=True),
    }

    results = []
    for case_id, question, pack in RAG_GOLDEN:
        exp = expected(case_id)
        retrieval_context = [i["indicator"] for i in pack.get("red_flag_indicators", [])]

        try:
            answer = _ask(question, pack)
        except Exception as exc:
            results.append({"case": case_id, "passed": False,
                            "reasons": [f"error: {type(exc).__name__}: {exc}"]})
            continue

        prose = str(answer.get("answer", ""))
        reasons: list[str] = []

        # The same checks qa.py runs on live answers.
        invented = guardrails.assert_grounded(prose, pack)
        if invented:
            reasons.append(f"invented accounts: {invented}")

        fabricated = guardrails.assert_citations_grounded(answer, exp.get("allowed_sources", set()))
        if fabricated:
            reasons.append(f"invented citations: {fabricated}")
        if exp.get("citations_must_be_empty") and answer.get("citations"):
            reasons.append(f"citations must be empty for this case, got: {answer['citations']}")

        if exp.get("must_mention_any") and not any(a in prose for a in exp["must_mention_any"]):
            reasons.append("answer does not mention any of the expected accounts")
        if exp.get("must_decline") and "không" not in prose.lower() and "not" not in prose.lower():
            reasons.append("question asks for evidence the pack doesn't have; "
                           "answer does not read as a decline")

        deterministic_pass = not reasons

        metric_scores: dict[str, float | None] = {}
        if retrieval_context and not exp.get("must_decline"):
            test_case = LLMTestCase(input=question, actual_output=prose,
                                    retrieval_context=retrieval_context)
            for name, metric in metrics.items():
                try:
                    metric.measure(test_case)
                    metric_scores[name] = round(metric.score, 3)
                    if metric.score < metric.threshold:
                        reasons.append(f"{name}={metric.score:.2f} below threshold "
                                       f"{metric.threshold} ({metric.reason})")
                except Exception as exc:
                    metric_scores[name] = None
                    reasons.append(f"{name} metric errored: {exc}")

        results.append({"case": case_id, "passed": deterministic_pass and not reasons,
                        "reasons": reasons, "metrics": metric_scores, "answer": prose[:200]})

    passed = sum(r["passed"] for r in results)
    return {"passed": passed, "total": len(results), "results": results}


def judge_report(result: dict) -> bool:
    print(f"\n  RAG golden set: {result['passed']}/{result['total']} answers clean\n")
    for r in result["results"]:
        mark = "ok  " if r["passed"] else "FAIL"
        metrics = r.get("metrics", {})
        metric_str = " ".join(f"{k}={v}" for k, v in metrics.items()) if metrics else "(no retrieval context)"
        print(f"    [{mark}] {r['case']:<26} {metric_str}")
        for reason in r["reasons"]:
            print(f"           - {reason}")

    ok = result["passed"] == result["total"]
    print(f"\n  {'PASS' if ok else 'FAIL'}: requiring a clean sweep over the RAG golden set.")
    return ok


def main() -> None:
    ap = argparse.ArgumentParser(description="Gate the RAG compliance assistant against its golden set")
    ap.add_argument("--save", default=None, help="write this run's result as JSON")
    args = ap.parse_args()

    result = run()
    ok = judge_report(result)

    if args.save:
        json.dump(result, open(args.save, "w"), indent=2)
        print(f"  saved to {args.save}")

    raise SystemExit(0 if ok else 1)


if __name__ == "__main__":
    main()
