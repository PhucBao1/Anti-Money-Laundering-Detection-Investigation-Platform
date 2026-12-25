"""What code checks in every answer. The model is told what was wrong and gets one more try."""
from __future__ import annotations

import re
from collections.abc import Iterable

from case_manager.assistant.evidence import Fact
from case_manager.assistant.masking import TOKEN

REFERENCE = re.compile(r"\{([ED]\d+)\.(\w+)\}")
# A fact's number in brackets, as people cite: "(E3)" or "[E3, E4]".
CITATION = re.compile(r"\s*[(\[]\s*[ED]\d+(?:\s*[,;]\s*[ED]\d+)*\s*[)\]]")
FACT_ID = re.compile(r"\b[ED]\d+\b")
AMOUNT_WORDS = re.compile(r"\b(?:chục|trăm|nghìn|ngàn|vạn|triệu|t[ỷỉ](?!\s+(?:giá|lệ|trọng|suất)))\b", re.IGNORECASE)
VIETNAMESE = re.compile(r"[ăâđêôơưàáạảãèéẹẻẽìíịỉĩòóọỏõùúụủũỳýỵỷỹ]", re.IGNORECASE)
# Things the assistant cannot do or decide, written as if done.
OVERREACH = re.compile(
    r"\b(?:tôi|hệ thống|đã)\s+(?:quyết định|phong tỏa|khóa tài khoản|đóng vụ|gửi báo cáo|báo công an)"
    r"|\bchắc chắn (?:là )?(?:rửa tiền|phạm tội|tội phạm)\b", re.IGNORECASE)


def clean(text: str) -> str:
    """Drop citations in brackets: the evidence is listed next to the sentence anyway."""
    return CITATION.sub("", text).strip()


def problems_in(texts: Iterable[str], facts: list[Fact], tokens: set[str]) -> list[str]:
    """Return what is wrong with the wording, empty when nothing is."""
    by_id = {fact.id: fact for fact in facts}
    found = []
    for text in texts:
        for fact_id, name in REFERENCE.findall(text):
            if fact_id not in by_id or name not in by_id[fact_id].values:
                found.append(f"{{{fact_id}.{name}}} không có trong bằng chứng")
        unknown = set(TOKEN.findall(text)) - tokens
        if unknown:
            found.append(f"{', '.join(sorted(unknown))} không có trong bằng chứng")
        plain = TOKEN.sub(" ", REFERENCE.sub(" ", text))
        if FACT_ID.search(plain):
            found.append("không viết mã bằng chứng trong câu; ghi nó vào danh sách bằng chứng")
            plain = FACT_ID.sub(" ", plain)
        if re.search(r"\d", plain) or AMOUNT_WORDS.search(plain):
            found.append("không tự viết con số; dùng tham chiếu như {E1.so_tien}: "
                         + repr(text[:120]))
        if re.search(r"[{}]", REFERENCE.sub("", text)):
            found.append(f"tham chiếu viết sai: {text[:120]!r}")
        if OVERREACH.search(text):
            found.append(f"không nói như đã quyết định thay người: {text[:120]!r}")
        if len(text) > 25 and not VIETNAMESE.search(text):
            found.append("phải viết bằng tiếng Việt")
    return list(dict.fromkeys(found))


def strength(facts: list[Fact]) -> str:
    """How much, besides the model's score, points at the case.

    `weak` covers money going back and forth between two accounts: nearly all of the 26 thousand
    such pairs in the data are ordinary trade.
    """
    if any(fact.kind == "ring" and int(fact.values["so_buoc"]) > 2 for fact in facts):
        return "strong"
    return "some" if any(fact.typology and fact.kind != "ring" for fact in facts) else "weak"


def patterns(facts: list[Fact]) -> list[str]:
    """The patterns the evidence shows. Naming any other would be a guess."""
    shown = sorted({fact.typology for fact in facts if fact.typology})
    # A ring is there or it is not; nothing about it is unclear.
    return shown if "CYCLE" in shown else [*shown, "UNCLEAR"]


def suggestions(facts: list[Fact]) -> list[str]:
    """What may be suggested. The model picks; it cannot step outside these."""
    options = ["look_further"]
    if strength(facts) != "weak":
        options.insert(0, "report")
    # "They always deal with these people" is no reason when they had never met.
    elif not any(fact.kind == "first_dealing" for fact in facts):
        options.append("close")
    return options
