"""Ledger business logic.

Every money movement goes through `_post`, which guarantees:
  * idempotency: replaying the same key returns the original result
  * atomicity: all entries and balance changes commit together or not at all
  * no overdrafts: balance changes are conditional updates done by the database
"""
import hashlib

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .config import settings
from .models import SYSTEM_ACCOUNT_ID, WALLET, Account, Entry, Transaction, User


class LedgerError(Exception):
    status_code = 400

    def __init__(self, detail: str):
        super().__init__(detail)
        self.detail = detail


class NotFound(LedgerError):
    status_code = 404


class Forbidden(LedgerError):
    status_code = 403


class InvalidRequest(LedgerError):
    status_code = 422


class Conflict(LedgerError):
    status_code = 409


class InsufficientFunds(Conflict):
    pass


# --------------------------------------------------------------------------- helpers
def _fingerprint(*parts: object) -> str:
    return hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()


def _find_by_key(db: Session, user_id: int, key: str) -> Transaction | None:
    return db.scalar(
        select(Transaction).where(
            Transaction.created_by == user_id, Transaction.idempotency_key == key
        )
    )


def _replay(existing: Transaction, fingerprint: str) -> tuple[Transaction, bool]:
    if existing.request_hash != fingerprint:
        raise InvalidRequest("Idempotency-Key was already used with a different request")
    return existing, True


def _wallet(db: Session, user_id: int) -> Account:
    wallet = db.scalar(select(Account).where(Account.owner_id == user_id, Account.kind == WALLET))
    if wallet is None:
        raise NotFound("Wallet not found")
    return wallet


def _apply(db: Session, tx: Transaction, deltas: list[tuple[int, int]]) -> None:
    """Write the entries and update cached balances.

    Accounts are touched in id order so concurrent transactions lock rows in the same
    order (prevents deadlocks on databases with row-level locks). The overdraft check
    happens inside the UPDATE itself, so there is no read-then-write race.
    """
    if sum(delta for _, delta in deltas) != 0:
        raise InvalidRequest("Entries must sum to zero")  # a programming error, not user error

    ids = {account_id for account_id, _ in deltas}
    kinds = dict(db.execute(select(Account.id, Account.kind).where(Account.id.in_(ids))).all())

    for account_id, delta in sorted(deltas):
        conditions = [Account.id == account_id]
        if kinds[account_id] == WALLET:
            conditions.append(Account.balance + delta >= 0)
        result = db.execute(
            update(Account)
            .where(*conditions)
            .values(balance=Account.balance + delta)
            .execution_options(synchronize_session=False)
        )
        if result.rowcount != 1:
            raise InsufficientFunds("Insufficient funds")
        db.add(Entry(transaction_id=tx.id, account_id=account_id, amount=delta))


def _post(
    db: Session,
    *,
    user_id: int,
    kind: str,
    amount: int,
    description: str,
    key: str,
    fingerprint: str,
    deltas: list[tuple[int, int]],
    reverses_id: str | None = None,
) -> tuple[Transaction, bool]:
    """Create a transaction. Returns (transaction, was_replayed)."""
    existing = _find_by_key(db, user_id, key)
    if existing:
        return _replay(existing, fingerprint)

    tx = Transaction(
        kind=kind,
        amount=amount,
        currency=settings.currency,
        description=description,
        created_by=user_id,
        idempotency_key=key,
        request_hash=fingerprint,
        reverses_id=reverses_id,
    )
    try:
        db.add(tx)
        db.flush()
        _apply(db, tx, deltas)
        db.commit()
    except IntegrityError:
        db.rollback()
        # Another request with the same key may have won a race (relevant on
        # databases without whole-database write locks).
        existing = _find_by_key(db, user_id, key)
        if existing:
            return _replay(existing, fingerprint)
        raise Conflict("This transaction conflicts with an existing one")
    except Exception:
        db.rollback()
        raise
    return tx, False


# ----------------------------------------------------------------------- public API
def deposit(db: Session, user_id: int, amount: int, description: str, key: str):
    """Simulated top-up: money is issued from the system account into the wallet."""
    wallet = _wallet(db, user_id)
    return _post(
        db,
        user_id=user_id,
        kind="deposit",
        amount=amount,
        description=description,
        key=key,
        fingerprint=_fingerprint("deposit", amount, description),
        deltas=[(wallet.id, amount), (SYSTEM_ACCOUNT_ID, -amount)],
    )


def withdraw(db: Session, user_id: int, amount: int, description: str, key: str):
    wallet = _wallet(db, user_id)
    return _post(
        db,
        user_id=user_id,
        kind="withdrawal",
        amount=amount,
        description=description,
        key=key,
        fingerprint=_fingerprint("withdrawal", amount, description),
        deltas=[(wallet.id, -amount), (SYSTEM_ACCOUNT_ID, amount)],
    )


def transfer(db: Session, user_id: int, to_email: str, amount: int, description: str, key: str):
    fingerprint = _fingerprint("transfer", to_email, amount, description)
    # Replays must return the original result even if later state would change validation.
    existing = _find_by_key(db, user_id, key)
    if existing:
        return _replay(existing, fingerprint)

    recipient = db.scalar(select(User).where(User.email == to_email))
    if recipient is None:
        raise NotFound("Recipient not found")
    if recipient.id == user_id:
        raise InvalidRequest("You cannot transfer money to yourself")

    source = _wallet(db, user_id)
    target = _wallet(db, recipient.id)
    return _post(
        db,
        user_id=user_id,
        kind="transfer",
        amount=amount,
        description=description,
        key=key,
        fingerprint=fingerprint,
        deltas=[(source.id, -amount), (target.id, amount)],
    )


def reverse(db: Session, admin_id: int, transaction_id: str, reason: str, key: str):
    """Undo a transaction by posting a mirror-image one. History is never edited."""
    fingerprint = _fingerprint("reversal", transaction_id, reason)
    existing = _find_by_key(db, admin_id, key)
    if existing:
        return _replay(existing, fingerprint)

    original = db.get(Transaction, transaction_id)
    if original is None:
        raise NotFound("Transaction not found")
    if original.kind == "reversal":
        raise Conflict("A reversal cannot be reversed")
    if db.scalar(select(Transaction.id).where(Transaction.reverses_id == transaction_id)):
        raise Conflict("Transaction has already been reversed")

    return _post(
        db,
        user_id=admin_id,
        kind="reversal",
        amount=original.amount,
        description=reason or f"Reversal of {original.id}",
        key=key,
        fingerprint=fingerprint,
        deltas=[(entry.account_id, -entry.amount) for entry in original.entries],
        reverses_id=original.id,
    )


def get_wallet(db: Session, user_id: int) -> Account:
    return _wallet(db, user_id)


def statement(db: Session, user_id: int, limit: int, offset: int) -> list[dict]:
    wallet = _wallet(db, user_id)
    rows = db.execute(
        select(Entry, Transaction)
        .join(Transaction, Transaction.id == Entry.transaction_id)
        .where(Entry.account_id == wallet.id)
        .order_by(Entry.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return [
        {
            "transaction_id": tx.id,
            "kind": tx.kind,
            "amount": entry.amount,
            "description": tx.description,
            "created_at": tx.created_at,
        }
        for entry, tx in rows
    ]


def get_transaction(db: Session, user_id: int, is_admin: bool, transaction_id: str) -> Transaction:
    tx = db.get(Transaction, transaction_id)
    if tx is None:
        raise NotFound("Transaction not found")
    if not is_admin:
        wallet = _wallet(db, user_id)
        if wallet.id not in {entry.account_id for entry in tx.entries}:
            raise NotFound("Transaction not found")  # do not reveal that it exists
    return tx


def reconcile(db: Session) -> dict:
    """Check the ledger's invariants. Healthy output: everything balanced."""
    entry_total = func.coalesce(func.sum(Entry.amount), 0)
    mismatched = db.execute(
        select(Account.id)
        .outerjoin(Entry, Entry.account_id == Account.id)
        .group_by(Account.id, Account.balance)
        .having(Account.balance != entry_total)
    ).scalars().all()

    unbalanced = db.execute(
        select(Entry.transaction_id).group_by(Entry.transaction_id).having(func.sum(Entry.amount) != 0)
    ).scalars().all()

    total_balances = int(db.scalar(select(func.coalesce(func.sum(Account.balance), 0))))
    total_entries = int(db.scalar(select(func.coalesce(func.sum(Entry.amount), 0))))

    return {
        "balanced": not mismatched and not unbalanced and total_balances == 0 and total_entries == 0,
        "total_of_all_balances": total_balances,
        "total_of_all_entries": total_entries,
        "accounts_with_mismatched_balance": list(mismatched),
        "unbalanced_transactions": list(unbalanced),
    }
