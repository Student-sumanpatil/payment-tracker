from datetime import datetime, timedelta, timezone

import jwt

from app.config import get_settings
from tests.conftest import PASSWORD, auth_headers, race, register


def login(client, password=PASSWORD, email="asha@example.com"):
    return client.post("/auth/login", data={"username": email, "password": password})


def test_register_login_and_me(client, sql):
    headers = auth_headers(client)
    me = client.get("/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["email"] == "asha@example.com"
    assert "password_hash" not in me.json()
    stored = sql("SELECT password_hash FROM users")[0][0]
    assert stored.startswith("$argon2") and PASSWORD not in stored


def test_email_is_case_insensitive(client):
    assert register(client, email="Asha@Example.com").status_code == 201
    assert register(client, email="asha@example.com", phone="9000000002").status_code == 409
    assert login(client, email="ASHA@EXAMPLE.COM").status_code == 200


def test_duplicate_phone_rejected(client):
    register(client)
    r = register(client, email="other@example.com")
    assert r.status_code == 409 and r.json()["code"] == "ALREADY_REGISTERED"


def test_invalid_input_does_not_echo_password(client):
    r = client.post("/auth/register", json={
        "email": "bad", "phone": "123", "full_name": "  ", "password": "short1"})
    assert r.status_code == 422
    assert "short1" not in r.text


def test_wrong_password_and_unknown_email_look_the_same(client):
    register(client)
    wrong = login(client, password="wrong-password")
    unknown = login(client, email="nobody@example.com")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_lockout_after_five_failures(client, sql):
    register(client)
    for _ in range(5):
        assert login(client, password="wrong-password").status_code == 401
    locked = login(client)  # even the right password is refused while locked
    assert locked.status_code == 429 and int(locked.headers["Retry-After"]) > 0
    sql("UPDATE users SET locked_until = now() - interval '1 second'")
    assert login(client).status_code == 200


def test_parallel_guesses_cannot_dodge_lockout(client):
    register(client)
    codes = race("SELECT id FROM users FOR UPDATE",
                 lambda: login(client, password="wrong-password"), 12)
    assert codes.count(401) == 5
    assert codes.count(429) == 7


def test_missing_tampered_and_expired_tokens_rejected(client):
    headers = auth_headers(client)
    assert client.get("/me").status_code == 401
    assert client.get("/me", headers={"Authorization": headers["Authorization"] + "x"}
                      ).status_code == 401
    past = datetime.now(timezone.utc) - timedelta(minutes=1)
    expired = jwt.encode({"sub": "1", "exp": past}, get_settings().secret_key, "HS256")
    assert client.get("/me", headers={"Authorization": f"Bearer {expired}"}
                      ).status_code == 401
