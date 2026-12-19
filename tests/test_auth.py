from conftest import Actor


def test_register_and_login(client):
    user = Actor(client, "Mixed.Case@Example.com")
    me = client.get("/wallet", headers=user.headers)
    assert me.status_code == 200
    assert me.json()["balance"] == 0


def test_email_is_case_insensitive_and_unique(client, alice):
    r = client.post("/auth/register", json={"email": "ALICE@example.com", "password": "another-pass"})
    assert r.status_code == 409


def test_weak_input_is_rejected(client):
    assert client.post("/auth/register", json={"email": "nope", "password": "longenough"}).status_code == 422
    assert client.post("/auth/register", json={"email": "a@b.co", "password": "short"}).status_code == 422


def test_wrong_password_and_unknown_user_look_identical(client, alice):
    wrong = client.post("/auth/login", json={"email": alice.email, "password": "wrong-password"})
    unknown = client.post("/auth/login", json={"email": "ghost@example.com", "password": "whatever1"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_protected_routes_need_a_valid_token(client):
    assert client.get("/wallet").status_code == 401
    assert client.get("/wallet", headers={"Authorization": "Bearer garbage"}).status_code == 401


def test_only_configured_admin_email_gets_admin_role(client, alice, admin):
    assert client.get("/admin/reconcile", headers=alice.headers).status_code == 403
    assert client.get("/admin/reconcile", headers=admin.headers).status_code == 200


def test_passwords_are_not_stored_in_plaintext():
    from app.security import hash_password, verify_password

    stored = hash_password("s3cret-pass", iterations=1000)
    assert "s3cret-pass" not in stored
    assert verify_password("s3cret-pass", stored)
    assert not verify_password("S3cret-pass", stored)
    assert not verify_password("anything", "malformed-hash")
