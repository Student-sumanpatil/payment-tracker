import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from sqlalchemy.orm import Session

from app.db import engine
from app.seed import MERCHANTS, seed
from app.services import budgets as budgets_service
from app.services.categorizer import normalize
from app.services.common import today_ist
from tests.conftest import auth_headers, new_account, race, topup
from tests.test_payments import PIN, RAVI, make_user, money, settle

SWIGGY, UBER = "8000000001", "8000000003"
TODAY = today_ist()
MONTH = f"{TODAY:%Y-%m}"


@pytest.fixture
def asha(client):
    return make_user(client, "asha@example.com", "9000000001")


@pytest.fixture
def merchants():
    with Session(engine) as db:
        seed(db)


@pytest.fixture
def categories(client, asha):
    rows = client.get("/categories", headers=asha["headers"]).json()
    return {c["name"]: c["id"] for c in rows}


def pay(client, user, amount, to=SWIGGY, key=None, **extra):
    return client.post(
        "/payments", headers={**user["headers"],
                              "Idempotency-Key": key or str(uuid.uuid4())},
        json={"recipient_phone": to, "amount_paise": amount, "pin": PIN, **extra})


def add_cash(client, user, amount, description="lunch", **extra):
    return client.post("/cash-expenses", headers=user["headers"], json={
        "amount_paise": amount, "description": description, **extra})


def budget(client, user, limit, category_id=None, month=MONTH):
    r = client.post("/budgets", headers=user["headers"], json={
        "month": month, "category_id": category_id, "limit_paise": limit})
    assert r.status_code == 201, r.text
    return r.json()


def budgets_of(client, user):
    return {b["name"]: b for b in
            client.get("/budgets", headers=user["headers"]).json()}


def increase(budget_id, limit):
    return [{"budget_id": budget_id, "new_limit_paise": limit}]


def alerts(sql):
    return [r[0] for r in sql(
        "SELECT type FROM notifications WHERE type LIKE 'BUDGET%' ORDER BY id")]


def count(sql, table):
    return sql(f"SELECT count(*) FROM {table}")[0][0]


# ---------------------------------------------------------------- categorization

def test_normalize_drops_numbers_and_punctuation():
    assert normalize("Swiggy ORDER #88213, ph 9000000001!") == "swiggy order ph"
    assert normalize("UPI_ref-4411 Uber") == "upi ref uber"


@pytest.mark.parametrize("description, expected", [
    ("auto fare 120", "Transportation"), ("Lunch with team", "Food"),
    ("Electricity bill", "Utilities"), ("Netflix plan", "Entertainment"),
    ("new shoes", "Shopping"), ("coca cola", "Uncategorized"),
    ("movie and dinner", "Uncategorized"), ("12345", "Uncategorized"),
])
def test_cash_categories(client, asha, description, expected):
    body = add_cash(client, asha, 100, description).json()
    assert body["category_name"] == expected


@pytest.mark.parametrize("phone, expected", [
    ("8000000001", "Food"), ("8000000002", "Food"),
    ("8000000003", "Transportation"), ("8000000004", "Transportation"),
    ("8000000005", "Shopping"), ("8000000006", "Shopping"),
    ("8000000007", "Entertainment"), ("8000000008", "Entertainment"),
    ("8000000009", "Utilities"),
])
def test_merchant_payments_are_categorized(client, asha, merchants, phone, expected):
    p = pay(client, asha, 500, to=phone).json()["payment"]
    assert p["type"] == "PAYMENT" and p["category_name"] == expected


def test_person_payments_default_to_transfers(client, asha):
    make_user(client, "ravi@example.com", RAVI)
    plain = pay(client, asha, 500, to=RAVI).json()["payment"]
    dinner = pay(client, asha, 500, to=RAVI, description="dinner").json()["payment"]
    assert plain["category_name"] == "Transfers"
    assert dinner["category_name"] == "Food"


def test_success_appears_in_expenses_and_result_is_stored(client, asha, merchants, sql):
    ref = pay(client, asha, 700).json()["payment"]["txn_ref"]
    assert client.get("/expenses", headers=asha["headers"]).json() == []
    assert settle() == (ref, "SUCCESS")
    add_cash(client, asha, 120, "auto fare")
    rows = client.get("/expenses", headers=asha["headers"]).json()
    assert {(r["source"], r["category_name"], r["amount_paise"]) for r in rows} == {
        ("DIGITAL", "Food", 700), ("CASH", "Transportation", 120)}
    assert ref in {r["reference"] for r in rows}
    assert sql("SELECT method FROM categorization_results ORDER BY id") == [
        ("RULE",), ("RULE",)]


def test_receiver_does_not_see_the_senders_category(client, asha):
    ravi = make_user(client, "ravi@example.com", RAVI)
    ref = pay(client, asha, 500, to=RAVI, description="dinner").json()["payment"]["txn_ref"]
    settle()
    seen = client.get(f"/payments/{ref}", headers=ravi["headers"]).json()
    assert seen["direction"] == "RECEIVED" and seen["category_name"] is None


def test_correction_is_learned_for_that_user_only(client, asha, merchants, categories):
    ref = pay(client, asha, 500).json()["payment"]["txn_ref"]
    url = f"/payments/{ref}/category"
    body = {"category_id": categories["Shopping"]}
    assert client.patch(url, headers=asha["headers"], json=body).status_code == 409
    settle()
    r = client.patch(url, headers=asha["headers"], json=body)
    assert r.status_code == 200 and r.json()["category_name"] == "Shopping"
    assert pay(client, asha, 600).json()["payment"]["category_name"] == "Shopping"
    other = make_user(client, "b@example.com", "9000000005")
    assert client.patch(url, headers=other["headers"], json=body).status_code == 404
    assert pay(client, other, 600).json()["payment"]["category_name"] == "Food"


def test_cash_choice_is_learned_and_not_overridden(client, asha, categories, sql):
    first = add_cash(client, asha, 100, "tea stall 45",
                     category_id=categories["Shopping"]).json()
    assert first["category_method"] == "USER"
    assert add_cash(client, asha, 100, "Tea stall").json()["category_name"] == "Shopping"
    r = client.patch(f"/cash-expenses/{first['id']}", headers=asha["headers"],
                     json={"description": "metro ticket"})
    assert r.json()["category_name"] == "Shopping"  # the user's choice stays


def test_edit_redetects_an_automatic_category(client, asha):
    item = add_cash(client, asha, 100, "lunch").json()
    r = client.patch(f"/cash-expenses/{item['id']}", headers=asha["headers"],
                     json={"description": "metro ticket"})
    assert r.json()["category_name"] == "Transportation"


def test_unknown_category_rejected(client, asha, merchants):
    assert add_cash(client, asha, 100, category_id=999).status_code == 404
    assert pay(client, asha, 100, category_id=999).status_code == 404
    assert money(client, asha) == (100_000, 0)


# ---------------------------------------------------------------- cash

def test_cash_never_changes_balances_and_delete_is_soft(client, asha, sql):
    item = add_cash(client, asha, 5_000).json()
    assert money(client, asha) == (100_000, 0)
    url = f"/cash-expenses/{item['id']}"
    assert client.delete(url, headers=asha["headers"]).status_code == 204
    assert client.delete(url, headers=asha["headers"]).status_code == 404
    assert client.get("/cash-expenses", headers=asha["headers"]).json() == []
    assert count(sql, "cash_expenses") == 1 and count(sql, "expense_items") == 0


def test_cash_ownership(client, asha):
    item = add_cash(client, asha, 100).json()
    other = auth_headers(client, "b@example.com", "9000000005")
    url = f"/cash-expenses/{item['id']}"
    assert client.patch(url, headers=other, json={"amount_paise": 1}).status_code == 404
    assert client.delete(url, headers=other).status_code == 404
    assert client.get("/cash-expenses", headers=other).json() == []


@pytest.mark.parametrize("extra", [
    {"spent_on": str(TODAY + timedelta(days=1))}, {"spent_on": "1999-12-31"},
])
def test_cash_date_limits(client, asha, extra):
    assert add_cash(client, asha, 100, **extra).status_code == 422


# ---------------------------------------------------------------- budgets

def test_budget_usage_and_duplicates(client, asha, categories):
    budget(client, asha, 10_000)
    budget(client, asha, 5_000, categories["Food"])
    for category_id in (None, categories["Food"]):
        r = client.post("/budgets", headers=asha["headers"], json={
            "month": MONTH, "category_id": category_id, "limit_paise": 1})
        assert r.status_code == 409
    add_cash(client, asha, 1_000, "lunch")
    add_cash(client, asha, 2_000, "metro")
    now = budgets_of(client, asha)
    assert (now["Food"]["spent_paise"], now["Food"]["percent_used"]) == (1_000, 20)
    assert (now["Overall"]["spent_paise"], now["Overall"]["remaining_paise"]) == (
        3_000, 7_000)


def test_alerts_at_80_90_and_once_each(client, asha, categories, sql):
    budget(client, asha, 10_000, categories["Food"])
    add_cash(client, asha, 7_900)
    assert alerts(sql) == []
    add_cash(client, asha, 100)    # 80%
    add_cash(client, asha, 100)    # 81%, no repeat
    add_cash(client, asha, 900)    # 90%
    add_cash(client, asha, 1_000)  # exactly 100% is allowed
    assert alerts(sql) == ["BUDGET_80", "BUDGET_90"]


def test_exceeding_cancels_unless_the_limit_is_raised(client, asha, categories, sql):
    food = budget(client, asha, 5_000, categories["Food"])
    add_cash(client, asha, 4_000)
    r = add_cash(client, asha, 2_000)
    assert r.status_code == 409 and r.json()["code"] == "BUDGET_EXCEEDED"
    assert r.json()["details"]["budgets"] == [{
        "budget_id": food["id"], "name": "Food", "limit_paise": 5_000,
        "used_paise": 4_000, "new_total_paise": 6_000,
        "minimum_new_limit_paise": 6_000}]
    assert count(sql, "cash_expenses") == 1  # "cancel": nothing was saved
    too_low = add_cash(client, asha, 2_000,
                       budget_increases=increase(food["id"], 5_999))
    assert too_low.status_code == 409
    ok = add_cash(client, asha, 2_000, budget_increases=increase(food["id"], 8_000))
    assert ok.status_code == 201
    assert budgets_of(client, asha)["Food"]["limit_paise"] == 8_000
    assert sql("SELECT old_limit, new_limit FROM budget_changes") == [(5_000, 8_000)]


def test_both_budgets_need_approval(client, asha, categories, sql):
    overall = budget(client, asha, 1_000)
    food = budget(client, asha, 500, categories["Food"])
    one = add_cash(client, asha, 2_000, budget_increases=increase(food["id"], 2_000))
    assert one.status_code == 409 and len(one.json()["details"]["budgets"]) == 2
    assert count(sql, "budget_changes") == 0  # all or nothing
    both = add_cash(client, asha, 2_000, budget_increases=[
        *increase(food["id"], 2_000), *increase(overall["id"], 2_500)])
    assert both.status_code == 201 and count(sql, "budget_changes") == 2


def test_cannot_raise_someone_elses_budget(client, asha, sql):
    mine = budget(client, asha, 100)
    other = make_user(client, "b@example.com", "9000000005")
    budget(client, other, 100)
    r = add_cash(client, other, 500, budget_increases=increase(mine["id"], 900))
    assert r.status_code == 409
    assert client.patch(f"/budgets/{mine['id']}", headers=other["headers"],
                        json={"limit_paise": 900}).status_code == 404
    assert budgets_of(client, asha)["Overall"]["limit_paise"] == 100


def test_edits_are_checked_but_reductions_are_free(client, asha, categories):
    food = budget(client, asha, 1_000, categories["Food"])
    item = add_cash(client, asha, 800).json()
    url = f"/cash-expenses/{item['id']}"
    edit = lambda body: client.patch(url, headers=asha["headers"], json=body)
    assert edit({"amount_paise": 1_000}).status_code == 200
    assert edit({"amount_paise": 1_001}).status_code == 409
    client.patch(f"/budgets/{food['id']}", headers=asha["headers"],
                 json={"limit_paise": 100})
    assert edit({"description": "late lunch"}).status_code == 200
    assert edit({"amount_paise": 900}).status_code == 200  # still over, but less


def test_moving_to_another_category_or_month_is_checked(client, asha, categories):
    budget(client, asha, 100, categories["Transportation"])
    last_month = TODAY.replace(day=1) - timedelta(days=1)
    budget(client, asha, 100, categories["Food"], f"{last_month:%Y-%m}")
    item = add_cash(client, asha, 500, "lunch").json()
    url = f"/cash-expenses/{item['id']}"
    for body in ({"category_id": categories["Transportation"]},
                 {"spent_on": str(last_month)}):
        assert client.patch(url, headers=asha["headers"], json=body).status_code == 409


def test_payment_budget_cancel_or_increase(client, asha, merchants, categories, sql):
    food = budget(client, asha, 1_000, categories["Food"])
    quote = client.post("/payments/quote", headers=asha["headers"], json={
        "recipient_phone": SWIGGY, "amount_paise": 1_500}).json()
    assert quote["category_name"] == "Food"
    assert quote["budgets_exceeded"][0]["budget_id"] == food["id"]
    r = pay(client, asha, 1_500, key="over-budget-1")
    assert r.status_code == 409
    assert money(client, asha) == (100_000, 0)
    assert sql("SELECT count(*) FROM transactions WHERE type = 'PAYMENT'")[0][0] == 0
    ok = pay(client, asha, 1_500, key="over-budget-1",
             budget_increases=increase(food["id"], 2_000))
    assert ok.status_code == 201 and ok.json()["payment"]["status"] == "PENDING"
    assert budgets_of(client, asha)["Food"]["reserved_paise"] == 1_500
    assert alerts(sql) == []  # nothing is spent yet
    settle()
    assert budgets_of(client, asha)["Food"]["spent_paise"] == 1_500
    assert alerts(sql) == []  # 75% of the new limit
    assert "Approved for payment TXN" in sql("SELECT reason FROM budget_changes")[0][0]


def test_insufficient_funds_never_raises_a_limit(client, asha, merchants, sql):
    overall = budget(client, asha, 1_000)
    r = pay(client, asha, 500_000,
            budget_increases=increase(overall["id"], 900_000))
    assert r.json()["payment"]["failure_reason"] == "INSUFFICIENT_FUNDS"
    assert budgets_of(client, asha)["Overall"]["limit_paise"] == 1_000


def test_failed_payment_frees_the_reservation(client, asha, merchants, sql):
    budget(client, asha, 20_000)
    pay(client, asha, 10_013)
    assert budgets_of(client, asha)["Overall"]["reserved_paise"] == 10_013
    settle()
    after = budgets_of(client, asha)["Overall"]
    assert (after["spent_paise"], after["reserved_paise"]) == (0, 0)
    assert alerts(sql) == []


def test_alert_after_a_successful_payment(client, asha, merchants, sql):
    budget(client, asha, 1_000)
    pay(client, asha, 950)
    assert alerts(sql) == []
    settle()
    assert alerts(sql) == ["BUDGET_90"]


def test_recategorizing_over_a_budget_notifies(client, asha, merchants, categories, sql):
    budget(client, asha, 100, categories["Shopping"])
    ref = pay(client, asha, 500).json()["payment"]["txn_ref"]
    settle()
    client.patch(f"/payments/{ref}/category", headers=asha["headers"],
                 json={"category_id": categories["Shopping"]})
    assert alerts(sql) == ["BUDGET_EXCEEDED"]


# ---------------------------------------------------------------- concurrency

def test_pending_payments_cannot_jointly_pass_a_budget(client, asha, merchants, sql):
    budget(client, asha, 1_000)
    codes = race(f"SELECT id FROM accounts WHERE id = {asha['account']} FOR UPDATE",
                 lambda: pay(client, asha, 400), 10)
    assert codes.count(201) == 2 and codes.count(409) == 8
    assert money(client, asha) == (100_000, 800)


def test_parallel_cash_cannot_pass_a_budget(client, asha, sql):
    budget(client, asha, 1_000)
    codes = race("SELECT id FROM users FOR UPDATE",
                 lambda: add_cash(client, asha, 400), 10)
    assert codes.count(201) == 2 and codes.count(409) == 8


def test_parallel_settlements_do_not_miss_an_alert(client, asha, merchants, sql,
                                                    monkeypatch):
    budget(client, asha, 1_000)
    add_cash(client, asha, 700)
    # Different accounts and receivers, so account row locks do not serialize them.
    spare = new_account(client, asha["headers"], "Spare")["id"]
    assert topup(client, asha["headers"], spare, 1_000).status_code == 201
    pay(client, asha, 60, to=SWIGGY)
    pay(client, asha, 60, to=UBER, account_id=spare)  # only both together cross 80%

    # Try to make both workers total the spending before either commits. The
    # per-user lock must prevent that, so the barrier times out instead.
    barrier = threading.Barrier(2)
    real_usage = budgets_service.usage

    def slow_usage(*args, **kwargs):
        result = real_usage(*args, **kwargs)
        try:
            barrier.wait(timeout=2)
        except threading.BrokenBarrierError:
            pass
        return result

    monkeypatch.setattr(budgets_service, "usage", slow_usage)
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(settle) for _ in range(2)]
        assert {j.result(timeout=30)[1] for j in jobs} == {"SUCCESS"}
    assert alerts(sql) == ["BUDGET_80"]


# ---------------------------------------------------------------- seed

def test_seed_is_repeatable(sql):
    with Session(engine) as db:
        assert all(created for *_, created in seed(db))
        assert not any(created for *_, created in seed(db))
    assert sql("SELECT count(*) FROM users WHERE role = 'MERCHANT'")[0][0] == len(MERCHANTS)
