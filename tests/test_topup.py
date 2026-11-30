import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest

from tests.conftest import auth_headers, new_account, race, topup


def assert_books_balance(sql):
    """Ledger sums to zero, and every balance equals the sum of its entries."""
    assert sql("SELECT COALESCE(SUM(amount_paise), 0) FROM ledger_entries")[0][0] == 0
    mismatched = sql("""
        SELECT a.id FROM accounts a
          LEFT JOIN ledger_entries l ON l.account_id = a.id
         GROUP BY a.id
        HAVING a.balance_paise <> COALESCE(SUM(l.amount_paise), 0)""")
    assert mismatched == []


def test_topup_updates_balance_ledger_and_notification(client, sql):
    headers = auth_headers(client)
    account = new_account(client, headers)
    r = topup(client, headers, account["id"], 50_000)
    assert r.status_code == 201
    body = r.json()
    assert body["account"]["balance_paise"] == 50_000
    assert body["transaction"]["status"] == "SUCCESS"
    assert body["transaction"]["txn_ref"].startswith("TXN")
    assert not body["replayed"]
    assert sql("SELECT count(*) FROM ledger_entries")[0][0] == 2
    assert sql("SELECT message FROM notifications")[0][0] == \
        "Rs 500.00 (simulated) added to Main"
    # a top-up is not an expense
    assert sql("SELECT count(*) FROM expense_items")[0][0] == 0
    assert_books_balance(sql)


def test_retry_with_same_key_credits_once(client, sql):
    headers = auth_headers(client)
    account = new_account(client, headers)
    first = topup(client, headers, account["id"], 10_000, key="retry-key-1")
    again = topup(client, headers, account["id"], 10_000, key="retry-key-1")
    assert first.status_code == 201 and again.status_code == 200
    assert again.json()["replayed"]
    assert again.json()["transaction"]["txn_ref"] == first.json()["transaction"]["txn_ref"]
    assert again.json()["account"]["balance_paise"] == 10_000
    assert sql("SELECT count(*) FROM transactions")[0][0] == 1
    assert sql("SELECT count(*) FROM notifications")[0][0] == 1


def test_same_key_with_different_details_conflicts(client):
    headers = auth_headers(client)
    a = new_account(client, headers)
    b = new_account(client, headers, "Spare")
    topup(client, headers, a["id"], 10_000, key="reused-key-1")
    for account_id, amount in ((a["id"], 20_000), (b["id"], 10_000)):
        r = topup(client, headers, account_id, amount, key="reused-key-1")
        assert r.status_code == 409 and r.json()["code"] == "IDEMPOTENCY_KEY_REUSED"


def test_two_users_may_use_the_same_key(client):
    for email, phone in (("a@example.com", "9000000001"), ("b@example.com", "9000000002")):
        headers = auth_headers(client, email, phone)
        account = new_account(client, headers)
        assert topup(client, headers, account["id"], 100, key="shared-key-1"
                     ).status_code == 201


def test_cannot_top_up_someone_elses_account(client, sql):
    asha = auth_headers(client)
    ravi = auth_headers(client, "ravi@example.com", "9000000002")
    account = new_account(client, asha)
    assert topup(client, ravi, account["id"], 100).status_code == 404
    assert topup(client, ravi, 1, 100).status_code == 404  # system account
    assert sql("SELECT count(*) FROM transactions")[0][0] == 0


@pytest.mark.parametrize("amount", [0, -100, 10.5, "100", 10_000_001, None])
def test_bad_amounts_rejected(client, amount):
    headers = auth_headers(client)
    account = new_account(client, headers)
    assert topup(client, headers, account["id"], amount).status_code == 422


def test_idempotency_key_is_required(client):
    headers = auth_headers(client)
    account = new_account(client, headers)
    r = client.post(f"/accounts/{account['id']}/topup", headers=headers,
                    json={"amount_paise": 100})
    assert r.status_code == 422


def test_simultaneous_duplicates_credit_once(client, sql):
    headers = auth_headers(client)
    account = new_account(client, headers)
    key = str(uuid.uuid4())
    codes = race("SELECT id FROM accounts WHERE type = 'SYSTEM' FOR UPDATE",
                 lambda: topup(client, headers, account["id"], 700, key), 20)
    assert codes.count(201) == 1 and codes.count(200) == 19
    assert sql("SELECT balance_paise FROM accounts WHERE id = :i",
               i=account["id"])[0][0] == 700
    assert_books_balance(sql)


def test_parallel_topups_lose_no_updates(client, sql):
    # Two users, so requests also compete for the shared system account.
    users = []
    for email, phone in (("a@example.com", "9000000001"), ("b@example.com", "9000000002")):
        headers = auth_headers(client, email, phone)
        users.append((headers, new_account(client, headers)["id"]))
    with ThreadPoolExecutor(max_workers=20) as pool:
        codes = list(pool.map(
            lambda i: topup(client, *users[i % 2], 100).status_code, range(50)))
    assert codes == [201] * 50
    balances = sql("SELECT balance_paise FROM accounts ORDER BY id")
    assert [b[0] for b in balances] == [-5000, 2500, 2500]
    assert_books_balance(sql)


def test_failure_midway_rolls_everything_back(client, sql):
    headers = auth_headers(client)
    account = new_account(client, headers)
    # Make the last insert of the top-up fail inside the database.
    sql("ALTER TABLE notifications ADD CONSTRAINT boom CHECK (false)")
    with pytest.raises(Exception, match="boom"):
        topup(client, headers, account["id"], 500)
    for table in ("transactions", "ledger_entries", "notifications"):
        assert sql(f"SELECT count(*) FROM {table}")[0][0] == 0
    assert sql("SELECT SUM(abs(balance_paise)) FROM accounts")[0][0] == 0
