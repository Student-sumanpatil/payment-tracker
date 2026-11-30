import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import engine
from app.services.settlement import settle_next
from tests.conftest import PASSWORD, auth_headers, new_account, race, topup
from tests.test_topup import assert_books_balance

PIN = "4826"
ASHA, RAVI = "9000000001", "9000000002"


def make_user(client, email, phone, balance=100_000, pin=PIN):
    headers = auth_headers(client, email, phone, email.split("@")[0].title())
    account = new_account(client, headers)
    if balance:
        assert topup(client, headers, account["id"], balance).status_code == 201
    if pin:
        r = client.put("/me/pin", headers=headers,
                       json={"pin": pin, "password": PASSWORD})
        assert r.status_code == 204, r.text
    return {"headers": headers, "account": account["id"]}


@pytest.fixture
def asha(client):
    return make_user(client, "asha@example.com", ASHA)


@pytest.fixture
def ravi(client):
    return make_user(client, "ravi@example.com", RAVI)


def pay(client, user, amount, to=RAVI, key=None, pin=PIN, **extra):
    return client.post(
        "/payments", headers={**user["headers"],
                              "Idempotency-Key": key or str(uuid.uuid4())},
        json={"recipient_phone": to, "amount_paise": amount, "pin": pin, **extra})


def settle(after_seconds=10):
    """Run the worker once, pretending this much time has passed."""
    with Session(engine, expire_on_commit=False) as db:
        return settle_next(db, datetime.now(timezone.utc)
                           + timedelta(seconds=after_seconds))


def money(client, user):
    a = client.get(f"/accounts/{user['account']}", headers=user["headers"]).json()
    return a["balance_paise"], a["held_paise"]


def status_of(client, user, ref):
    return client.get(f"/payments/{ref}", headers=user["headers"])


# ---------------------------------------------------------------- PIN

def test_setting_a_pin_needs_the_password(client):
    user = make_user(client, "asha@example.com", ASHA, pin=None)
    assert client.get("/me", headers=user["headers"]).json()["has_pin"] is False
    r = client.put("/me/pin", headers=user["headers"],
                   json={"pin": PIN, "password": "wrong-password"})
    assert r.status_code == 403 and r.json()["code"] == "WRONG_PASSWORD"
    for bad in ("12", "12345", "abcd", "1234567"):
        assert client.put("/me/pin", headers=user["headers"],
                          json={"pin": bad, "password": PASSWORD}).status_code == 422


def test_pin_is_stored_hashed(asha, sql):
    stored = sql("SELECT pin_hash FROM users")[0][0]
    assert stored.startswith("$argon2") and PIN not in stored


def test_wrong_password_on_pin_change_counts_toward_lockout(client, asha):
    body = {"pin": "1111", "password": "wrong-password"}
    codes = [client.put("/me/pin", headers=asha["headers"], json=body).status_code
             for _ in range(6)]
    assert codes == [403] * 5 + [429]


def test_cannot_pay_without_a_pin(client, ravi):
    user = make_user(client, "asha@example.com", ASHA, pin=None)
    r = pay(client, user, 500)
    assert r.status_code == 409 and r.json()["code"] == "PIN_NOT_SET"


def test_wrong_pin_then_lockout(client, asha, ravi, sql):
    codes = [pay(client, asha, 500, pin="0000").status_code for _ in range(3)]
    assert codes == [403, 403, 403]
    assert pay(client, asha, 500).status_code == 429  # even with the right PIN
    assert money(client, asha) == (100_000, 0)
    sql("UPDATE users SET pin_locked_until = now() - interval '1 second'")
    assert pay(client, asha, 500).status_code == 201


def test_parallel_pin_guesses_cannot_dodge_lockout(client, asha, ravi):
    codes = race("SELECT id FROM users FOR UPDATE",
                 lambda: pay(client, asha, 500, pin="0000"), 12)
    assert codes.count(403) == 3 and codes.count(429) == 9


# ---------------------------------------------------------------- quote and hold

def test_quote_previews_without_saving(client, asha, ravi, sql):
    r = client.post("/payments/quote", headers=asha["headers"],
                    json={"recipient_phone": RAVI, "amount_paise": 200_000})
    body = r.json()
    assert (body["recipient_name"], body["from_account_id"], body["available_paise"],
            body["sufficient_funds"]) == ("Ravi", asha["account"], 100_000, False)
    assert body["category_name"] == "Transfers" and body["budgets_exceeded"] == []
    assert sql("SELECT count(*) FROM transactions WHERE type <> 'TOPUP'")[0][0] == 0


def test_payment_holds_money_then_success_moves_it(client, asha, ravi, sql):
    r = pay(client, asha, 25_000, description="Dinner share")
    assert r.status_code == 201
    payment = r.json()["payment"]
    ref = payment["txn_ref"]
    assert payment["status"] == "PENDING" and payment["direction"] == "SENT"
    assert money(client, asha) == (100_000, 25_000)
    assert money(client, ravi) == (100_000, 0)
    assert status_of(client, ravi, ref).status_code == 404  # not received yet
    assert sql("SELECT count(*) FROM expense_items")[0][0] == 0

    assert settle() == (ref, "SUCCESS")

    assert money(client, asha) == (75_000, 0)
    assert money(client, ravi) == (125_000, 0)
    received = status_of(client, ravi, ref).json()
    assert received["direction"] == "RECEIVED" and received["status"] == "SUCCESS"
    assert [tuple(x) for x in sql(
        "SELECT source, amount_paise FROM expense_items")] == [("DIGITAL", 25_000)]
    kinds = {x[0] for x in sql("SELECT type FROM notifications")}
    assert {"PAYMENT_SENT", "PAYMENT_RECEIVED"} <= kinds
    assert_books_balance(sql)
    assert settle() is None  # nothing is settled twice


def test_not_due_yet_is_left_alone(client, asha, ravi):
    pay(client, asha, 500)
    assert settle(after_seconds=0) is None


def test_declined_payment_releases_the_hold(client, asha, ravi, sql):
    ref = pay(client, asha, 10_013).json()["payment"]["txn_ref"]
    assert settle() == (ref, "FAILED")
    body = status_of(client, asha, ref).json()
    assert body["failure_reason"] == "BANK_DECLINED"
    assert money(client, asha) == (100_000, 0)
    assert money(client, ravi) == (100_000, 0)
    assert status_of(client, ravi, ref).status_code == 404
    assert sql("SELECT count(*) FROM expense_items")[0][0] == 0
    assert_books_balance(sql)


def test_slow_payment_stays_pending_for_about_30_seconds(client, asha, ravi):
    ref = pay(client, asha, 10_017).json()["payment"]["txn_ref"]
    assert settle(after_seconds=10) is None
    assert settle(after_seconds=31) == (ref, "SUCCESS")


def test_unanswered_payment_expires(client, asha, ravi):
    ref = pay(client, asha, 10_019).json()["payment"]["txn_ref"]
    assert settle(after_seconds=10) == (ref, "WAIT")
    assert money(client, asha) == (100_000, 10_019)
    assert settle(after_seconds=121) == (ref, "FAILED")
    assert status_of(client, asha, ref).json()["failure_reason"] == "TIMEOUT"
    assert money(client, asha) == (100_000, 0)


def test_insufficient_funds_is_recorded_as_failed(client, asha, ravi, sql):
    r = pay(client, asha, 100_001)
    assert r.status_code == 201
    assert r.json()["payment"]["status"] == "FAILED"
    assert r.json()["payment"]["failure_reason"] == "INSUFFICIENT_FUNDS"
    assert money(client, asha) == (100_000, 0)
    assert settle() is None
    assert_books_balance(sql)


def test_held_money_cannot_be_spent_again(client, asha, ravi):
    assert pay(client, asha, 70_000).json()["payment"]["status"] == "PENDING"
    assert pay(client, asha, 40_000).json()["payment"]["status"] == "FAILED"


def test_merchant_receives_a_payment_type(client, asha, ravi, sql):
    sql("UPDATE users SET role = 'MERCHANT' WHERE phone = :p", p=RAVI)
    assert pay(client, asha, 500).json()["payment"]["type"] == "PAYMENT"


def test_invalid_recipients_and_accounts(client, asha, ravi, sql):
    assert pay(client, asha, 500, to="9999999999").status_code == 404
    assert pay(client, asha, 500, to=ASHA).json()["code"] == "SELF_PAYMENT"
    make_user(client, "new@example.com", "9000000003", balance=0, pin=None)
    sql("DELETE FROM accounts WHERE user_id = 3")
    assert pay(client, asha, 500, to="9000000003").json()["code"] == "RECIPIENT_NOT_READY"
    # paying out of someone else's account
    assert pay(client, asha, 500, account_id=ravi["account"]).status_code == 404
    assert money(client, ravi) == (100_000, 0)


def test_strangers_cannot_read_a_payment(client, asha, ravi):
    other = make_user(client, "x@example.com", "9000000003", balance=0, pin=None)
    ref = pay(client, asha, 500).json()["payment"]["txn_ref"]
    settle()
    assert status_of(client, other, ref).status_code == 404


# ---------------------------------------------------------------- duplicates

def test_retry_returns_the_same_payment(client, asha, ravi, sql):
    first = pay(client, asha, 500, key="pay-key-0001")
    again = pay(client, asha, 500, key="pay-key-0001")
    assert first.status_code == 201 and again.status_code == 200
    assert again.json()["replayed"]
    assert again.json()["payment"]["txn_ref"] == first.json()["payment"]["txn_ref"]
    assert money(client, asha) == (100_000, 500)
    settle()
    after = pay(client, asha, 500, key="pay-key-0001").json()
    assert after["payment"]["status"] == "SUCCESS"
    assert money(client, asha) == (99_500, 0)


def test_retry_still_needs_the_pin(client, asha, ravi):
    pay(client, asha, 500, key="pay-key-0001")
    assert pay(client, asha, 500, key="pay-key-0001", pin="0000").status_code == 403


def test_key_reuse_with_different_details_conflicts(client, asha, ravi):
    pay(client, asha, 500, key="pay-key-0001")
    assert pay(client, asha, 600, key="pay-key-0001").status_code == 409
    topup(client, asha["headers"], asha["account"], 500, key="top-key-0001")
    assert pay(client, asha, 500, key="top-key-0001").status_code == 409


def test_simultaneous_duplicates_create_one_payment(client, asha, ravi, sql):
    codes = race(f"SELECT id FROM accounts WHERE id = {asha['account']} FOR UPDATE",
                 lambda: pay(client, asha, 500, key="pay-key-0001"), 20)
    assert codes.count(201) == 1 and codes.count(200) == 19
    assert money(client, asha) == (100_000, 500)


# ---------------------------------------------------------------- concurrency

def test_50_simultaneous_payments_never_overspend(client, asha, ravi, sql):
    # Rs 1,000 balance, 50 payments of Rs 100: exactly 10 can be held.
    codes = race(f"SELECT id FROM accounts WHERE id = {asha['account']} FOR UPDATE",
                 lambda: pay(client, asha, 10_000), 50)
    assert codes == [201] * 50
    rows = dict(sql("SELECT status, count(*) FROM transactions "
                    "WHERE type = 'TRANSFER' GROUP BY status"))
    assert rows == {"PENDING": 10, "FAILED": 40}
    assert money(client, asha) == (100_000, 100_000)
    while settle():
        pass
    assert money(client, asha) == (0, 0)
    assert money(client, ravi) == (200_000, 0)
    assert_books_balance(sql)


def test_opposite_payments_with_parallel_workers(client, asha, ravi, sql):
    from concurrent.futures import ThreadPoolExecutor

    for _ in range(10):
        assert pay(client, asha, 300).status_code == 201
        assert pay(client, ravi, 100, to=ASHA).status_code == 201

    def drain(_):
        done = []
        while result := settle():
            done.append(result[0])
        return done

    with ThreadPoolExecutor(max_workers=8) as pool:
        settled = [ref for refs in pool.map(drain, range(8)) for ref in refs]
    assert len(settled) == len(set(settled)) == 20  # each exactly once, no deadlock
    assert money(client, asha) == (98_000, 0)
    assert money(client, ravi) == (102_000, 0)
    assert_books_balance(sql)


def test_worker_skips_a_payment_another_worker_holds(client, asha, ravi):
    first = pay(client, asha, 500).json()["payment"]["txn_ref"]
    second = pay(client, asha, 600).json()["payment"]["txn_ref"]
    with engine.connect() as other_worker:
        other_worker.execute(text(
            "SELECT id FROM transactions WHERE txn_ref = :r FOR UPDATE"), {"r": first})
        assert settle() == (second, "SUCCESS")
        assert settle() is None
        other_worker.rollback()
    assert settle() == (first, "SUCCESS")


def test_crash_during_settlement_moves_nothing(client, asha, ravi, sql):
    ref = pay(client, asha, 500).json()["payment"]["txn_ref"]
    sql("ALTER TABLE notifications ADD CONSTRAINT boom CHECK (false) NOT VALID")
    with pytest.raises(IntegrityError, match="boom"):
        settle()
    assert status_of(client, asha, ref).json()["status"] == "PENDING"
    assert money(client, asha) == (100_000, 500)
    assert money(client, ravi) == (100_000, 0)
    assert_books_balance(sql)
    sql("ALTER TABLE notifications DROP CONSTRAINT boom")
    assert settle(after_seconds=20) == (ref, "SUCCESS")  # retried later


@pytest.mark.parametrize("change", [
    "status = 'FAILED', failure_reason = 'X'",
    "status = 'PENDING', completed_at = NULL",
    "amount_paise = amount_paise + 1",
])
def test_finished_payment_cannot_be_rewritten(client, asha, ravi, sql, change):
    pay(client, asha, 500)
    settle()
    with pytest.raises(IntegrityError, match="cannot"):
        sql(f"UPDATE transactions SET {change} WHERE type = 'TRANSFER'")
