# LedgerPay

A digital wallet API built on a **double-entry ledger**. Users hold balances, move money
between each other, and every cent is traceable. The focus is financial correctness:
no overdrafts under concurrency, safe retries, and a ledger that can prove it is consistent.

**Stack:** Python 3.12 · FastAPI · SQLAlchemy 2 · SQLite (PostgreSQL-ready) · JWT · pytest · Docker · GitHub Actions

## Why it is built this way

| Problem in payment systems | How LedgerPay handles it |
|---|---|
| Floating-point rounding errors | Money is stored as integer minor units (paise/cents). The API rejects floats. |
| Double charges when a client retries | Every money-moving request requires an `Idempotency-Key`. Replays return the original result (`200`) and apply nothing twice. Reusing a key with a different body returns `422`. |
| Two requests spending the same balance | The overdraft check lives *inside* the `UPDATE ... WHERE balance + :delta >= 0` statement, so there is no read-then-write race. A `CHECK (balance >= 0)` constraint backs it up at the database level. |
| Money appearing or vanishing | Double-entry: each transaction is a set of signed entries that must sum to zero. Deposits and withdrawals are against a system account, so all balances across the platform always sum to zero. |
| Half-finished transfers | Entries and balance changes commit in one database transaction or not at all. |
| Mistakes that need fixing | History is never edited. An admin *reversal* posts a mirror-image transaction, and each transaction can be reversed only once. |
| Silent data corruption | `GET /admin/reconcile` recomputes every balance from the ledger and reports mismatches and unbalanced transactions. |

The `balance` column on an account is a cache for fast reads. The ledger entries are the source of truth.

## API

| Method | Path | Auth | Description |
|---|---|---|---|
| POST | `/auth/register` | none | Create an account and its wallet |
| POST | `/auth/login` | none | Get a JWT |
| GET | `/wallet` | user | Current balance |
| POST | `/wallet/deposit` | user | Simulated top-up (needs `Idempotency-Key`) |
| POST | `/wallet/withdraw` | user | Withdraw (needs `Idempotency-Key`) |
| POST | `/transfers` | user | Send money to another user by email (needs `Idempotency-Key`) |
| GET | `/transactions` | user | Your statement, newest first, paginated |
| GET | `/transactions/{id}` | user | Transaction detail with entries (participants and admins only) |
| POST | `/admin/transactions/{id}/reverse` | admin | Reverse a transaction (needs `Idempotency-Key`) |
| GET | `/admin/reconcile` | admin | Verify ledger invariants |

Interactive docs are served at `/docs`. All amounts are in minor units, so `250000` means ₹2,500.00.

## Run it

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt

export SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
export ADMIN_EMAIL=admin@example.com      # this email becomes an admin when it registers
uvicorn app.main:app --reload
```

Or with Docker:

```bash
docker build -t ledgerpay .
docker run -p 8000:8000 -e SECRET_KEY=change-me -e ADMIN_EMAIL=admin@example.com ledgerpay
```

### Try it

```bash
B=http://localhost:8000
curl -X POST $B/auth/register -H 'content-type: application/json' \
  -d '{"email":"alice@example.com","password":"password123"}'
TOKEN=$(curl -s -X POST $B/auth/login -H 'content-type: application/json' \
  -d '{"email":"alice@example.com","password":"password123"}' | python -c 'import sys,json;print(json.load(sys.stdin)["access_token"])')

# Run the same deposit twice: the second call returns 200 and the balance rises only once.
curl -X POST $B/wallet/deposit -H "Authorization: Bearer $TOKEN" \
  -H 'Idempotency-Key: demo-key-0001' -H 'content-type: application/json' -d '{"amount":250000}'
curl -X POST $B/wallet/deposit -H "Authorization: Bearer $TOKEN" \
  -H 'Idempotency-Key: demo-key-0001' -H 'content-type: application/json' -d '{"amount":250000}'
curl $B/wallet -H "Authorization: Bearer $TOKEN"
```

## Tests

```bash
python -m pytest -q
```

44 tests cover authentication, validation, transfers, idempotency, reversals, and
ledger integrity. The integrity tests include:

- 25 threads withdrawing at once from a balance that covers only 10 of them: exactly 10 succeed
- 15 threads retrying the same idempotency key: one transaction is created
- 150 randomised operations followed by a reconciliation check
- tampering with a balance directly in the database is detected by `/admin/reconcile`
- the database itself rejects a negative wallet balance

## Project layout

```
app/
  main.py       app setup, startup, error handling
  api.py        routes and auth dependencies
  services.py   ledger logic (idempotency, atomic posting, reversals, reconciliation)
  models.py     tables and database constraints
  schemas.py    request and response validation
  security.py   password hashing (PBKDF2-SHA256) and JWT
  database.py   engine and SQLite transaction setup
tests/          pytest suite
```

## Known limitations

- One currency per deployment. Deposits are simulated top-ups with no payment gateway.
- SQLite is the default for easy setup. It serialises writes, so use PostgreSQL via
  `DATABASE_URL` for real concurrency. The conditional-update design works the same way there.
- Not implemented yet: login rate limiting, refresh tokens, email verification, database migrations (Alembic).
