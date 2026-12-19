def test_transfer_moves_money(alice, bob):
    alice.deposit(1_000)
    r = alice.transfer(bob, 300, description="lunch")
    assert r.status_code == 201
    assert r.json()["kind"] == "transfer"
    assert alice.balance() == 700
    assert bob.balance() == 300


def test_transfer_requires_funds(alice, bob):
    alice.deposit(100)
    r = alice.transfer(bob, 101)
    assert r.status_code == 409
    assert alice.balance() == 100 and bob.balance() == 0


def test_cannot_transfer_to_self(alice):
    alice.deposit(100)
    assert alice.transfer(alice, 10).status_code == 422
    assert alice.balance() == 100


def test_unknown_recipient(client, alice):
    alice.deposit(100)
    r = client.post(
        "/transfers",
        json={"to_email": "nobody@example.com", "amount": 10},
        headers={**alice.headers, "Idempotency-Key": "unique-key-001"},
    )
    assert r.status_code == 404
    assert alice.balance() == 100


def test_recipient_email_is_case_insensitive(client, alice, bob):
    alice.deposit(100)
    r = client.post(
        "/transfers",
        json={"to_email": "BOB@Example.com", "amount": 10},
        headers={**alice.headers, "Idempotency-Key": "unique-key-002"},
    )
    assert r.status_code == 201
    assert bob.balance() == 10


def test_both_sides_see_the_transfer_in_their_statement(client, alice, bob):
    alice.deposit(1_000)
    alice.transfer(bob, 250)
    a = client.get("/transactions", headers=alice.headers).json()[0]
    b = client.get("/transactions", headers=bob.headers).json()[0]
    assert (a["kind"], a["amount"]) == ("transfer", -250)
    assert (b["kind"], b["amount"]) == ("transfer", 250)
    assert a["transaction_id"] == b["transaction_id"]
