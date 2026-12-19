"""HTTP routes."""
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import services
from .config import settings
from .database import get_db
from .models import WALLET, Account, User
from .schemas import (
    LoginIn,
    MoneyIn,
    ReconciliationReport,
    RegisterIn,
    ReverseIn,
    StatementLine,
    TokenOut,
    TransactionOut,
    TransferIn,
    UserOut,
    WalletOut,
)
from .security import create_access_token, decode_access_token, hash_password, verify_password

router = APIRouter()
_bearer = HTTPBearer(auto_error=False)

IdempotencyKey = Annotated[
    str,
    Header(
        alias="Idempotency-Key",
        min_length=8,
        max_length=128,
        pattern=r"^[A-Za-z0-9_\-]+$",
        description="Unique per logical operation. Retrying with the same key is safe.",
    ),
]


# ------------------------------------------------------------------------ auth deps
def current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> User:
    unauthorised = HTTPException(
        status.HTTP_401_UNAUTHORIZED,
        "Invalid or missing credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if credentials is None:
        raise unauthorised
    user_id = decode_access_token(credentials.credentials)
    user = db.get(User, user_id) if user_id is not None else None
    if user is None:
        raise unauthorised
    return user


def admin_user(user: User = Depends(current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Admin access required")
    return user


# ------------------------------------------------------------------------------ auth
@router.post("/auth/register", response_model=UserOut, status_code=201, tags=["auth"])
def register(body: RegisterIn, db: Session = Depends(get_db)):
    if db.scalar(select(User.id).where(User.email == body.email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Email is already registered")
    role = "admin" if settings.admin_email and body.email == settings.admin_email else "user"
    user = User(email=body.email, password_hash=hash_password(body.password), role=role)
    try:
        db.add(user)
        db.flush()
        db.add(Account(owner_id=user.id, kind=WALLET, currency=settings.currency, balance=0))
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Email is already registered")
    return user


@router.post("/auth/login", response_model=TokenOut, tags=["auth"])
def login(body: LoginIn, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == body.email))
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return TokenOut(access_token=create_access_token(user.id))


# ---------------------------------------------------------------------------- wallet
@router.get("/wallet", response_model=WalletOut, tags=["wallet"])
def my_wallet(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return services.get_wallet(db, user.id)


@router.post("/wallet/deposit", response_model=TransactionOut, status_code=201, tags=["wallet"])
def deposit(
    body: MoneyIn,
    response: Response,
    key: IdempotencyKey,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    tx, replayed = services.deposit(db, user.id, body.amount, body.description, key)
    if replayed:
        response.status_code = status.HTTP_200_OK
    return TransactionOut.model_validate(tx)


@router.post("/wallet/withdraw", response_model=TransactionOut, status_code=201, tags=["wallet"])
def withdraw(
    body: MoneyIn,
    response: Response,
    key: IdempotencyKey,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    tx, replayed = services.withdraw(db, user.id, body.amount, body.description, key)
    if replayed:
        response.status_code = status.HTTP_200_OK
    return TransactionOut.model_validate(tx)


@router.post("/transfers", response_model=TransactionOut, status_code=201, tags=["transfers"])
def create_transfer(
    body: TransferIn,
    response: Response,
    key: IdempotencyKey,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    tx, replayed = services.transfer(
        db, user.id, body.to_email, body.amount, body.description, key
    )
    if replayed:
        response.status_code = status.HTTP_200_OK
    return TransactionOut.model_validate(tx)


# ----------------------------------------------------------------------- history
@router.get("/transactions", response_model=list[StatementLine], tags=["history"])
def my_statement(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    return services.statement(db, user.id, limit, offset)


@router.get("/transactions/{transaction_id}", response_model=TransactionOut, tags=["history"])
def transaction_detail(
    transaction_id: str,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    tx = services.get_transaction(db, user.id, user.role == "admin", transaction_id)
    return TransactionOut.model_validate(tx)


# ------------------------------------------------------------------------------ admin
@router.post(
    "/admin/transactions/{transaction_id}/reverse",
    response_model=TransactionOut,
    status_code=201,
    tags=["admin"],
)
def reverse_transaction(
    transaction_id: str,
    body: ReverseIn,
    response: Response,
    key: IdempotencyKey,
    admin: User = Depends(admin_user),
    db: Session = Depends(get_db),
):
    tx, replayed = services.reverse(db, admin.id, transaction_id, body.reason, key)
    if replayed:
        response.status_code = status.HTTP_200_OK
    return TransactionOut.model_validate(tx)


@router.get("/admin/reconcile", response_model=ReconciliationReport, tags=["admin"])
def reconcile(_: User = Depends(admin_user), db: Session = Depends(get_db)):
    return services.reconcile(db)
