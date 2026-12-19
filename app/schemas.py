"""Request and response models."""
import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator

MAX_AMOUNT = 100_000_000_00  # 10 crore in minor units; guards against absurd inputs
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _normalise_email(value: str) -> str:
    value = value.strip().lower()
    if not _EMAIL_RE.match(value):
        raise ValueError("Enter a valid email address")
    return value


class RegisterIn(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(min_length=8, max_length=128)

    _check_email = field_validator("email")(_normalise_email)


class LoginIn(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def _lower(cls, value: str) -> str:
        return value.strip().lower()


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    email: str
    role: str


class TokenOut(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"


class WalletOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    currency: str
    balance: int = Field(description="Balance in minor units (e.g. paise)")


class MoneyIn(BaseModel):
    amount: StrictInt = Field(gt=0, le=MAX_AMOUNT, description="Amount in minor units")
    description: str = Field(default="", max_length=140)


class TransferIn(MoneyIn):
    to_email: str = Field(max_length=254)

    _check_email = field_validator("to_email")(_normalise_email)


class ReverseIn(BaseModel):
    reason: str = Field(default="", max_length=140)


class EntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    account_id: int
    amount: int


class TransactionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    kind: str
    amount: int
    currency: str
    description: str
    reverses_id: str | None
    created_at: datetime
    entries: list[EntryOut]


class StatementLine(BaseModel):
    transaction_id: str
    kind: str
    amount: int = Field(description="Signed from your wallet's point of view")
    description: str
    created_at: datetime


class ReconciliationReport(BaseModel):
    balanced: bool
    total_of_all_balances: int
    total_of_all_entries: int
    accounts_with_mismatched_balance: list[int]
    unbalanced_transactions: list[str]
