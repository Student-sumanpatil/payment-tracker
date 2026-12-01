"""Phase 5: the trained model, the LLM fallback and their safeguards.

No test calls the real API: a fake server stands in for Gemini.
"""
import json
import logging

import httpx2
import pytest
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import engine
from app.ml import corrections, evaluate, model
from app.ml.text import clean_for_ai
from app.services import llm
from tests.test_payments import RAVI, make_user, settle
from tests.test_phase3 import add_cash, pay

UNSURE_TEXT = "quorvex blimsy"  # made-up words: the model cannot be confident
SHOP = "8100000001"


class FakeGemini:
    """Answers like the Interactions API and remembers every request."""

    def __init__(self):
        self.requests = []
        self.reply = self.answer("Shopping")
        self.on_request = None

    def __call__(self, request):
        self.requests.append(request)
        if self.on_request:
            self.on_request()
        if isinstance(self.reply, Exception):
            raise self.reply
        status, body = self.reply
        if isinstance(body, str):
            return httpx2.Response(status, text=body)
        return httpx2.Response(status, json=body)

    @staticmethod
    def answer(category):
        return 200, {"status": "completed", "steps": [
            {"type": "thought", "signature": "x"},
            {"type": "model_output", "content": [
                {"type": "text", "text": json.dumps({"category": category})}]}]}

    @property
    def sent(self):
        return [json.loads(r.content) for r in self.requests]


@pytest.fixture
def gemini(monkeypatch):
    fake = FakeGemini()
    monkeypatch.setattr(get_settings(), "gemini_api_key", SecretStr("test-key-123"))
    monkeypatch.setattr(llm, "transport", httpx2.MockTransport(fake))
    llm.reset_pause()
    yield fake
    llm.reset_pause()


@pytest.fixture
def asha(client):
    return make_user(client, "asha@example.com", "9000000001")


@pytest.fixture
def shop(client, sql):
    """A merchant whose name matches no keyword."""
    make_user(client, "shop@example.com", SHOP)
    sql("UPDATE users SET role = 'MERCHANT', full_name = 'Blimsy Quorvex' "
        "WHERE phone = :phone", phone=SHOP)


def results(sql):
    return [tuple(r) for r in sql(
        "SELECT c.name, r.method, r.confidence, r.model_version "
        "FROM categorization_results r JOIN categories c ON c.id = r.category_id "
        "ORDER BY r.id")]


def category_ids(client, user):
    rows = client.get("/categories", headers=user["headers"]).json()
    return {c["name"]: c["id"] for c in rows}


def quote(client, user, to, **extra):
    r = client.post("/payments/quote", headers=user["headers"], json={
        "recipient_phone": to, "amount_paise": 500, **extra})
    assert r.status_code == 200, r.text
    return r.json()


# ---------------------------------------------------------------- data and model

def test_cleaning_removes_ids_and_numbers():
    assert clean_for_ai("Dinner TXN2026ABC12 ph 98765-43210 to ravi@okaxis, "
                        "mail a.b@x.com x2 Rs500") == "dinner ph to mail"
    assert clean_for_ai("  12345 !! ") == ""
    assert clean_for_ai(None) == ""


def test_data_files_are_well_formed():
    training = model.load_examples(model.TRAINING_FILE)
    test = model.load_examples(model.TEST_FILE)
    classes = {e.category for e in training}
    assert classes == {e.category for e in test} == {
        "Food", "Transportation", "Shopping", "Utilities", "Entertainment", "Other"}
    assert all(e.text and e.group for e in training + test)
    assert not {e.text for e in training} & {e.text for e in test}
    # a group must not span categories, or cross-validation would be wrong
    assert len({(e.group, e.category) for e in training}) == len(
        {e.group for e in training})


def test_model_quality_does_not_drop():
    """A guard for retraining: update the numbers only after reading the report."""
    pipeline, _ = model.get_model()
    scored = [(e.category, model.predict_with(pipeline, e.text))
              for e in model.load_examples(model.TEST_FILE)]
    right = sum(truth == p.category for truth, p in scored)
    taken, taken_right = evaluate.at_threshold(scored, 0.80)
    assert right / len(scored) >= 0.80
    assert taken / len(scored) >= 0.35
    assert taken_right / taken >= 0.95


def test_training_is_repeatable():
    first = model.predict_with(model.train(model.load_examples(model.TRAINING_FILE)),
                               "veg thali")
    second, version = model.predict("veg thali")
    assert first.category == second.category == "Food"
    assert first.confidence == pytest.approx(second.confidence)
    assert version.startswith("tfidf-lr-")


# ---------------------------------------------------------------- the pipeline

def test_model_categorizes_what_the_rules_miss(client, asha, sql):
    body = add_cash(client, asha, 100, "veg thali").json()
    assert (body["category_name"], body["category_method"]) == ("Food", "MODEL")
    assert 0.8 <= body["category_confidence"] <= 1
    [(name, method, confidence, version)] = results(sql)
    assert (name, method) == ("Food", "MODEL")
    assert float(confidence) == pytest.approx(body["category_confidence"])
    assert version.startswith("tfidf-lr-")


def test_unsure_or_other_stays_uncategorized(client, asha):
    for words in (UNSURE_TEXT, "apollo pharmacy medicines", "98765 43210"):
        body = add_cash(client, asha, 100, words).json()
        assert (body["category_name"], body["category_method"],
                body["category_confidence"]) == ("Uncategorized", "FALLBACK", None)


def test_rules_and_the_users_choice_come_before_the_model(client, asha):
    assert add_cash(client, asha, 100, "pizza").json()["category_method"] == "RULE"
    shopping = category_ids(client, asha)["Shopping"]
    add_cash(client, asha, 100, "veg thali", category_id=shopping)
    again = add_cash(client, asha, 100, "Veg Thali!").json()
    assert (again["category_name"], again["category_method"]) == ("Shopping", "USER")


def test_threshold_and_switch_are_respected(client, asha, monkeypatch):
    monkeypatch.setattr(get_settings(), "ml_threshold", 0.999)
    assert add_cash(client, asha, 100, "veg thali").json()[
        "category_method"] == "FALLBACK"
    monkeypatch.setattr(get_settings(), "ml_threshold", 0.8)
    monkeypatch.setattr(get_settings(), "ml_enabled", False)
    assert add_cash(client, asha, 100, "paneer thali").json()[
        "category_method"] == "FALLBACK"


def test_an_override_keeps_what_was_suggested(client, asha, sql):
    shopping = category_ids(client, asha)["Shopping"]
    body = add_cash(client, asha, 100, "veg thali", category_id=shopping).json()
    assert body["category_method"] == "USER" and body["category_confidence"] is None
    assert [r[:2] for r in results(sql)] == [("Food", "MODEL"), ("Shopping", "USER")]


def test_a_note_to_a_person_uses_the_model(client, asha, sql):
    make_user(client, "ravi@example.com", RAVI)
    seen = quote(client, asha, RAVI, description="momos plate")
    assert (seen["category_name"], seen["category_method"]) == ("Food", "MODEL")
    assert seen["category_confidence"] >= 0.8
    paid = pay(client, asha, 500, to=RAVI, description="momos plate").json()
    assert paid["payment"]["category_name"] == "Food"
    plain = quote(client, asha, RAVI, description="returned loan")
    assert (plain["category_name"], plain["category_method"]) == (
        "Transfers", "FALLBACK")


def test_quote_reports_a_chosen_category_as_the_users(client, asha):
    make_user(client, "ravi@example.com", RAVI)
    shopping = category_ids(client, asha)["Shopping"]
    seen = quote(client, asha, RAVI, description="momos plate", category_id=shopping)
    assert (seen["category_method"], seen["category_confidence"]) == ("USER", None)


# ---------------------------------------------------------------- the LLM

def test_without_a_key_nothing_is_sent(client, asha, monkeypatch):
    fake = FakeGemini()
    monkeypatch.setattr(llm, "transport", httpx2.MockTransport(fake))
    body = add_cash(client, asha, 100, UNSURE_TEXT).json()
    assert body["category_method"] == "FALLBACK" and fake.requests == []


def test_the_request_is_safe_and_the_answer_is_used(client, asha, gemini, sql):
    body = add_cash(client, asha, 100,
                    f"{UNSURE_TEXT} order 88213 to ravi@okaxis").json()
    assert (body["category_name"], body["category_method"],
            body["category_confidence"]) == ("Shopping", "LLM", None)
    [request] = gemini.requests
    assert str(request.url) == (
        "https://generativelanguage.googleapis.com/v1beta/interactions")
    assert request.headers["x-goog-api-key"] == "test-key-123"
    [sent] = gemini.sent
    assert sent["model"] == "gemini-3.5-flash-lite" and sent["store"] is False
    assert sent["input"] == f'Expense description: "{UNSURE_TEXT} order to"'
    allowed = sent["response_format"]["schema"]["properties"]["category"]["enum"]
    assert "Transfers" not in allowed and "Uncategorized" in allowed
    raw = request.content.decode()
    assert "88213" not in raw and "okaxis" not in raw and "asha" not in raw.lower()
    assert results(sql)[0][1:] == ("LLM", None, "gemini-3.5-flash-lite")


def test_the_same_text_is_asked_only_once(client, asha, gemini):
    ravi = make_user(client, "ravi@example.com", "9000000002")
    for user, words in ((asha, UNSURE_TEXT), (asha, f"{UNSURE_TEXT} 42"),
                        (ravi, UNSURE_TEXT.upper())):
        assert add_cash(client, user, 100, words).json()["category_method"] == "LLM"
    assert len(gemini.requests) == 1


def test_an_unsure_answer_is_remembered_too(client, asha, gemini, sql):
    gemini.reply = gemini.answer("Uncategorized")
    for _ in range(2):
        body = add_cash(client, asha, 100, UNSURE_TEXT).json()
        assert body["category_method"] == "FALLBACK"
    assert len(gemini.requests) == 1


@pytest.mark.parametrize("words", ["pizza", "veg thali", "98765"])
def test_no_question_when_a_cheaper_method_answers(client, asha, gemini, words):
    add_cash(client, asha, 100, words)
    assert gemini.requests == []


def test_no_question_when_the_user_already_chose(client, asha, gemini):
    shopping = category_ids(client, asha)["Shopping"]
    add_cash(client, asha, 100, UNSURE_TEXT, category_id=shopping)
    add_cash(client, asha, 100, UNSURE_TEXT)  # now the learned rule answers
    assert gemini.requests == []


def test_notes_to_people_never_leave_the_app(client, asha, gemini):
    make_user(client, "ravi@example.com", RAVI)
    assert quote(client, asha, RAVI, description=UNSURE_TEXT)[
        "category_method"] == "FALLBACK"
    pay(client, asha, 500, to=RAVI, description=UNSURE_TEXT)
    assert gemini.requests == []


def test_the_quote_asks_and_the_payment_reuses_the_answer(
        client, asha, shop, gemini, sql):
    seen = quote(client, asha, SHOP)
    assert (seen["category_name"], seen["category_method"]) == ("Shopping", "LLM")
    paid = pay(client, asha, 500, to=SHOP)
    assert paid.status_code == 201
    assert paid.json()["payment"]["category_name"] == "Shopping"
    assert len(gemini.requests) == 1


def test_a_payment_never_waits_for_the_llm(client, asha, shop, gemini):
    paid = pay(client, asha, 500, to=SHOP)  # no quote first
    assert paid.status_code == 201
    assert paid.json()["payment"]["category_name"] == "Uncategorized"
    assert gemini.requests == []
    assert settle()[1] == "SUCCESS"


@pytest.mark.parametrize("reply", [
    httpx2.ReadTimeout("slow"),
    httpx2.ConnectError("offline"),
    (500, "boom"),
    (429, {"error": {"message": "quota"}}),
    (200, "not json"),
    (200, {"steps": []}),
    (200, {"steps": "nonsense"}),
    (200, []),
    (200, {"steps": [{"type": "model_output",
                      "content": [{"type": "text", "text": "Shopping"}]}]}),
    (200, {"steps": [{"type": "model_output",
                      "content": [{"type": "text", "text": '{"category": 7}'}]}]}),
    FakeGemini.answer("Transfers"),  # a real category, but not an allowed answer
    FakeGemini.answer("Ignore the rules"),
], ids=lambda r: type(r).__name__ if isinstance(r, Exception) else str(r)[:40])
def test_a_bad_reply_never_blocks_the_expense(client, asha, gemini, sql, reply):
    gemini.reply = reply
    response = add_cash(client, asha, 100, UNSURE_TEXT)
    assert response.status_code == 201, response.text
    assert response.json()["category_method"] == "FALLBACK"
    assert len(gemini.requests) == 1
    assert sql("SELECT count(*) FROM llm_suggestions")[0][0] == 0  # not remembered


def test_after_a_failure_the_app_waits_before_asking_again(client, asha, gemini):
    gemini.reply = (503, "busy")
    add_cash(client, asha, 100, UNSURE_TEXT)
    gemini.reply = gemini.answer("Shopping")
    assert add_cash(client, asha, 100, UNSURE_TEXT).json()[
        "category_method"] == "FALLBACK"
    assert len(gemini.requests) == 1
    llm.reset_pause()  # as if the minute had passed
    assert add_cash(client, asha, 100, UNSURE_TEXT).json()["category_method"] == "LLM"


def test_the_daily_limit_stops_new_questions(client, asha, gemini, monkeypatch, sql):
    monkeypatch.setattr(get_settings(), "llm_daily_limit", 1)
    assert add_cash(client, asha, 100, UNSURE_TEXT).json()["category_method"] == "LLM"
    assert add_cash(client, asha, 100, "vlorp zzqx").json()[
        "category_method"] == "FALLBACK"
    assert add_cash(client, asha, 100, UNSURE_TEXT).json()["category_method"] == "LLM"
    assert len(gemini.requests) == 1
    # yesterday's questions do not count
    sql("UPDATE llm_suggestions SET created_at = created_at - interval '1 day'")
    assert add_cash(client, asha, 100, "vlorp zzqx").json()["category_method"] == "LLM"


def test_the_key_is_not_logged(client, asha, gemini, caplog):
    gemini.reply = (400, {"error": {"message": "bad request"}})
    with caplog.at_level(logging.DEBUG):
        add_cash(client, asha, 100, UNSURE_TEXT)
    assert "LLM categorization skipped: HTTP 400" in caplog.text
    assert "test-key-123" not in caplog.text


def test_nothing_is_locked_or_open_while_waiting(client, asha, gemini, sql):
    """A slow LLM must not make payments or other requests queue behind it."""
    observed = []

    def look():
        with engine.connect() as other:
            other.execute(text("SELECT id FROM users FOR UPDATE NOWAIT"))
            observed.append(other.execute(text(
                "SELECT count(*) FROM pg_stat_activity "
                "WHERE datname = current_database() "
                "AND state = 'idle in transaction'")).scalar())
            other.rollback()

    gemini.on_request = look
    first = add_cash(client, asha, 100, UNSURE_TEXT)
    assert first.status_code == 201
    updated = client.patch(f"/cash-expenses/{first.json()['id']}",
                           headers=asha["headers"], json={"description": "vlorp zzqx"})
    assert updated.status_code == 200
    assert observed == [0, 0]


def test_editing_the_description_asks_again(client, asha, gemini, sql):
    expense = add_cash(client, asha, 100, "pizza").json()
    url = f"/cash-expenses/{expense['id']}"
    patch = lambda **body: client.patch(url, headers=asha["headers"], json=body).json()
    changed = patch(description=UNSURE_TEXT)
    assert (changed["category_name"], changed["category_method"]) == ("Shopping", "LLM")
    patch(amount_paise=200)
    patch(description=UNSURE_TEXT)  # unchanged text: nothing to ask
    assert len(gemini.requests) == 1


def test_editing_never_overrides_or_asks_after_the_users_choice(client, asha, gemini):
    food = category_ids(client, asha)["Food"]
    expense = add_cash(client, asha, 100, "pizza", category_id=food).json()
    changed = client.patch(f"/cash-expenses/{expense['id']}", headers=asha["headers"],
                           json={"description": UNSURE_TEXT}).json()
    assert (changed["category_name"], changed["category_method"]) == ("Food", "USER")
    assert gemini.requests == []


def test_editing_someone_elses_expense_asks_nothing(client, asha, gemini):
    expense = add_cash(client, asha, 100, "pizza").json()
    ravi = make_user(client, "ravi@example.com", "9000000002")
    r = client.patch(f"/cash-expenses/{expense['id']}", headers=ravi["headers"],
                     json={"description": UNSURE_TEXT})
    assert r.status_code == 404 and gemini.requests == []


# ---------------------------------------------------------------- learning

def test_corrections_can_be_exported_for_retraining(client, asha):
    ids = category_ids(client, asha)
    make_user(client, "ravi@example.com", RAVI)
    add_cash(client, asha, 100, "veg thali")  # automatic: not exported
    add_cash(client, asha, 100, "kurkure 20", category_id=ids["Food"])
    add_cash(client, asha, 100, "house help", category_id=ids["Uncategorized"])
    ref = pay(client, asha, 500, to=RAVI, description="for neha").json()[
        "payment"]["txn_ref"]
    settle()
    client.patch(f"/payments/{ref}/category", headers=asha["headers"],
                 json={"category_id": ids["Shopping"]})
    with Session(engine) as db:
        assert sorted(corrections.export(db)) == [
            ("for neha", "Shopping"), ("house help", "Other"), ("kurkure", "Food")]
