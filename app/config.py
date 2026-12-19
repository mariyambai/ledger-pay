"""Runtime configuration, read once from environment variables."""
import logging
import os
import secrets
from dataclasses import dataclass

logger = logging.getLogger("ledgerpay")


@dataclass(frozen=True)
class Settings:
    database_url: str
    secret_key: str
    token_ttl_minutes: int
    pbkdf2_iterations: int
    admin_email: str | None
    currency: str


def load_settings() -> Settings:
    secret = os.getenv("SECRET_KEY")
    if not secret:
        # A random per-process key is safe, but tokens stop working on restart.
        logger.warning("SECRET_KEY is not set; generated a temporary key for this process.")
        secret = secrets.token_urlsafe(32)

    admin = os.getenv("ADMIN_EMAIL")
    return Settings(
        database_url=os.getenv("DATABASE_URL", "sqlite:///./ledgerpay.db"),
        secret_key=secret,
        token_ttl_minutes=int(os.getenv("TOKEN_TTL_MINUTES", "60")),
        pbkdf2_iterations=int(os.getenv("PBKDF2_ITERATIONS", "600000")),
        admin_email=admin.strip().lower() if admin else None,
        currency=os.getenv("CURRENCY", "INR"),
    )


settings = load_settings()
