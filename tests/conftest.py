import os
import tempfile

# Configuration must be set before the app is imported.
_tmp = tempfile.mkdtemp(prefix="ledgerpay-test-")
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["SECRET_KEY"] = "test-secret-key-not-for-production"
os.environ["PBKDF2_ITERATIONS"] = "1000"  # fast hashing for tests only
os.environ["ADMIN_EMAIL"] = "admin@example.com"

import itertools  # noqa: E402

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.database import Base, engine  # noqa: E402
from app.main import app, init_db  # noqa: E402

_counter = itertools.count(1)


@pytest.fixture(autouse=True)
def fresh_database():
    Base.metadata.drop_all(engine)
    init_db()
    yield


@pytest.fixture()
def client():
    with TestClient(app) as test_client:
        yield test_client


def new_key() -> str:
    return f"key-{next(_counter):08d}"


class Actor:
    """A registered, logged-in user with convenience methods."""

    def __init__(self, client: TestClient, email: str, password: str = "correct-horse"):
        self.client = client
        self.email = email
        r = client.post("/auth/register", json={"email": email, "password": password})
        assert r.status_code == 201, r.text
        self.id = r.json()["id"]
        r = client.post("/auth/login", json={"email": email, "password": password})
        assert r.status_code == 200, r.text
        self.headers = {"Authorization": f"Bearer {r.json()['access_token']}"}

    def _post(self, path, body, key=None):
        headers = {**self.headers, "Idempotency-Key": key or new_key()}
        return self.client.post(path, json=body, headers=headers)

    def deposit(self, amount, key=None):
        return self._post("/wallet/deposit", {"amount": amount}, key)

    def withdraw(self, amount, key=None):
        return self._post("/wallet/withdraw", {"amount": amount}, key)

    def transfer(self, to, amount, key=None, description=""):
        return self._post(
            "/transfers", {"to_email": to.email, "amount": amount, "description": description}, key
        )

    def balance(self) -> int:
        return self.client.get("/wallet", headers=self.headers).json()["balance"]

    def reverse(self, transaction_id, key=None):
        return self._post(f"/admin/transactions/{transaction_id}/reverse", {}, key)

    def reconcile(self):
        return self.client.get("/admin/reconcile", headers=self.headers).json()


@pytest.fixture()
def alice(client):
    return Actor(client, "alice@example.com")


@pytest.fixture()
def bob(client):
    return Actor(client, "bob@example.com")


@pytest.fixture()
def admin(client):
    return Actor(client, "admin@example.com")
