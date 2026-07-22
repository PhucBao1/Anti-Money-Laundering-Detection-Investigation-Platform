from pydantic import BaseModel, Field


class TransactionRequest(BaseModel):

    transaction_id: str

    sender_account: str

    receiver_account: str

    amount_ngn: float = Field(gt=0)

    merchant_category: str