"""Phase 5B: asking about spending, and the monthly summary.

No test calls the real API: a fake server stands in for Gemini.
"""
import json
from datetime import date

import httpx2
import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import engine
from app.ml import check_questions
from app.ml.text import redact_question
from app.seed import seed
from app.services import ask as questions
from app.services import summaries
from app.services.common import today_ist
from tests import test_phase5
from tests.conftest import race
from tests.test_payments import make_user, settle
from tests.test_phase3 import SWIGGY, UBER, add_cash, budget, pay

TODAY = date(2026, 10, 15)  # a Thursday; the app is told this is today
FOOD, TRANSPORT, SHOPPING = "Food", "Transportation", "Shopping"
gemini = test_phase5.gemini  # the fixture with the fake Gemini server


def reply(payload):
    """What the Interactions API returns when the model answers with `payload`."""
    return 200, {"status": "completed", "steps": [
        {"type": "model_output",
         "content": [{"type": "text", "text": json.dumps(payload)}]}]}


def form(intent="total", category="All", period="this_month", month=0, year=0,
         source="all", search=""):
    return {"intent": intent, "category": category, "period": period,
            "month": month, "year": year, "source": source, "search": search}


def ask(client, user, question="how much did I spend?"):
    return client.post("/insights/ask", headers=user["headers"],
                       json={"question": question})


def summary(client, user, month="2026-10", write=False):
    method = client.post if write else client.get
    return method(f"/insights/summary?month={month}", headers=user["headers"])


@pytest.fixture
def fixed_today(monkeypatch):
    monkeypatch.setattr(questions, "today_ist", lambda: TODAY)
    monkeypatch.setattr(summaries, "today_ist", lambda: TODAY)


@pytest.fixture
def asha(client):
    return make_user(client, "asha@example.com", "9000000001")


@pytest.fixture
def ids(client, asha):
    rows = client.get("/categories", headers=asha["headers"]).json()
    return {c["name"]: c["id"] for c in rows}


@pytest.fixture
def spend(client, ids):
    def add(user, rupees, category, day, description="thing"):
        r = add_cash(client, user, rupees * 100, description, spent_on=day,
                     category_id=ids[category])
        assert r.status_code == 201, r.text
    return add


@pytest.fixture
def history(asha, spend, fixed_today):
    """October (so far): Rs 900. September: Rs 1,000, of which Rs 700 by the 15th."""
    spend(asha, 500, FOOD, "2026-10-02", "dinner with Meera")
    spend(asha, 100, FOOD, "2026-10-14", "coca cola")
    spend(asha, 300, TRANSPORT, "2026-10-15", "ola ride")
    spend(asha, 400, FOOD, "2026-09-05", "groceries")
    spend(asha, 300, SHOPPING, "2026-09-15", "shirt")
    spend(asha, 300, SHOPPING, "2026-09-25", "shoes")


def usage(sql):
    return [r[0] for r in sql("SELECT purpose FROM llm_usage ORDER BY id")]


# ------------------------------------------------------------------ small pieces

@pytest.mark.parametrize("question, sent", [
    ("food spend last 30 days?", "food spend last 30 days?"),
    ("spent in October 2025", "spent in October 2025"),
    ("what did I pay 9000000001", "what did I pay"),
    ("paid +91 98765 43210 how much", "paid + how much"),
    ("paid asha@okbank how much", "paid how much"),
    ("ref TXN20261001AB12 amount", "ref amount"),
    ("mail me@example.com", "mail"),
])
def test_identifiers_are_removed_from_questions(question, sent):
    assert redact_question(question) == sent


@pytest.mark.parametrize("period, today, first, last", [
    ("today", TODAY, "2026-10-15", "2026-10-15"),
    ("yesterday", date(2026, 1, 1), "2025-12-31", "2025-12-31"),
    ("this_week", TODAY, "2026-10-12", "2026-10-15"),
    ("this_week", date(2026, 10, 12), "2026-10-12", "2026-10-12"),
    ("last_week", TODAY, "2026-10-05", "2026-10-11"),
    ("this_month", TODAY, "2026-10-01", "2026-10-15"),
    ("not_said", TODAY, "2026-10-01", "2026-10-15"),
    ("last_month", TODAY, "2026-09-01", "2026-09-30"),
    ("last_month", date(2026, 1, 10), "2025-12-01", "2025-12-31"),
    ("last_month", date(2028, 3, 31), "2028-02-01", "2028-02-29"),
    ("last_30_days", TODAY, "2026-09-16", "2026-10-15"),
    ("this_year", TODAY, "2026-01-01", "2026-10-15"),
    ("all_time", TODAY, "2000-01-01", "2026-10-15"),
])
def test_the_app_works_out_the_dates(period, today, first, last):
    start, end, _ = questions.date_range(
        questions.SearchForm(**form(period=period)), today)
    assert (start.isoformat(), end.isoformat()) == (first, last)


@pytest.mark.parametrize("month, year, first, last", [
    (9, 0, "2026-09-01", "2026-09-30"),
    (10, 0, "2026-10-01", "2026-10-31"),
    (11, 0, "2025-11-01", "2025-11-30"),  # November 2026 has not begun
    (12, 2024, "2024-12-01", "2024-12-31"),
])
def test_a_named_month_without_a_year_is_the_latest_one(month, year, first, last):
    search = questions.SearchForm(**form(period="named_month", month=month, year=year))
    start, end, _ = questions.date_range(search, TODAY)
    assert (start.isoformat(), end.isoformat()) == (first, last)


# --------------------------------------------------------------------------- ask

def test_asking_needs_a_key(client, asha, sql):
    r = ask(client, asha)
    assert (r.status_code, r.json()["code"]) == (503, "AI_NOT_CONFIGURED")
    assert usage(sql) == []


def test_only_the_question_is_sent(client, asha, history, gemini, sql):
    gemini.reply = reply(form(category=FOOD))
    r = ask(client, asha, "food spend? call 9000000001 or me@upi")
    assert r.status_code == 200, r.text
    [body] = gemini.sent
    assert body["input"] == 'Question: "food spend? call or"'
    assert body["store"] is False
    assert body["response_format"]["schema"]["required"] == list(form())
    everything = json.dumps(body)
    for private in ("Meera", "dinner", "9000000001", "60000", "Asha"):
        assert private not in everything
    assert usage(sql) == ["QUESTION"]


def test_total_for_a_category_and_period(client, asha, history, gemini):
    gemini.reply = reply(form(category=FOOD))
    body = ask(client, asha).json()
    assert body["answer"] == "You spent Rs 600.00 across 2 expenses."
    assert body["understood"] == (
        "total spent · Food · this month · 1 Oct 2026 to 15 Oct 2026 · "
        "cash and digital")
    gemini.reply = reply(form(category=FOOD, period="last_month"))
    assert ask(client, asha).json()["answer"] == \
        "You spent Rs 400.00 across 1 expense."


def test_no_period_means_this_month_and_says_so(client, asha, history, gemini):
    gemini.reply = reply(form(period="not_said"))
    body = ask(client, asha).json()
    assert body["answer"] == "You spent Rs 900.00 across 3 expenses."
    assert "this month (no period given)" in body["understood"]


def test_spending_by_category(client, asha, history, gemini):
    gemini.reply = reply(form("by_category", period="all_time"))
    body = ask(client, asha).json()
    assert body["answer"] == "You spent Rs 1,900.00 in total."
    assert body["rows"] == [
        {"label": FOOD, "amount_paise": 100_000},
        {"label": SHOPPING, "amount_paise": 60_000},
        {"label": TRANSPORT, "amount_paise": 30_000}]
    assert body["understood"] == \
        "spending by category · all time · cash and digital"


def test_top_category_ignores_a_category_filter(client, asha, history, gemini):
    gemini.reply = reply(form("top_category", category=TRANSPORT))
    body = ask(client, asha).json()
    assert body["answer"] == "Food cost the most: Rs 600.00 of Rs 900.00 (67%)."
    assert "Transportation" not in body["understood"]


def test_a_tie_names_every_leader(client, asha, spend, fixed_today, gemini):
    spend(asha, 100, FOOD, "2026-10-01")
    spend(asha, 100, SHOPPING, "2026-10-01")
    gemini.reply = reply(form("top_category"))
    assert ask(client, asha).json()["answer"] == \
        "Food and Shopping cost the most, Rs 100.00 each."


def test_largest_expense(client, asha, history, gemini):
    gemini.reply = reply(form("largest", period="this_year"))
    assert ask(client, asha).json()["answer"] == (
        "Your largest expense was Rs 500.00 on 2 Oct 2026, in Food: "
        "dinner with Meera.")


def test_search_matches_whole_words_only(client, asha, history, gemini):
    gemini.reply = reply(form(search="Ola"))
    body = ask(client, asha).json()
    assert body["answer"] == "You spent Rs 300.00 across 1 expense."  # not "cola"
    assert 'matching "ola"' in body["understood"]


@pytest.mark.parametrize("search", [".*", "a|b", "(", "'; DROP TABLE users; --"])
def test_search_text_is_never_a_pattern_or_sql(client, asha, history, gemini,
                                               search, sql):
    gemini.reply = reply(form(search=search))
    body = ask(client, asha).json()
    assert "Rs 900.00" not in body["answer"]  # must not turn into "everything"
    assert sql("SELECT count(*) FROM users")[0][0] == 1


def test_digital_cash_and_payee_names(client, asha, history, gemini, monkeypatch):
    monkeypatch.setattr(questions, "today_ist", today_ist)  # the real date
    with Session(engine) as db:
        seed(db)
    assert pay(client, asha, 25_000, to=SWIGGY).status_code == 201
    settle()
    assert pay(client, asha, 7_000, to=UBER).status_code == 201  # stays pending
    gemini.reply = reply(form(search="swiggy", period="all_time", source="digital"))
    body = ask(client, asha).json()
    assert body["answer"] == "You spent Rs 250.00 across 1 expense."
    assert body["understood"].endswith("digital only")
    gemini.reply = reply(form(period="all_time", source="digital"))
    assert ask(client, asha).json()["answer"] == \
        "You spent Rs 250.00 across 1 expense."  # the pending payment is not spent
    gemini.reply = reply(form("largest", period="all_time", source="digital"))
    assert ask(client, asha).json()["answer"].endswith("in Food: Swiggy (demo).")
    gemini.reply = reply(form(period="all_time", source="cash"))
    assert ask(client, asha).json()["answer"] == \
        "You spent Rs 1,900.00 across 6 expenses."


def test_nobody_elses_expenses_are_counted(client, asha, history, spend, gemini):
    ravi = make_user(client, "ravi@example.com", "9000000002")
    spend(ravi, 50, FOOD, "2026-10-03")
    gemini.reply = reply(form(period="all_time"))
    assert ask(client, ravi).json()["answer"] == \
        "You spent Rs 50.00 across 1 expense."


@pytest.mark.parametrize("intent", ["total", "by_category", "top_category",
                                    "largest"])
def test_nothing_found(client, asha, gemini, intent):
    gemini.reply = reply(form(intent))
    body = ask(client, asha).json()
    assert body["answer"] == "I found no expenses that match."
    assert body["rows"] == []


def test_unsupported_questions_are_declined(client, asha, history, gemini):
    gemini.reply = reply(form("unsupported"))
    body = ask(client, asha, "will I save money next month?").json()
    assert body["answered"] is False
    assert body["understood"] is None
    assert body["answer"].startswith("I can answer questions about your spending")


@pytest.mark.parametrize("bad", [
    form(intent="delete_everything"), form(category="Bribes"),
    form(period="named_month"), form(month=13), form(source="all'--"),
    form(search="x" * 41), {"intent": "total"}, [], "text", 5,
])
def test_a_form_that_breaks_the_rules_is_not_used(client, asha, history, gemini, bad):
    gemini.reply = reply(bad)
    r = ask(client, asha)
    assert (r.status_code, r.json()["code"]) == (503, "AI_UNREADABLE")
    gemini.reply = reply(form())  # one odd answer does not switch the AI off
    assert ask(client, asha).status_code == 200


@pytest.mark.parametrize("broken", [
    httpx2.ReadTimeout("slow"), httpx2.ConnectError("offline"),
    (500, "boom"), (429, {"error": "quota"}), (200, "not json"), (200, {}),
])
def test_when_the_service_fails_it_rests(client, asha, gemini, broken, sql):
    gemini.reply = broken
    r = ask(client, asha)
    assert (r.status_code, r.json()["code"]) == (503, "AI_UNAVAILABLE")
    gemini.reply = reply(form())
    assert ask(client, asha).json()["code"] == "AI_UNAVAILABLE"
    assert len(gemini.requests) == 1  # no second call during the rest
    assert usage(sql) == ["QUESTION"]  # and the refused one was not counted


@pytest.mark.parametrize("question, status", [
    ("", 422), ("  ab  ", 422), ("x" * 201, 422), ("me@example.com", 422),
])
def test_bad_questions_are_refused_before_any_call(client, asha, gemini, question,
                                                   status, sql):
    assert ask(client, asha, question).status_code == status
    assert gemini.requests == [] and usage(sql) == []


def test_asking_needs_a_login(client, gemini):
    r = client.post("/insights/ask", json={"question": "how much?"})
    assert r.status_code == 401
    assert client.get("/insights/summary").status_code == 401
    assert gemini.requests == []


def test_each_user_has_a_daily_limit(client, asha, gemini, monkeypatch, sql):
    monkeypatch.setattr(get_settings(), "llm_user_daily_limit", 2)
    gemini.reply = reply(form())
    assert [ask(client, asha).status_code for _ in range(3)] == [200, 200, 429]
    ravi = make_user(client, "ravi@example.com", "9000000002")
    assert ask(client, ravi).status_code == 200
    assert len(gemini.requests) == 3
    sql("UPDATE llm_usage SET created_at = now() - interval '2 days'")
    assert ask(client, asha).status_code == 200  # a new day


def test_the_whole_app_has_a_daily_limit(client, asha, gemini, monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_daily_limit", 1)
    gemini.reply = reply(form())
    ravi = make_user(client, "ravi@example.com", "9000000002")
    assert ask(client, asha).status_code == 200
    r = ask(client, ravi)
    assert (r.status_code, r.json()["code"]) == (429, "AI_LIMIT")


def test_parallel_questions_cannot_pass_the_limit(client, asha, gemini, monkeypatch,
                                                  sql):
    monkeypatch.setattr(get_settings(), "llm_user_daily_limit", 3)
    gemini.reply = reply(form())
    codes = race("SELECT 1 FROM users FOR UPDATE", lambda: ask(client, asha), 6)
    assert sorted(codes) == [200, 200, 200, 429, 429, 429]
    assert len(gemini.requests) == 3 and len(usage(sql)) == 3


@pytest.mark.parametrize("feature", ["ask", "summary"])
def test_no_lock_is_held_while_waiting_for_the_ai(client, asha, history, gemini,
                                                  feature):
    seen = []

    def check():
        try:
            with engine.begin() as conn:
                conn.execute(text("SELECT 1 FROM users FOR UPDATE NOWAIT"))
                seen.append(conn.execute(text(
                    "SELECT count(*) FROM llm_usage")).scalar())
                seen.append(conn.execute(text(
                    "SELECT count(*) FROM pg_stat_activity "
                    "WHERE datname = current_database() "
                    "AND state = 'idle in transaction'")).scalar())
        except OperationalError as exc:
            seen.append(exc)

    gemini.on_request = check
    gemini.reply = reply(form() if feature == "ask"
                         else {"sentences": ["You spent Rs 900.00."]})
    r = ask(client, asha) if feature == "ask" else summary(client, asha, write=True)
    assert r.status_code == 200, r.text
    assert seen == [1, 0]  # counted and committed; no transaction left open


# ----------------------------------------------------------------------- summary

def test_summary_without_ai(client, asha, history, sql):
    body = summary(client, asha).json()
    assert body["written_by"] == "APP" and body["ai_available"] is False
    assert body["period"] == "1 to 15 October 2026"
    assert body["month_complete"] is False
    # So far this month is compared with the SAME days of September.
    assert body["previous_period"] == "1 to 15 September 2026"
    assert (body["total_paise"], body["previous_total_paise"]) == (90_000, 70_000)
    assert body["sentences"] == [
        "So far in October 2026 you have spent Rs 900.00, across 3 expenses.",
        "That is Rs 200.00 (29%) more than for 1 to 15 September 2026 (Rs 700.00).",
        "Food was the biggest category: Rs 600.00, 67% of the total.",
        "Transportation rose the most, by Rs 300.00.",
        "Digital payments came to Rs 0.00 and cash to Rs 900.00.",
    ]
    assert body["categories"] == [
        {"name": FOOD, "amount_paise": 60_000, "previous_amount_paise": 40_000},
        {"name": TRANSPORT, "amount_paise": 30_000, "previous_amount_paise": 0}]
    assert usage(sql) == []


def test_a_finished_month_is_compared_in_full(client, asha, history):
    body = summary(client, asha, "2026-09").json()
    assert body["month_complete"] is True
    assert body["period"] == "1 to 30 September 2026"
    assert body["previous_period"] == "1 to 31 August 2026"
    assert body["sentences"][:2] == [
        "You spent Rs 1,000.00 in September 2026, across 3 expenses.",
        "There is no spending for 1 to 31 August 2026 to compare with."]


@pytest.mark.parametrize("today, previous", [
    (date(2026, 3, 31), "1 to 28 February 2026"),
    (date(2026, 10, 1), "1 September 2026"),
    (date(2026, 10, 31), "1 to 30 September 2026"),
])
def test_comparison_days_at_month_edges(client, asha, monkeypatch, today, previous):
    monkeypatch.setattr(summaries, "today_ist", lambda: today)
    body = summary(client, asha, f"{today:%Y-%m}").json()
    assert body["previous_period"] == previous


def test_less_spending_and_the_same_spending(client, asha, spend, fixed_today):
    spend(asha, 200, FOOD, "2026-08-10")
    spend(asha, 100, FOOD, "2026-09-10")
    spend(asha, 100, FOOD, "2026-10-10")
    less = summary(client, asha, "2026-09").json()["sentences"][1]
    assert less.startswith("That is Rs 100.00 (50%) less than")
    assert summary(client, asha).json()["sentences"][1] == \
        "That is the same as for 1 to 15 September 2026."


def test_summary_reports_budgets(client, asha, history, ids):
    budget(client, asha, 50_000, ids[FOOD], "2026-10")       # 600 of 500
    budget(client, asha, 30_000, ids[TRANSPORT], "2026-10")  # 300 of 300
    budget(client, asha, 100_000, None, "2026-10")           # 900 of 1000
    budget(client, asha, 100_000, ids[SHOPPING], "2026-10")  # nothing used
    lines = summary(client, asha).json()["sentences"]
    assert "Food budget: over, Rs 600.00 of Rs 500.00 used." in lines
    assert ("Transportation budget: limit reached, Rs 300.00 of Rs 300.00 used."
            in lines)
    assert "Overall budget: near the limit, Rs 900.00 of Rs 1,000.00 used." in lines
    assert not any(line.startswith("Shopping budget") for line in lines)


def test_all_budgets_within(client, asha, history):
    budget(client, asha, 500_000, None, "2026-10")
    assert summary(client, asha).json()["sentences"][-1] == \
        "All your budgets for the month are within their limits."


def test_empty_month_is_never_sent_to_the_ai(client, asha, gemini, fixed_today, sql):
    body = summary(client, asha, write=True).json()
    assert body["sentences"] == [
        "No expenses are recorded for October 2026 so far."]
    assert body["written_by"] == "APP" and body["note"]
    assert gemini.requests == [] and usage(sql) == []


def test_summary_belongs_to_one_user(client, asha, history):
    ravi = make_user(client, "ravi@example.com", "9000000002")
    assert summary(client, ravi).json()["total_paise"] == 0


def test_writing_needs_a_key(client, asha, history):
    r = summary(client, asha, write=True)
    assert (r.status_code, r.json()["code"]) == (503, "AI_NOT_CONFIGURED")


GOOD = ["So far in October you spent Rs 900.00 on 3 expenses.",
        "That is Rs 200 more than from 1 to 15 September 2026.",
        "Food was the largest at Rs 600.00, 67% of the total."]


def test_ai_summary_is_saved_and_reused(client, asha, history, gemini, sql, spend):
    gemini.reply = reply({"sentences": GOOD})
    body = summary(client, asha, write=True).json()
    assert body["written_by"] == "AI" and body["sentences"] == GOOD
    assert body["note"] is None
    assert summary(client, asha, write=True).json()["written_by"] == "AI"
    assert summary(client, asha).json()["sentences"] == GOOD
    assert len(gemini.requests) == 1 and usage(sql) == ["SUMMARY"]
    # New spending: the old wording would be wrong, so it is no longer shown.
    spend(asha, 10, FOOD, "2026-10-15")
    assert summary(client, asha).json()["written_by"] == "APP"
    gemini.reply = reply({"sentences": ["You spent Rs 910.00."]})
    assert summary(client, asha, write=True).json()["written_by"] == "AI"
    assert len(gemini.requests) == 2
    assert sql("SELECT count(*) FROM monthly_summaries")[0][0] == 2


def test_another_model_writes_its_own_summary(client, asha, history, gemini,
                                              monkeypatch):
    gemini.reply = reply({"sentences": GOOD})
    summary(client, asha, write=True)
    monkeypatch.setattr(get_settings(), "llm_model", "another-model")
    assert summary(client, asha).json()["written_by"] == "APP"


def test_the_ai_gets_totals_but_no_descriptions_or_names(client, asha, history,
                                                         gemini, ids):
    budget(client, asha, 500_000, ids[FOOD], "2026-10")
    gemini.reply = reply({"sentences": GOOD})
    summary(client, asha, write=True)
    [body] = gemini.sent
    figures = json.loads(body["input"].removeprefix("Figures: "))
    assert figures["total"] == "Rs 900.00"
    assert figures["categories"][0]["name"] == FOOD
    assert figures["budgets"][0]["state"] == "within"
    assert body["store"] is False
    everything = json.dumps(body)
    for private in ("Meera", "cola", "ola ride", "Asha", "asha@", "9000000001",
                    "_paise"):
        assert private not in everything


@pytest.mark.parametrize("sentences", [
    ["You spent Rs 950.00."],                          # a number nobody gave
    ["You spent Rs 900.00, about 31% more."],          # a wrong percentage
    ["You spent Rs 900.50."],
    ["Shopping was your biggest cost."],               # no shopping this month
    ["entertainment was low."],
    ["a"] * 7, [], [""], ["x" * 301], [5], "Rs 900.00", None,
])
def test_unfaithful_text_is_replaced(client, asha, history, gemini, sql, sentences):
    gemini.reply = reply({"sentences": sentences})
    body = summary(client, asha, write=True).json()
    assert body["written_by"] == "APP"
    assert body["note"] == summaries.REJECTED
    assert body["sentences"][0].startswith("So far in October 2026")
    assert sql("SELECT count(*) FROM monthly_summaries")[0][0] == 0
    gemini.reply = reply({"sentences": GOOD})  # no rest period after a bad text
    assert summary(client, asha, write=True).json()["written_by"] == "AI"


def test_a_failed_summary_saves_nothing(client, asha, history, gemini, sql):
    gemini.reply = httpx2.ReadTimeout("slow")
    r = summary(client, asha, write=True)
    assert (r.status_code, r.json()["code"]) == (503, "AI_UNAVAILABLE")
    assert sql("SELECT count(*) FROM monthly_summaries")[0][0] == 0
    assert summary(client, asha).json()["written_by"] == "APP"


def test_questions_and_summaries_share_the_limit(client, asha, history, gemini,
                                                 monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_user_daily_limit", 1)
    gemini.reply = reply(form())
    assert ask(client, asha).status_code == 200
    assert summary(client, asha, write=True).json()["code"] == "AI_LIMIT"
    assert summary(client, asha).status_code == 200  # the app's own still works


def test_insight_calls_use_their_own_timeout(client, asha, history, gemini,
                                             monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_insight_timeout_seconds", 7.0)
    gemini.reply = reply(form())
    ask(client, asha)
    assert gemini.requests[0].extensions["timeout"]["read"] == 7.0


# ------------------------------------------------------------------- check tool

def test_the_question_set_uses_allowed_values():
    names = {"All", "Food", "Transportation", "Shopping", "Utilities",
             "Entertainment", "Transfers", "Uncategorized"}
    rows = check_questions.load()
    assert len(rows) == len({r["question"] for r in rows}) == 27
    for row in rows:
        assert row["intent"] in questions.INTENTS
        assert row["category"] in names | {""}
        assert row["period"] in (*questions.PERIODS, "")
        assert row["source"] in (*questions.SOURCES, "")


def test_the_check_tool_counts_right_and_wrong_readings(gemini, capsys):
    gemini.reply = reply(form(category=FOOD, period="last_month"))
    check_questions.main(["--limit", "2", "--pause", "0"])
    out = capsys.readouterr().out
    assert "period last_month (expected today)" in out
    assert "1 of 2 answered questions were read correctly" in out
    gemini.reply = (500, "boom")
    check_questions.main(["--limit", "1", "--pause", "0"])
    assert "(1 got no answer)" in capsys.readouterr().out


def test_the_check_tool_needs_a_key():
    with pytest.raises(SystemExit, match="GEMINI_API_KEY"):
        check_questions.main([])
