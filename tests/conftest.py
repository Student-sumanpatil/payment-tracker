"""Tests run against a real PostgreSQL database that is rebuilt for every test."""
import os
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

TEST_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://tracker:tracker@localhost:5432/tracker_test",
)
# Safety net: the tests drop every table, so refuse any other database.
if not TEST_URL.split("?")[0].endswith("_test"):
    raise RuntimeError("TEST_DATABASE_URL must point to a database ending in _test")
os.environ["DATABASE_URL"] = TEST_URL
os.environ["SECRET_KEY"] = "test-only-secret-key-0123456789abcdef"
# Environment variables win over .env, so tests never call the real LLM.
os.environ.update(GEMINI_API_KEY="", LLM_MODEL="gemini-3.5-flash-lite",
                  LLM_DAILY_LIMIT="200", LLM_USER_DAILY_LIMIT="30",
                  ML_ENABLED="true", ML_THRESHOLD="0.8")

from pathlib import Path  # noqa: E402

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.db import engine  # noqa: E402
from app.main import app  # noqa: E402

ALEMBIC = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
PASSWORD = "correct-horse-battery"


@pytest.fixture(autouse=True)
def fresh_database():
    command.downgrade(ALEMBIC, "base")
    command.upgrade(ALEMBIC, "head")
    yield
    engine.dispose()


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
def sql():
    """Run a query directly, to check what is really stored."""
    def run(query: str, **params):
        with engine.begin() as conn:
            result = conn.execute(text(query), params)
            return result.fetchall() if result.returns_rows else None
    return run


def race(row_lock_query, request, count):
    """Send `count` requests that are guaranteed to overlap.

    A second connection locks a row the requests need, so they pile up part-way
    through. Releasing it lets them all continue at once. Without this, fast
    requests can finish one by one and a missing lock goes unnoticed.
    """
    with ThreadPoolExecutor(max_workers=count) as pool:
        with engine.connect() as blocker:
            blocker.execute(text(row_lock_query))
            futures = [pool.submit(request) for _ in range(count)]
            time.sleep(1.5)
            blocker.rollback()
        return [f.result(timeout=60).status_code for f in futures]


def register(client, email="asha@example.com", phone="9000000001", name="Asha"):
    return client.post("/auth/register", json={
        "email": email, "phone": phone, "full_name": name, "password": PASSWORD})


def auth_headers(client, email="asha@example.com", phone="9000000001", name="Asha"):
    assert register(client, email, phone, name).status_code == 201
    r = client.post("/auth/login", data={"username": email, "password": PASSWORD})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def new_account(client, headers, nickname="Main", **extra):
    body = {"type": "SAVINGS", "nickname": nickname, "bank_name": "Demo Bank", **extra}
    r = client.post("/accounts", json=body, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


def topup(client, headers, account_id, amount, key=None):
    return client.post(
        f"/accounts/{account_id}/topup", json={"amount_paise": amount},
        headers={**headers, "Idempotency-Key": key or str(uuid.uuid4())})
