"""Application entry point: `uvicorn app.main:app`."""
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse,RedirectResponse
from sqlalchemy.exc import IntegrityError

from .api import router
from .config import settings
from .database import Base, SessionLocal, engine
from .models import SYSTEM, SYSTEM_ACCOUNT_ID, Account
from .services import LedgerError


def init_db() -> None:
    """Create tables and the single system account (id 1) that issues money."""
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        if db.get(Account, SYSTEM_ACCOUNT_ID) is None:
            try:
                db.add(Account(id=SYSTEM_ACCOUNT_ID, kind=SYSTEM, currency=settings.currency))
                db.commit()
            except IntegrityError:  # another worker created it first
                db.rollback()


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="LedgerPay",
    version="1.0.0",
    description="Digital wallet API built on a double-entry ledger with idempotent payments.",
    lifespan=lifespan,
)
app.include_router(router)


@app.exception_handler(LedgerError)
async def ledger_error_handler(_: Request, exc: LedgerError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})

@app.get("/", include_in_schema=False)
def root() -> RedirectResponse:
    return RedirectResponse(url="/docs")
@app.get("/health", tags=["meta"])
def health() -> dict:
    return {"status": "ok"}
