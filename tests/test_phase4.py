"""History search, notifications, dashboard figures and the CSV report."""
import csv
import io
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import update
from sqlalchemy.orm import Session

from app.db import engine
from app.models import User
from app.seed import seed
from app.services import dashboard
from app.services.common import month_start, today_ist
from app.services.settlement import settle_next
from tests.test_payments import RAVI, make_user, pay, settle

ASHA, SWIGGY = "9000000001", "8000000001"
TODAY = today_ist()
MONTH = f"{TODAY:%Y-%m}"


@pytest.fixture
def asha(client):
    return make_user(client, "asha@example.com", ASHA)


@pytest.fixture
def ravi(client):
    return make_user(client, "ravi@example.com", RAVI)


@pytest.fixture
def merchants():
    with Session(engine) as db:
        seed(db)


def send(client, user, amount, to=RAVI, **extra):
    r = pay(client, user, amount, to=to, **extra)
    assert r.status_code == 201, r.text
    return r.json()["payment"]["txn_ref"]


def paid(client, user, amount, to=RAVI, **extra):
    """A payment that has completed."""
    ref = send(client, user, amount, to=to, **extra)
    assert settle() == (ref, "SUCCESS")
    return ref


def cash(client, user, amount, description="lunch", **extra):
    r = client.post("/cash-expenses", headers=user["headers"], json={
        "amount_paise": amount, "description": description, **extra})
    assert r.status_code == 201, r.text
    return r.json()


def get(client, user, path, **params):
    r = client.get(path, headers=user["headers"], params=params)
    assert r.status_code == 200, r.text
    return r.json()


def history(client, user, **params):
    return get(client, user, "/transactions", **params)


def refs(page):
    return [i["txn_ref"] for i in page["items"]]


@pytest.mark.parametrize("method, path", [
    ("get", "/transactions"), ("get", "/merchants"), ("get", "/notifications"),
    ("patch", "/notifications/1/read"), ("post", "/notifications/read-all?up_to=1"),
    ("get", "/dashboard/summary"), ("get", "/dashboard/categories"),
    ("get", "/dashboard/trends"), ("get", "/reports/expenses.csv"),
])
def test_new_endpoints_need_a_login(client, method, path):
    assert getattr(client, method)(path).status_code == 401


# ---------------------------------------------------------------- history

def test_history_shows_each_side_only_what_it_should(client, asha, ravi):
    done = paid(client, asha, 2_000, description="movie tickets")
    waiting = send(client, asha, 3_019)

    mine = history(client, asha)
    assert refs(mine)[:2] == [waiting, done]  # newest first
    row = mine["items"][1]
    assert (row["direction"], row["counterparty_name"], row["category_name"]) == (
        "SENT", "Ravi", "Entertainment")
    assert mine["items"][2]["direction"] == "ADDED"  # the opening top-up
    assert mine["items"][2]["counterparty_name"] == "Simulated top-up"

    theirs = history(client, ravi)
    assert waiting not in refs(theirs)  # the money has not arrived
    received = theirs["items"][0]
    assert (received["txn_ref"], received["direction"],
            received["counterparty_name"]) == (done, "RECEIVED", "Asha")
    assert received["category_name"] is None and received["category_id"] is None


def test_history_hides_other_peoples_transactions(client, asha, ravi):
    paid(client, asha, 2_000)
    mira = make_user(client, "mira@example.com", "9000000003", balance=0)
    assert history(client, mira) == {"items": [], "next_cursor": None}


def test_history_filters(client, asha, ravi, merchants):
    food = paid(client, asha, 5_000, to=SWIGGY, description="Dinner order")
    rent = paid(client, asha, 40_000, description="rent share")
    failed = send(client, asha, 500_000)  # more than the balance
    incoming = paid(client, ravi, 700, to=ASHA)
    food_id = history(client, asha, q="swiggy")["items"][0]["category_id"]

    def found(**params):
        return refs(history(client, asha, **params))

    assert found(status="FAILED") == [failed]
    assert found(direction="RECEIVED") == [incoming]
    assert found(direction="SENT") == [failed, rent, food]
    assert len(found(direction="ADDED")) == 1
    assert found(category=food_id) == [food]
    assert found(min=5_000, max=40_000) == [rent, food]
    assert found(q="SWIG") == [food]              # name, any capital letters
    assert found(q="rent sh") == [rent]           # description
    assert found(q=failed[-8:]) == [failed]       # part of a transaction ID
    assert found(q="ravi") == [incoming, failed, rent]
    assert found(q="ravi", status="SUCCESS", min=1_000) == [rent]
    # A category is private: it never matches money you received.
    transfers = next(c["id"] for c in get(client, asha, "/categories")
                     if c["name"] == "Transfers")
    assert incoming not in found(category=transfers)


def test_search_treats_wildcards_as_ordinary_text(client, asha, ravi):
    percent = paid(client, asha, 100, description="100% cotton")
    paid(client, asha, 200, description="plain_text")
    paid(client, asha, 300, description="plainXtext")

    def found(q):
        return refs(history(client, asha, q=q))

    assert found("%") == [percent]
    assert len(found("plain_")) == 1
    assert found("\\") == []
    assert found("'; DROP TABLE users; --") == []


def test_history_date_filter_uses_india_dates(client, asha, ravi, sql):
    ref = send(client, asha, 500)
    # 20:00 UTC on 9 March is 01:30 on 10 March in India.
    sql("UPDATE transactions SET created_at = '2026-03-09 20:00:00+00' "
        "WHERE txn_ref = :ref", ref=ref)
    on_10 = history(client, asha, **{"from": "2026-03-10", "to": "2026-03-10"})
    assert refs(on_10) == [ref]
    assert history(client, asha, to="2026-03-09")["items"] == []
    assert ref not in refs(history(client, asha, **{"from": "2026-03-11"}))


def test_history_pages_do_not_repeat_when_new_rows_arrive(client, asha, ravi):
    made = [send(client, asha, 100 + n) for n in range(5)]
    first = history(client, asha, limit=2, direction="SENT")
    assert refs(first) == [made[4], made[3]] and first["next_cursor"] == made[3]
    send(client, asha, 900)  # arrives while the user is reading
    second = history(client, asha, limit=2, direction="SENT",
                     cursor=first["next_cursor"])
    third = history(client, asha, limit=2, direction="SENT",
                    cursor=second["next_cursor"])
    assert refs(second) + refs(third) == [made[2], made[1], made[0]]
    assert third["next_cursor"] is None


def test_exact_last_page_has_no_cursor(client, asha, ravi):
    send(client, asha, 100)
    assert history(client, asha, limit=2)["next_cursor"] is None  # top-up + payment


def test_cursor_must_be_a_transaction_you_can_see(client, asha, ravi):
    hidden = send(client, asha, 100)  # pending: Ravi cannot see it
    for cursor in (hidden, "TXN00000000UNKNOWN"):
        r = client.get("/transactions", headers=ravi["headers"],
                       params={"cursor": cursor})
        assert r.status_code == 422 and r.json()["code"] == "INVALID_CURSOR"


@pytest.mark.parametrize("params", [
    {"from": "2026-05-02", "to": "2026-05-01"}, {"min": 10, "max": 5},
    {"min": -1}, {"limit": 0}, {"limit": 101}, {"status": "DONE"},
    {"to": "9999-12-31"}, {"q": "a\x00b"}, {"q": "a" * 101}, {"category": 0},
])
def test_bad_search_values_are_rejected(client, asha, params):
    r = client.get("/transactions", headers=asha["headers"], params=params)
    assert r.status_code == 422, r.text


def test_merchant_list(client, asha, merchants):
    rows = get(client, asha, "/merchants")
    assert len(rows) == 9
    assert rows[0] == {"full_name": "Swiggy (demo)", "phone": SWIGGY}
    assert all(set(r) == {"full_name", "phone"} for r in rows)


# ---------------------------------------------------------------- notifications

def test_reading_notifications(client, asha, ravi):
    paid(client, asha, 2_000)
    box = get(client, asha, "/notifications")
    assert box["unread_count"] == 2
    assert [n["type"] for n in box["items"]] == ["PAYMENT_SENT", "TOPUP_SUCCESS"]

    newest = box["items"][0]["id"]
    path = f"/notifications/{newest}/read"
    assert client.patch(path, headers=asha["headers"]).status_code == 204
    first_read = get(client, asha, "/notifications")["items"][0]["read_at"]
    assert client.patch(path, headers=asha["headers"]).status_code == 204
    after = get(client, asha, "/notifications")
    assert after["unread_count"] == 1
    assert after["items"][0]["read_at"] == first_read is not None
    unread = get(client, asha, "/notifications", unread_only=True)
    assert [n["type"] for n in unread["items"]] == ["TOPUP_SUCCESS"]


def test_cannot_read_someone_elses_notification(client, asha, ravi):
    theirs = get(client, ravi, "/notifications")["items"][0]["id"]
    r = client.patch(f"/notifications/{theirs}/read", headers=asha["headers"])
    assert r.status_code == 404
    client.post(f"/notifications/read-all?up_to={theirs}", headers=asha["headers"])
    assert get(client, ravi, "/notifications")["unread_count"] == 1


def test_read_all_leaves_unseen_notifications_unread(client, asha, ravi):
    seen = get(client, asha, "/notifications")["items"][0]["id"]
    paid(client, asha, 2_000)  # a new alert the user has not seen yet
    r = client.post(f"/notifications/read-all?up_to={seen}", headers=asha["headers"])
    assert r.status_code == 204
    box = get(client, asha, "/notifications")
    assert box["unread_count"] == 1 and box["items"][0]["read_at"] is None


# ---------------------------------------------------------------- dashboard

def test_new_user_sees_zeros(client):
    user = make_user(client, "asha@example.com", ASHA, balance=0, pin=None)
    summary = get(client, user, "/dashboard/summary")
    assert summary.pop("month") == MONTH
    assert set(summary.values()) == {0}
    assert get(client, user, "/dashboard/categories") == []
    points = get(client, user, "/dashboard/trends")["points"]
    assert len(points) == 6 and all(p["total_paise"] == 0 for p in points)


def test_summary_counts_the_right_money(client, asha, ravi, merchants):
    paid(client, asha, 5_000, to=SWIGGY)      # spending
    paid(client, asha, 10_000)                # spending (transfer)
    paid(client, ravi, 700, to=ASHA)          # income
    cash(client, asha, 1_500)                 # spending (cash)
    removed = cash(client, asha, 9_999)
    client.delete(f"/cash-expenses/{removed['id']}", headers=asha["headers"])
    send(client, asha, 500_000)               # failed: counts nowhere
    send(client, asha, 2_019)                 # pending: held, not spent

    s = get(client, asha, "/dashboard/summary")
    assert (s["income_paise"], s["expense_paise"], s["cash_paise"],
            s["digital_paise"]) == (700, 16_500, 1_500, 15_000)
    assert (s["balance_paise"], s["held_paise"], s["available_paise"]) == (
        85_700, 2_019, 83_681)
    assert (s["total_income_paise"], s["total_expense_paise"]) == (700, 16_500)

    # Every view of the same month must agree.
    by_category = get(client, asha, "/dashboard/categories")
    assert sum(c["total_paise"] for c in by_category) == 16_500
    assert [(c["name"], c["total_paise"]) for c in by_category] == [
        ("Transfers", 10_000), ("Food", 6_500)]
    food = by_category[1]
    assert (food["cash_paise"], food["digital_paise"], food["count"]) == (1_500, 5_000, 2)
    latest = get(client, asha, "/dashboard/trends")["points"][-1]
    assert (latest["cash_paise"], latest["digital_paise"]) == (1_500, 15_000)

    other = get(client, ravi, "/dashboard/summary")
    assert (other["income_paise"], other["expense_paise"]) == (10_000, 700)


def test_balance_adds_up_all_accounts(client, asha):
    wallet = client.post("/accounts", headers=asha["headers"],
                         json={"type": "WALLET", "nickname": "Pocket"}).json()
    client.post(f"/accounts/{wallet['id']}/topup", json={"amount_paise": 500},
                headers={**asha["headers"], "Idempotency-Key": str(uuid.uuid4())})
    assert get(client, asha, "/dashboard/summary")["balance_paise"] == 100_500


def test_summary_is_per_month(client, asha):
    cash(client, asha, 100, spent_on="2026-01-31")
    cash(client, asha, 200, spent_on="2026-02-01")
    january = get(client, asha, "/dashboard/summary", month="2026-01")
    assert january["expense_paise"] == 100
    assert january["total_expense_paise"] == 300
    february = get(client, asha, "/dashboard/categories", month="2026-02")
    assert [c["total_paise"] for c in february] == [200]


def test_income_month_uses_india_dates(client, asha, ravi, sql):
    ref = send(client, ravi, 700, to=ASHA)
    created = datetime(2026, 1, 31, 20, 0, tzinfo=timezone.utc)  # 1 Feb in India
    sql("UPDATE transactions SET created_at = :c, settle_after = :c "
        "WHERE txn_ref = :ref", c=created, ref=ref)
    with Session(engine) as db:
        assert settle_next(db, created + timedelta(seconds=10)) == (ref, "SUCCESS")
    for month, expected in (("2026-01", 0), ("2026-02", 700)):
        assert get(client, asha, "/dashboard/summary",
                   month=month)["income_paise"] == expected


def test_week_buckets_start_on_monday():
    assert dashboard._starts("week", 3, date(2026, 3, 1)) == [   # a Sunday
        date(2026, 2, 9), date(2026, 2, 16), date(2026, 2, 23)]
    assert dashboard._starts("week", 1, date(2026, 3, 2)) == [date(2026, 3, 2)]


def test_month_buckets_cross_the_year():
    assert dashboard._starts("month", 4, date(2026, 2, 28)) == [
        date(2025, 11, 1), date(2025, 12, 1), date(2026, 1, 1), date(2026, 2, 1)]


def test_weekly_and_monthly_trends(client, asha):
    monday = TODAY - timedelta(days=TODAY.weekday())
    cash(client, asha, 100, spent_on=str(monday))                       # this week
    cash(client, asha, 200, spent_on=str(monday - timedelta(days=1)))   # last Sunday
    cash(client, asha, 400, spent_on=str(monday - timedelta(days=7)))   # last Monday
    cash(client, asha, 800, spent_on=str(monday - timedelta(days=15)))  # too old

    weeks = get(client, asha, "/dashboard/trends", period="week", count=2)["points"]
    assert [(w["start"], w["total_paise"]) for w in weeks] == [
        (str(monday - timedelta(days=7)), 600), (str(monday), 100)]
    months = get(client, asha, "/dashboard/trends", count=3)["points"]
    assert sum(m["total_paise"] for m in months) == 1_500
    assert months[-1]["start"] == str(month_start(TODAY))


@pytest.mark.parametrize("params", [{"period": "day"}, {"count": 0}, {"count": 27}])
def test_bad_trend_values_are_rejected(client, asha, params):
    r = client.get("/dashboard/trends", headers=asha["headers"], params=params)
    assert r.status_code == 422


# ---------------------------------------------------------------- CSV report

def report(client, user, **params):
    r = client.get("/reports/expenses.csv", headers=user["headers"], params=params)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    assert r.content.startswith(b"\xef\xbb\xbf")
    return list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))


def test_csv_report(client, asha, ravi, merchants):
    ref = paid(client, asha, 5_007, to=SWIGGY, description="Dinner, \"special\"")
    entry = cash(client, asha, 1_200, "चाय coffee")
    cash(client, ravi, 999)  # someone else's spending

    rows = report(client, asha)
    assert rows[0] == ["Date", "Source", "Reference", "Paid to", "Description",
                       "Category", "Amount (Rs)"]
    assert sorted(rows[1:], key=lambda r: r[1]) == [
        [str(TODAY), "CASH", str(entry["id"]), "", "चाय coffee", "Food", "12.00"],
        [str(TODAY), "DIGITAL", ref, "Swiggy (demo)", 'Dinner, "special"', "Food",
         "50.07"]]
    assert len(report(client, asha, month="2020-01")) == 1  # header only


@pytest.mark.parametrize("text", ["=1+1", "+91 call", "-2+3", "@SUM(A1)"])
def test_csv_cannot_inject_spreadsheet_formulas(client, asha, text):
    cash(client, asha, 100, text)
    assert report(client, asha)[1][4] == "'" + text


def test_csv_protects_against_a_receivers_name_too(client, asha):
    make_user(client, "eve@example.com", RAVI, balance=0, pin=None)
    bad_name = '=HYPERLINK("http://bad.example")'
    with engine.begin() as conn:
        conn.execute(update(User).where(User.phone == RAVI).values(full_name=bad_name))
    paid(client, asha, 100)
    assert report(client, asha)[1][3] == "'" + bad_name


def test_expense_list_says_who_was_paid(client, asha, ravi):
    entry = cash(client, asha, 100, "lunch")
    paid(client, asha, 200)
    rows = {r["source"]: r for r in get(client, asha, "/expenses")}
    assert rows["CASH"]["payee"] is None
    assert rows["CASH"]["category_id"] == entry["category_id"]
    assert rows["DIGITAL"]["payee"] == "Ravi"
