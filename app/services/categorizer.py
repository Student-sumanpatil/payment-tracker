"""Decide the category of an expense. The cheapest reliable method wins.

Order of authority:
  1. USER      the user's own earlier correction (exact match)
  2. RULE      the merchant's name, then the description, against the keyword list
  3. MODEL     the trained classifier, if it is confident enough
  4. LLM       Gemini, if a key is configured (never for payments to a person)
  5. FALLBACK  Transfers for person-to-person, otherwise Uncategorized
"""
from typing import NamedTuple

from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.config import get_settings
from app.errors import AppError
from app.ml.text import clean_for_ai, normalize
from app.models import CategorizationResult, Category, CategoryRule
from app.services import llm


class Suggestion(NamedTuple):
    category_id: int
    method: str  # USER, RULE, MODEL, LLM or FALLBACK
    confidence: float | None = None  # only the trained model reports one
    model_version: str | None = None  # which model or LLM answered


def payee_key(receiver_user_id: int, is_merchant: bool,
              description: str | None) -> str | None:
    """What a correction is remembered against. The ':' keeps it apart from keywords."""
    if is_merchant:
        return f"to:{receiver_user_id}"
    words = normalize(description)
    # One person can be paid for many reasons, so the reason is part of the key.
    return f"to:{receiver_user_id}:{words}" if words else None


def cash_key(description: str) -> str | None:
    words = normalize(description)
    return f"text:{words}" if words else None


def default_category(db: Session, name: str) -> int:
    return db.scalars(select(Category.id).where(
        Category.user_id.is_(None), Category.name == name)).one()


def require_category(db: Session, user_id: int, category_id: int) -> Category:
    category = db.scalar(select(Category).where(
        Category.id == category_id,
        or_(Category.user_id.is_(None), Category.user_id == user_id)))
    if category is None:
        raise AppError(404, "CATEGORY_NOT_FOUND", "Category not found")
    return category


def list_categories(db: Session, user_id: int) -> list[Category]:
    return list(db.scalars(select(Category).where(
        or_(Category.user_id.is_(None), Category.user_id == user_id)
    ).order_by(Category.id)))


def _keyword_match(rules: list[CategoryRule], text: str) -> set[int]:
    padded = f" {text} "  # whole words only: "ola" must not match "cola"
    return {r.category_id for r in rules if f" {r.pattern} " in padded}


def shared_rules(db: Session) -> list[CategoryRule]:
    return list(db.scalars(select(CategoryRule).where(CategoryRule.user_id.is_(None))))


def rule_guess(rules: list[CategoryRule], merchant_name: str | None,
               description: str | None) -> Suggestion | None:
    for text in (merchant_name, description):
        found = _keyword_match(rules, normalize(text))
        if len(found) == 1:
            return Suggestion(found.pop(), "RULE")
        if found:
            break  # keywords from two categories: the rules do not guess
    return None


def suggest(db: Session, user_id: int, *, key: str | None, description: str | None,
            merchant_name: str | None = None, is_transfer: bool = False,
            may_call_llm: bool = False) -> Suggestion:
    """may_call_llm=True can go to the network and commits first: see llm.category_for.
    Otherwise only an answer the LLM has already given is used."""
    if key is not None:
        learned = db.scalar(select(CategoryRule.category_id).where(
            CategoryRule.user_id == user_id, CategoryRule.pattern == key))
        if learned is not None:
            return Suggestion(learned, "USER")

    ruled = rule_guess(shared_rules(db), merchant_name, description)
    if ruled is not None:
        return ruled

    text = clean_for_ai(f"{merchant_name or ''} {description or ''}")
    if text:
        guess = model_guess(db, text)
        if guess is None and not is_transfer:  # a note to a person stays private
            guess = _llm_guess(db, text, may_call_llm)
        if guess is not None:
            return guess

    fallback = "Transfers" if is_transfer else "Uncategorized"
    return Suggestion(default_category(db, fallback), "FALLBACK")


def model_guess(db: Session, text: str) -> Suggestion | None:
    settings = get_settings()
    if not settings.ml_enabled:
        return None
    from app.ml import model  # imported here: scikit-learn is slow to load

    result = model.predict(text)
    if result is None:
        return None
    prediction, version = result
    if (prediction.category == model.OTHER
            or prediction.confidence < settings.ml_threshold):
        return None  # unsure
    return Suggestion(default_category(db, prediction.category), "MODEL",
                      round(prediction.confidence, 4), version)


def _llm_guess(db: Session, text: str, may_call: bool) -> Suggestion | None:
    name = llm.category_for(db, text, may_call=may_call)
    if name is None or name == llm.UNSURE:
        return None
    return Suggestion(default_category(db, name), "LLM",
                      model_version=get_settings().llm_model)


def decide(db: Session, user_id: int, suggestion: Suggestion,
           chosen_category_id: int | None, key: str | None) -> Suggestion:
    """Apply the user's own choice, and remember it if it differs from the suggestion."""
    if chosen_category_id is None:
        return suggestion
    require_category(db, user_id, chosen_category_id)
    if chosen_category_id != suggestion.category_id:
        learn(db, user_id, key, chosen_category_id)
    return Suggestion(chosen_category_id, "USER")


def learn(db: Session, user_id: int, key: str | None, category_id: int) -> None:
    if key is None:
        return
    statement = insert(CategoryRule).values(
        user_id=user_id, pattern=key, category_id=category_id)
    db.execute(statement.on_conflict_do_update(
        index_elements=["user_id", "pattern"], set_={"category_id": category_id}))


def record(db: Session, result: Suggestion, *, transaction_id: int | None = None,
           cash_expense_id: int | None = None,
           replaced: Suggestion | None = None) -> None:
    """Keep every decision, so accuracy can be measured later.

    `replaced` is the automatic suggestion; it is stored first when the user chose
    something else, which shows how often each method gets corrected.
    """
    decisions = [result]
    if replaced is not None and replaced.category_id != result.category_id:
        decisions.insert(0, replaced)
    for decision in decisions:
        db.add(CategorizationResult(
            transaction_id=transaction_id, cash_expense_id=cash_expense_id,
            category_id=decision.category_id, method=decision.method,
            confidence=decision.confidence, model_version=decision.model_version))
        db.flush()  # keeps the ids in this order
