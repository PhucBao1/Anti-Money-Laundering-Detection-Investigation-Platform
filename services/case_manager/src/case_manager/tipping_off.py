"""Block wording that would tell a branch, and through it the customer, about an AML case.

A word list, so it is a seat belt and not a judge: it cannot catch a careful paraphrase.
"""
from __future__ import annotations

import re
import unicodedata

# Matched without accents and case, on whole words.
FORBIDDEN = (
    "rua tien", "dang ngo", "kha nghi", "nghi ngo", "nghi van", "dieu tra", "vu an", "toi pham",
    "pham toi", "lua dao", "gian lan", "khung bo", "bat thuong", "canh bao", "giam sat",
    "phong chong", "co quan chuc nang", "cong an", "canh sat", "bao cao giao dich",
    "danh sach den", "aml", "str", "sar", "nhnn", "cuc phong",
    "money laundering", "launder", "laundering", "suspicious", "suspicion", "suspect",
    "investigation", "investigate", "investigating", "fraud", "crime", "criminal", "police",
    "terrorist", "watchlist", "alert", "red flag", "tip off",
)
CASE_ID = re.compile(r"\b(?:case|alert)_[0-9a-f]{6,}\b", re.IGNORECASE)


def _plain(text: str) -> str:
    text = text.replace("đ", "d").replace("Đ", "D")
    decomposed = unicodedata.normalize("NFKD", text)
    letters = "".join(c for c in decomposed if not unicodedata.combining(c))
    # Punctuation and invisible characters between words must not hide a phrase.
    return " ".join(re.findall(r"\w+", letters.casefold()))


def violations(text: str) -> list[str]:
    """Return the forbidden phrases and case ids in the text, empty when it is safe to send."""
    plain = f" {_plain(text)} "
    found = [phrase for phrase in FORBIDDEN if f" {phrase} " in plain]
    return found + CASE_ID.findall(text)
