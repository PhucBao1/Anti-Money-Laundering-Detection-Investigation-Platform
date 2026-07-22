"""
Free-form Q&A over one case — an analyst types a question, gets an answer grounded ONLY in the
case's evidence pack.

A DIFFERENT capability from agent.py's investigate(): that produces one fixed structured write-up
per case, automatically, the moment a REVIEW/BLOCK decision arrives — no one asks for it. This
answers whatever an analyst actually types, on demand, over the SAME evidence and the SAME
grounding guardrail, because "why was this flagged" deserves the same anti-hallucination guarantee
as the write-up that already exists.
"""
from __future__ import annotations

import json
import logging
import re

from libs.schemas.pydantic_models.case import Case
from services.case_manager.src import guardrails, llm, regulatory
from services.case_manager.src.narrative import evidence_pack

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 2  # same shape as agent.py's MAX_DRAFTS: one correction, then a refusal

_VIETNAMESE_DIACRITICS = re.compile(
    "[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡ"
    "ùúụủũưừứựửữỳýỵỷỹđ]", re.IGNORECASE)


def _looks_vietnamese(text: str) -> bool:
    return len(text) < 20 or bool(_VIETNAMESE_DIACRITICS.search(text))

SYSTEM = """You are an AML analyst answering a colleague's question about ONE flagged case.

You are given an EVIDENCE PACK for this case only, and a QUESTION.

RULES.

1. Every account id, amount, count and date you write MUST appear in the evidence pack. If it is
   not there, you do not know it. Do not estimate, round, or infer a new figure. An account id you
   invent, in an answer read by a compliance analyst, is as damaging as one invented in the case
   file itself.

2. If the evidence does not answer the question, say so in the answer — "the evidence pack does
   not show X" is a complete and useful answer. Do not fill the gap with something plausible.

3. You are NOT deciding anything, and this is NOT the case's official write-up — that already
   exists separately if one was generated. You are answering ONE question about the evidence.

4. You may cite a RED FLAG INDICATOR — but ONLY one that is in the evidence pack's
   "red_flag_indicators", by its exact `source` string. If that section is absent or empty,
   `citations` MUST be `[]`. A citation is not a label you attach and move on — if the question
   asks WHY something is serious or which regulation applies, the answer's PROSE must state, in
   your own words, what the cited indicator's GENERAL RULE OR PATTERN is, and why that pattern
   matches this case's facts. Naming the source without saying what it says is as useless to the
   analyst as no citation at all.

   An indicator's text sometimes embeds its OWN illustrative case study (a named country, a
   specific incident, exact counts like "transferred 55 times through 48 accounts"). That example
   belongs to a DIFFERENT transaction, not this one — restating its specific numbers as if they
   describe the case you are answering about is exactly the kind of invented fact rule 1 forbids,
   even though the number appeared in a document you were given. Describe the general pattern the
   indicator states, never the illustrative example's own figures.

5. Answer in Vietnamese — the analyst asking is a Vietnamese speaker. Do not translate a `source`
   string.

Return JSON only, no prose around it, in exactly the shape shown below. Two examples — your
values will always differ, these are for shape and style only.

No indicator available:
{"answer": "Tài khoản 0121523_80D1BD2F0 đã trả cho 47 người nhận khác nhau trong vòng một giờ,
kích hoạt rule FAN-OUT — đây là lý do risk percentile ở mức 99.7%.", "citations": []}
(No RED FLAG INDICATORS section was given for this case — that is why `citations` is `[]`, even
for a clear finding.)

Indicator available and the question asks for the regulatory basis:
{"answer": "Tài khoản này chuyển tiền ra ngay trong vòng một giờ sau khi nhận, qua nhiều tài
khoản và ngân hàng khác nhau — đúng mẫu hình FinCEN mô tả là chuỗi giao dịch phức tạp thể hiện
hành vi layering qua nhiều tài khoản, ngân hàng, bên liên quan, cùng với việc giao dịch dồn dập
trong thời gian ngắn, nên bị đánh dấu nghiêm trọng theo quy định AML.",
"citations": ["FinCEN SAR Narrative Guidance (2003)"]}
(The indicator's OWN content is paraphrased into the answer, not just cited by name — that is
what makes the citation mean something to the analyst reading it.)

`citations` is populated ONLY when a "red_flag_indicators" section is actually present in the
evidence pack, and even then contains ONLY sources from that section."""


def ask(case: Case, question: str) -> dict:
    """
    One question, one grounded answer — or a refusal, never an invention.

    MAX_ATTEMPTS=2, same reasoning as investigate(): a model that names an invented account gets
    ONE correction naming exactly what it invented; a second failure ships a refusal instead of a
    third guess.
    """
    pack = evidence_pack(case)

    try:
        indicators = regulatory.relevant_indicators(pack, limit=3)
    except Exception:
        indicators = []
        logger.warning("regulatory lookup unavailable for %s; answering without it",
                       case.case_id, exc_info=True)
    if indicators:
        pack["red_flag_indicators"] = [
            {"source": i["source"], "pages": i["pages"], "indicator": i["text"][:240]}
            for i in indicators]

    failures: list[str] = []
    for _ in range(MAX_ATTEMPTS):
        user_content = (
            json.dumps({"evidence": pack, "question": question}, default=str)
            + "\n\nAnswer in Vietnamese. \"answer\" must be Vietnamese prose, not English.")
        if failures:
            user_content += (
                "\n\nYOUR PREVIOUS ANSWER WAS REJECTED:\n"
                + "\n".join(f"- {f}" for f in failures)
                + "\nEvery account id, amount and date you write must appear in the evidence above.")

        try:
            answer = llm.complete_with(SYSTEM, user_content)
        except Exception:
            logger.warning("qa call failed for %s", case.case_id, exc_info=True)
            failures.append("the model server did not respond")
            continue

        if not _looks_vietnamese(str(answer.get("answer", ""))):
            failures.append("your answer was in English; \"answer\" must be Vietnamese prose")
            continue

        invented = guardrails.assert_grounded(str(answer.get("answer", "")), pack)
        if invented:
            failures.append(f"you named {invented}, which is not in the evidence for this case")
            continue

        allowed = {i["source"] for i in pack.get("red_flag_indicators", [])}
        fabricated = guardrails.assert_citations_grounded(answer, allowed)
        if fabricated:
            failures.append(
                f"you cited {fabricated}, not in the evidence pack's red flag indicators")
            continue

        answer["grounded"] = True
        return answer

    return {
        "answer": "Không thể trả lời câu hỏi này dựa trên bằng chứng đã có — mô hình đã thử "
                   f"{MAX_ATTEMPTS} lần và không đưa ra câu trả lời có căn cứ.",
        "citations": [],
        "grounded": False,
    }
