def test_admin_can_reverse_a_transfer(alice, bob, admin):
    alice.deposit(1_000)
    tx_id = alice.transfer(bob, 400).json()["id"]
    r = admin.reverse(tx_id)
    assert r.status_code == 201
    assert r.json()["kind"] == "reversal" and r.json()["reverses_id"] == tx_id
    assert alice.balance() == 1_000
    assert bob.balance() == 0
    assert admin.reconcile()["balanced"] is True


def test_regular_users_cannot_reverse(alice, bob):
    alice.deposit(100)
    tx_id = alice.transfer(bob, 10).json()["id"]
    assert alice.reverse(tx_id).status_code == 403


def test_a_transaction_can_only_be_reversed_once(alice, bob, admin):
    alice.deposit(1_000)
    tx_id = alice.transfer(bob, 100).json()["id"]
    assert admin.reverse(tx_id).status_code == 201
    assert admin.reverse(tx_id).status_code == 409
    assert alice.balance() == 1_000


def test_reversals_cannot_be_reversed(alice, bob, admin):
    alice.deposit(1_000)
    tx_id = alice.transfer(bob, 100).json()["id"]
    reversal_id = admin.reverse(tx_id).json()["id"]
    assert admin.reverse(reversal_id).status_code == 409


def test_reversal_fails_if_recipient_already_spent_the_money(alice, bob, admin):
    alice.deposit(1_000)
    tx_id = alice.transfer(bob, 400).json()["id"]
    bob.withdraw(300)
    r = admin.reverse(tx_id)
    assert r.status_code == 409
    assert bob.balance() == 100 and alice.balance() == 600
    assert admin.reconcile()["balanced"] is True


def test_reversal_retry_with_same_key_is_a_replay(alice, admin):
    tx_id = alice.deposit(500).json()["id"]
    key = "reversal-key-0001"
    assert admin.reverse(tx_id, key=key).status_code == 201
    assert admin.reverse(tx_id, key=key).status_code == 200
    assert alice.balance() == 0


def test_reverse_unknown_transaction(admin):
    assert admin.reverse("does-not-exist").status_code == 404
