"""Swap customer data for tokens before a text leaves the bank, and back afterwards."""
from __future__ import annotations

import re

from case_manager.parties import canonical

ACCOUNT = re.compile(r"\b\d{1,7}_\w{4,}\b")
RECORD = re.compile(r"\b(?:case|alert|req|run)_[0-9a-f]{6,}\b", re.IGNORECASE)
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
# Phone numbers, identity papers, card numbers. Digits may be spaced out to get past a filter.
LONG_NUMBER = re.compile(r"\+?\d(?:[ .\-]?\d){8,}")
# The dataset's account numbers: nine characters of hex starting with 8, never a plain word.
BARE_ACCOUNT = re.compile(r"\b(?=[0-9A-F]*\d)8[0-9A-F]{8}\b", re.IGNORECASE)
TOKEN = re.compile(r"\b(?:TK|KH|SO|EMAIL|MA)_\d+\b")


class Leak(RuntimeError):
    """The text still holds something that identifies a customer. It must not be sent."""


class Masker:
    """The tokens of one run. The same thing always gets the same token."""

    def __init__(self) -> None:
        self._token: dict[str, str] = {}     # lower case, so writing it differently changes nothing
        self._real: dict[str, str] = {}
        self._counts: dict[str, int] = {}

    def account(self, node: str) -> str:
        """`TK_n`. With or without the bank's leading zeros it is the same account."""
        token = self._add("TK", node, canonical(node), node)
        number = canonical(node).split("_", 1)[-1]
        # Free text may name the account without its bank.
        if len(number) >= 6:
            self._token.setdefault(number.lower(), token)
        return token

    def customer(self, party_id: str, name: str | None) -> str:
        return self._add("KH", name or party_id, *filter(None, (party_id, name)))

    def _add(self, kind: str, real: str, *spellings: str) -> str:
        known = next((self._token[s.lower()] for s in spellings if s.lower() in self._token), None)
        if known is None:
            self._counts[kind] = self._counts.get(kind, 0) + 1
            known = f"{kind}_{self._counts[kind]}"
            self._real[known] = real
        for spelling in spellings:
            self._token[spelling.lower()] = known
        return known

    def mask(self, text: str) -> str:
        """For text the platform wrote, where long numbers are amounts."""
        text = ACCOUNT.sub(lambda m: self.account(m[0]), text)
        text = RECORD.sub(lambda m: self._add("MA", m[0], m[0]), text)
        known = sorted((real for real in self._token if len(real) >= 4), key=len, reverse=True)
        if known:
            pattern = r"(?<!\w)(?:" + "|".join(map(re.escape, known)) + r")(?!\w)"
            text = re.sub(pattern, lambda m: self._token[m[0].lower()], text, flags=re.IGNORECASE)
        return text

    def mask_free_text(self, text: str) -> str:
        """For text a person typed: any long number may identify someone."""
        text = self.mask(text)
        text = EMAIL.sub(lambda m: self._add("EMAIL", m[0], m[0]), text)
        text = BARE_ACCOUNT.sub(lambda m: self._add("SO", m[0], m[0]), text)
        return LONG_NUMBER.sub(lambda m: self._add("SO", m[0], m[0]), text)

    def check(self, text: str) -> None:
        """Raise `Leak` if anything recognisable is left. Last thing before sending."""
        for pattern in (ACCOUNT, RECORD, EMAIL, BARE_ACCOUNT):
            if pattern.search(text):
                raise Leak(f"found something matching {pattern.pattern!r}")
        lowered = text.lower()
        for real, token in self._token.items():
            if len(real) >= 4 and re.search(rf"(?<!\w){re.escape(real)}(?!\w)", lowered):
                raise Leak(f"the original of {token} is still there")

    def real(self, token: str) -> str | None:
        return self._real.get(token)

    def unmask(self, text: str) -> str:
        return TOKEN.sub(lambda m: self._real.get(m[0], m[0]), text)
