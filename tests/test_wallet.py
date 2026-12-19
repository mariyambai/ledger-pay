import pytest


def test_deposit_increases_balance(alice):
    r = alice.deposit(5_000)
    assert r.status_code == 201
    body = r.json()
    assert body["kind"] == "deposit" and body["amount"] == 5_000
    assert sorted(e["amount"] for e in body["entries"]) == [-5_000, 5_000]
    assert alice.balance() == 5_000


def test_withdraw_decreases_balance(alice):
    alice.deposit(5_000)
    assert alice.withdraw(1_500).status_code == 201
    assert alice.balance() == 3_500


def test_cannot_overdraw(alice):
    alice.deposit(1_000)
    r = alice.withdraw(1_001)
    assert r.status_code == 409
    assert alice.balance() == 1_000


@pytest.mark.parametrize("amount", [0, -5, 1.5, "100", None, 10**12])
def test_invalid_amounts_are_rejected(alice, amount):
    r = alice._post("/wallet/deposit", {"amount": amount})
    assert r.status_code == 422
    assert alice.balance() == 0


def test_idempotency_key_is_required_and_validated(client, alice):
    r = client.post("/wallet/deposit", json={"amount": 100}, headers=alice.headers)
    assert r.status_code == 422
    r = client.post(
        "/wallet/deposit", json={"amount": 100}, headers={**alice.headers, "Idempotency-Key": "short"}
    )
    assert r.status_code == 422


def test_statement_is_newest_first_and_paginated(alice):
    for amount in (100, 200, 300):
        alice.deposit(amount)
    alice.withdraw(50)
    r = alice.client.get("/transactions", headers=alice.headers)
    assert [line["amount"] for line in r.json()] == [-50, 300, 200, 100]
    r = alice.client.get("/transactions?limit=2&offset=1", headers=alice.headers)
    assert [line["amount"] for line in r.json()] == [300, 200]
    assert alice.client.get("/transactions?limit=0", headers=alice.headers).status_code == 422


def test_transaction_detail_is_private_to_participants(client, alice, bob, admin):
    tx_id = alice.deposit(100).json()["id"]
    assert client.get(f"/transactions/{tx_id}", headers=alice.headers).status_code == 200
    assert client.get(f"/transactions/{tx_id}", headers=bob.headers).status_code == 404
    assert client.get(f"/transactions/{tx_id}", headers=admin.headers).status_code == 200
    assert client.get("/transactions/does-not-exist", headers=alice.headers).status_code == 404
