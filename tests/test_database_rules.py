"""The database must reject bad data even if application code has a bug."""
import pytest
from sqlalchemy.exc import IntegrityError

from tests.conftest import auth_headers, new_account, topup


@pytest.fixture
def funded(client):
    headers = auth_headers(client)
    account = new_account(client, headers)
    assert topup(client, headers, account["id"], 1_000).status_code == 201
    return account


def test_user_balance_cannot_go_negative(funded, sql):
    with pytest.raises(IntegrityError, match="no_overdraft"):
        sql("UPDATE accounts SET balance_paise = -1 WHERE id = :i", i=funded["id"])


def test_hold_cannot_exceed_balance(funded, sql):
    with pytest.raises(IntegrityError, match="no_overdraft"):
        sql("UPDATE accounts SET held_paise = 1001 WHERE id = :i", i=funded["id"])


def test_unbalanced_ledger_is_rejected_at_commit(funded, sql):
    sql("""INSERT INTO accounts (user_id, type, nickname) VALUES (1, 'WALLET', 'w')""")
    with pytest.raises(IntegrityError, match="do not sum to zero"):
        sql("""INSERT INTO ledger_entries (transaction_id, account_id, amount_paise)
               SELECT 1, max(id), 5 FROM accounts""")


@pytest.mark.parametrize("statement", [
    "UPDATE ledger_entries SET amount_paise = amount_paise * 2",
    "DELETE FROM ledger_entries",
])
def test_ledger_is_append_only(funded, sql, statement):
    with pytest.raises(IntegrityError, match="append-only"):
        sql(statement)


def test_only_one_overall_budget_per_month(funded, sql):
    insert = ("INSERT INTO budgets (user_id, month, limit_paise) "
              "VALUES (1, DATE '2026-12-01', 100)")
    sql(insert)
    with pytest.raises(IntegrityError):
        sql(insert)


def test_expense_view_uses_india_date_and_hides_deleted_cash(funded, sql):
    sql("""INSERT INTO cash_expenses
             (user_id, amount_paise, description, category_id, spent_on, deleted_at)
           VALUES (1, 100, 'tea', 1, '2026-11-30', NULL),
                  (1, 200, 'removed', 1, '2026-11-30', now())""")
    # 20:00 UTC on 30 November is already 1 December in India.
    sql("""INSERT INTO accounts (user_id, type, nickname) VALUES (1, 'WALLET', 'w')""")
    sql("""INSERT INTO transactions
             (txn_ref, initiated_by, sender_user_id, sender_account_id,
              receiver_user_id, receiver_account_id, amount_paise, type, status,
              idempotency_key, request_hash, created_at, completed_at)
           SELECT 'T-VIEW', 1, 1, :a, 1, max(id), 300, 'PAYMENT', 'SUCCESS',
                  'view-key', 'h', '2026-11-30T20:00:00Z', '2026-11-30T20:00:01Z'
             FROM accounts""",
        a=funded["id"])
    rows = sql("SELECT source, amount_paise, spent_on::text FROM expense_items ORDER BY 2")
    assert [tuple(r) for r in rows] == [
        ("CASH", 100, "2026-11-30"), ("DIGITAL", 300, "2026-12-01")]
