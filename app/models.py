"""Database models.

Design in one paragraph: money is stored as integer minor units (paise/cents), never
floats. Every movement of money is a Transaction made of Entries. Entries are signed
amounts that must sum to zero within a transaction (double-entry bookkeeping). An
account's `balance` column is a cache of the sum of its entries, and the ledger is
the source of truth.
"""
import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base

WALLET = "wallet"
SYSTEM = "system"
SYSTEM_ACCOUNT_ID = 1


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(16), default="user")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Account(Base):
    __tablename__ = "accounts"
    __table_args__ = (
        CheckConstraint("kind IN ('wallet', 'system')", name="ck_account_kind"),
        # Database-level safety net: a wallet can never go negative, even if
        # application code has a bug. The system account may go negative because
        # it represents money issued into the platform.
        CheckConstraint("kind != 'wallet' OR balance >= 0", name="ck_wallet_non_negative"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), unique=True, nullable=True)
    kind: Mapped[str] = mapped_column(String(16))
    currency: Mapped[str] = mapped_column(String(3))
    balance: Mapped[int] = mapped_column(BigInteger, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Transaction(Base):
    __tablename__ = "transactions"
    __table_args__ = (
        # The same user cannot reuse an idempotency key for two different transactions.
        UniqueConstraint("created_by", "idempotency_key", name="uq_user_idempotency_key"),
        CheckConstraint("amount > 0", name="ck_transaction_amount_positive"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    kind: Mapped[str] = mapped_column(String(16))  # deposit | withdrawal | transfer | reversal
    amount: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(String(3))
    description: Mapped[str] = mapped_column(String(140), default="")
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    idempotency_key: Mapped[str] = mapped_column(String(128))
    request_hash: Mapped[str] = mapped_column(String(64))
    # A transaction can be reversed at most once (enforced by the unique constraint).
    reverses_id: Mapped[str | None] = mapped_column(
        ForeignKey("transactions.id"), unique=True, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    entries: Mapped[list["Entry"]] = relationship(
        back_populates="transaction", order_by="Entry.id"
    )


class Entry(Base):
    __tablename__ = "entries"
    __table_args__ = (CheckConstraint("amount != 0", name="ck_entry_non_zero"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    transaction_id: Mapped[str] = mapped_column(ForeignKey("transactions.id"), index=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"), index=True)
    amount: Mapped[int] = mapped_column(BigInteger)  # + credit, - debit
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    transaction: Mapped[Transaction] = relationship(back_populates="entries")
