from conftest import new_key


def test_retry_with_same_key_applies_once(alice):
    key = new_key()
    first = alice.deposit(1_000, key=key)
    second = alice.deposit(1_000, key=key)
    assert first.status_code == 201
    assert second.status_code == 200  # replay, not a new resource
    assert first.json()["id"] == second.json()["id"]
    assert alice.balance() == 1_000


def test_same_key_different_request_is_rejected(alice):
    key = new_key()
    assert alice.deposit(1_000, key=key).status_code == 201
    r = alice.deposit(2_000, key=key)
    assert r.status_code == 422
    assert alice.balance() == 1_000


def test_failed_request_does_not_consume_the_key(alice):
    key = new_key()
    assert alice.withdraw(500, key=key).status_code == 409  # nothing to withdraw yet
    alice.deposit(1_000)
    assert alice.withdraw(500, key=key).status_code == 201
    assert alice.balance() == 500


def test_keys_are_scoped_per_user(alice, bob):
    key = new_key()
    assert alice.deposit(100, key=key).status_code == 201
    assert bob.deposit(100, key=key).status_code == 201
    assert alice.balance() == 100 and bob.balance() == 100


def test_transfer_retry_is_safe(alice, bob):
    alice.deposit(1_000)
    key = new_key()
    assert alice.transfer(bob, 400, key=key).status_code == 201
    assert alice.transfer(bob, 400, key=key).status_code == 200
    assert alice.balance() == 600 and bob.balance() == 400
