"""The tests that matter most: invariants hold under concurrency and random input."""
import random
import threading

from sqlalchemy import select, update

from app import services
from app.database import SessionLocal
from app.models import Account, Entry
from conftest import Actor


def run_in_threads(count, target):
    results, errors = [None] * count, []
    barrier = threading.Barrier(count)

    def worker(i):
        try:
            barrier.wait()
            with SessionLocal() as db:
                results[i] = target(db, i)
        except Exception as exc:  # surfaced in the assertion below
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(count)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors, errors
    return results


def test_concurrent_withdrawals_never_overdraw(client, alice):
    alice.deposit(1_000)

    def attempt(db, i):
        try:
            services.withdraw(db, alice.id, 100, "", f"withdraw-key-{i:04d}")
            return True
        except services.InsufficientFunds:
            return False

    outcomes = run_in_threads(25, attempt)
    assert sum(outcomes) == 10  # exactly 1000 / 100 succeed
    assert alice.balance() == 0


def test_concurrent_transfers_conserve_money(client, alice, bob):
    alice.deposit(1_000)

    def attempt(db, i):
        try:
            services.transfer(db, alice.id, bob.email, 100, "", f"transfer-key-{i:04d}")
            return True
        except services.InsufficientFunds:
            return False

    outcomes = run_in_threads(20, attempt)
    assert sum(outcomes) == 10
    assert alice.balance() == 0 and bob.balance() == 1_000


def test_concurrent_retries_of_one_key_apply_once(client, alice):
    def attempt(db, _):
        tx, _replayed = services.deposit(db, alice.id, 700, "", "same-key-for-all")
        return tx.id

    ids = run_in_threads(15, attempt)
    assert len(set(ids)) == 1
    assert alice.balance() == 700


def test_random_operations_keep_ledger_balanced(client, admin):
    rng = random.Random(1234)
    users = [Actor(client, f"user{i}@example.com") for i in range(4)]
    transfers = []
    for _ in range(150):
        actor = rng.choice(users)
        action = rng.choice(["deposit", "withdraw", "transfer", "transfer"])
        amount = rng.randint(1, 5_000)
        if action == "deposit":
            actor.deposit(amount)
        elif action == "withdraw":
            actor.withdraw(amount)
        else:
            target = rng.choice([u for u in users if u is not actor])
            r = actor.transfer(target, amount)
            if r.status_code == 201:
                transfers.append(r.json()["id"])
    for tx_id in rng.sample(transfers, min(5, len(transfers))):
        admin.reverse(tx_id)  # may legitimately be refused (409) if funds were spent

    report = admin.reconcile()
    assert report["balanced"] is True, report
    assert all(u.balance() >= 0 for u in users)


def test_reconcile_detects_tampering(client, alice, admin):
    alice.deposit(1_000)
    assert admin.reconcile()["balanced"] is True

    with SessionLocal() as db:  # simulate a bug or manual database edit
        db.execute(update(Account).where(Account.owner_id == alice.id).values(balance=999_999))
        db.commit()

    report = admin.reconcile()
    assert report["balanced"] is False
    assert len(report["accounts_with_mismatched_balance"]) == 1


def test_database_refuses_negative_wallet_even_if_code_is_bypassed(client, alice):
    import pytest
    from sqlalchemy.exc import IntegrityError

    with SessionLocal() as db, pytest.raises(IntegrityError):
        db.execute(update(Account).where(Account.owner_id == alice.id).values(balance=-1))
        db.commit()


def test_every_transaction_sums_to_zero(client, alice, bob):
    alice.deposit(900)
    alice.transfer(bob, 300)
    bob.withdraw(100)
    with SessionLocal() as db:
        totals = {}
        for entry in db.scalars(select(Entry)):
            totals[entry.transaction_id] = totals.get(entry.transaction_id, 0) + entry.amount
    assert totals and set(totals.values()) == {0}
