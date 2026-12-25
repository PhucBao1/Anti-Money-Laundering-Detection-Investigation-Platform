"""Put the real figures and names back into an accepted answer, inside the bank."""
from __future__ import annotations

from case_manager.assistant import checks
from case_manager.assistant.evidence import Fact
from case_manager.assistant.masking import TOKEN, Masker


def segments(text: str, facts: list[Fact], masker: Masker) -> list[dict]:
    """Split into plain text and accounts, so the console can keep accounts masked on screen."""
    text = _with_figures(text, facts)
    parts, start = [], 0
    for match in TOKEN.finditer(text):
        real = masker.real(match[0])
        if real is None:
            continue
        parts.append({"text": text[start:match.start()], "account": None})
        parts.append({"text": real, "account": real if match[0].startswith("TK_") else None})
        start = match.end()
    parts.append({"text": text[start:], "account": None})
    return [part for part in parts if part["text"]]


def plain(text: str, facts: list[Fact], masker: Masker) -> str:
    """With full account numbers: a report needs them."""
    return "".join(part["text"] for part in segments(text, facts, masker))


def _with_figures(text: str, facts: list[Fact]) -> str:
    by_id = {fact.id: fact for fact in facts}
    return checks.REFERENCE.sub(lambda m: by_id[m[1]].values[m[2]], checks.clean(text))


def fact(item: Fact, facts: list[Fact], masker: Masker) -> dict:
    return {"id": item.id, "kind": item.kind, "segments": segments(item.filled(), [], masker),
            "alerts": item.alerts, "transactions": item.transactions, "untrusted": item.untrusted}


def brief(answer: dict, facts: list[Fact], masker: Masker) -> dict:
    def point(item: dict) -> dict:
        return {"segments": segments(item["text"], facts, masker), "evidence": item["evidence"]}

    return {"supporting": [point(item) for item in answer["supporting"]],
            "against": [point(item) for item in answer["against"]],
            "unknown": [{"segments": segments(item["text"], facts, masker),
                         "next_step": segments(item["next_step"], facts, masker)}
                        for item in answer["unknown"]],
            "pattern": answer["pattern"], "suggestion": answer["suggestion"],
            "reason": segments(answer["reason"], facts, masker)}


def question(answer: dict, facts: list[Fact], masker: Masker) -> dict:
    return {"answered": answer["answered"],
            "sentences": [{"segments": segments(s["text"], facts, masker),
                           "evidence": s["evidence"]} for s in answer["sentences"]]}


def report(answer: dict, facts: list[Fact], masker: Masker) -> dict:
    def text(sentences: list[dict]) -> str:
        return " ".join(plain(s["text"], facts, masker) for s in sentences)

    return {"description": text(answer["description"]), "grounds": text(answer["grounds"]),
            "crimes": sorted(set(answer["crimes"])),
            # Picked by code from the evidence, not by the model.
            "clauses": sorted({fact.basis for fact in facts if fact.basis}),
            "evidence": sorted({i for s in answer["description"] + answer["grounds"]
                                for i in s["evidence"]}, key=lambda i: (i[0], int(i[1:])))}
