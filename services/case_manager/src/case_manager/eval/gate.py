"""
A prompt (or model) must EARN its way into production — same gate shape as the model's.

This platform already refuses a LightGBM that does not beat the incumbent (ml/gates/promotion_gate.py)
and a blend that does not beat its best member (ml/gates/blend_gate.py). A prompt change is a model
change: it alters what the system writes into regulatory files. It gets the same treatment.

    run the candidate prompt/model over the frozen golden set
    score each write-up — mostly deterministically (see eval/scorer.py)
    a candidate that produces MORE factual failures than the incumbent is rejected

WHY A GATE AND NOT A DASHBOARD
------------------------------
A dashboard tells you the quality dropped after you shipped. A gate stops you shipping it. The
failures this catches — an invented account, a buried ring, a SAR filed on a supplier — are the
ones that are expensive precisely because they are plausible: nobody notices them in review, which
is exactly why a human looking at a dashboard would not either.

    python services/case_manager/src/case_manager/eval/gate.py                      # score the current prompt
    python services/case_manager/src/case_manager/eval/gate.py --against baseline.json   # gate a change against a saved baseline
"""
from __future__ import annotations

import argparse
import json

from case_manager.eval import golden, scorer


def run(model_fn) -> dict:
    """
    Score `model_fn` over the golden set. `model_fn(system, pack) -> answer_dict` — injected so the
    real LLM, a stub, or a candidate prompt can all be graded through one path.
    """
    from case_manager.llm import SYSTEM

    results = []
    for case_id, pack in golden.GOLDEN:
        try:
            answer = model_fn(SYSTEM, pack)
            s = scorer.score(answer, pack)
            results.append({"case": case_id, "passed": s.passed, "reasons": s.reasons,
                            "action": answer.get("recommended_action"),
                            "typology": answer.get("typology")})
        except Exception as exc:
            # A crash IS a failure — a prompt that makes the model return unparseable output is a
            # prompt that produces no write-up in production either.
            results.append({"case": case_id, "passed": False,
                            "reasons": [f"error: {type(exc).__name__}: {exc}"]})

    passed = sum(r["passed"] for r in results)
    return {"passed": passed, "total": len(results), "results": results}


def judge(candidate: dict, baseline: dict | None) -> bool:
    """True if the candidate should ship."""
    print(f"\n  golden set: {candidate['passed']}/{candidate['total']} write-ups clean\n")
    for r in candidate["results"]:
        mark = "ok  " if r["passed"] else "FAIL"
        print(f"    [{mark}] {r['case']:<16} {r.get('typology','')!s:<16} {r.get('action','')!s}")
        for reason in r["reasons"]:
            print(f"           - {reason}")

    if baseline is None:
        # No incumbent to compare against: the bar is that EVERY golden case passes. A first prompt
        # that cannot write up four unambiguous cases correctly does not go to production.
        ok = candidate["passed"] == candidate["total"]
        print(f"\n  no baseline; requiring a clean sweep: "
              f"{'PASS' if ok else 'FAIL'}")
        return ok

    if candidate["passed"] >= baseline["passed"]:
        print(f"\n  PROMOTE: {candidate['passed']} >= incumbent's {baseline['passed']} clean.")
        return True

    print(f"\n  REJECTED: {candidate['passed']} clean vs the incumbent's {baseline['passed']}. "
          f"A prompt that writes MORE flawed compliance narratives does not ship.")
    return False


def main() -> None:
    ap = argparse.ArgumentParser(description="Gate an LLM prompt/model against the golden set")
    ap.add_argument("--against", default=None, help="a saved baseline eval JSON to beat")
    ap.add_argument("--save", default=None, help="write this run's result as the new baseline")
    args = ap.parse_args()

    # The real draft path is agent.run_specialists() — three specialist calls (narrative ->
    # compliance -> recommendation), not the single llm.SYSTEM prompt this gate used before that
    # split. Gating the old single-prompt path here would mean CI keeps a prompt green that
    # production no longer runs — exercise the actual supervisor instead, so a regression in any
    # of the three specialists is exactly what fails this gate.
    from case_manager.agent import run_specialists

    result = run(lambda system, pack: run_specialists(pack))

    baseline = json.load(open(args.against)) if args.against else None
    promote = judge(result, baseline)

    if args.save:
        json.dump(result, open(args.save, "w"), indent=2)
        print(f"  saved baseline to {args.save}")

    raise SystemExit(0 if promote else 1)


if __name__ == "__main__":
    main()
