from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field, field_validator

# The seven values actually present in the AML source (verified against the CSV —
# note Bitcoin, and note there is no "Debit Card"). Case-insensitive, normalised.
PAYMENT_FORMATS = {
    "ach", "bitcoin", "cash", "cheque", "credit card", "reinvestment", "wire",
}


def make_transaction_id(event_time: datetime, from_bank: str, from_account: str,
                        to_bank: str, to_account: str, amount_paid: float,
                        pay_currency: str) -> str:
    """
    Deterministic id for a source row (the AML CSV has no id column).

    Same row -> same id on every replay, so Kafka redelivery and Spark MERGE stay
    idempotent. Includes the amount and currency because one account pair can
    legitimately transact twice in the same minute (the source timestamps are
    minute-resolution).
    """
    payload = "|".join((
        event_time.isoformat(timespec="seconds"),
        from_bank, from_account, to_bank, to_account,
        f"{amount_paid:.2f}", pay_currency,
    ))
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()


class TransactionRequest(BaseModel):
    """One account-to-account transfer."""

    model_config = {"extra": "forbid"}

    # Optional on the wire: derived via `make_transaction_id` when absent.
    transaction_id: Optional[str] = Field(default=None, min_length=8, max_length=128)

    event_time: datetime = Field(default_factory=datetime.utcnow)

    # Node identity is (bank, account): account numbers repeat across banks, so
    # keying on the account alone silently merges distinct accounts.
    from_bank: str = Field(..., min_length=1, max_length=32)
    from_account: str = Field(..., min_length=1, max_length=64)
    to_bank: str = Field(..., min_length=1, max_length=32)
    to_account: str = Field(..., min_length=1, max_length=64)

    amount_paid: float = Field(..., gt=0, description="Debited from sender, in pay_currency")
    pay_currency: str = Field(..., min_length=1, max_length=32)

    amount_received: float = Field(..., gt=0, description="Credited to receiver, in recv_currency")
    recv_currency: str = Field(..., min_length=1, max_length=32)

    payment_format: str = Field(..., description="ACH / Wire / Cheque / ...")

    # Unknown during live ingestion; present when replaying labelled history.
    is_laundering: Optional[bool] = Field(default=None)

    @field_validator("payment_format")
    def validate_payment_format(cls, value: str) -> str:
        normalised = value.strip().lower()
        if normalised not in PAYMENT_FORMATS:
            raise ValueError(
                f"Unknown payment_format {value!r}; expected one of {sorted(PAYMENT_FORMATS)}"
            )
        return normalised

    @field_validator("pay_currency", "recv_currency")
    def normalise_currency(cls, value: str) -> str:
        return value.strip()

    def with_derived_id(self) -> "TransactionRequest":
        """Return a copy carrying a deterministic transaction_id when none was sent."""
        if self.transaction_id:
            return self
        return self.model_copy(update={"transaction_id": make_transaction_id(
            self.event_time, self.from_bank, self.from_account,
            self.to_bank, self.to_account, self.amount_paid, self.pay_currency)})

    @property
    def sender_node(self) -> str:
        """Graph node id of the sender — also the Kafka partition key."""
        return f"{self.from_bank}_{self.from_account}"

    @property
    def receiver_node(self) -> str:
        return f"{self.to_bank}_{self.to_account}"