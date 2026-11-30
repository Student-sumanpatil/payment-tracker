"""Rule-based categorization. A trained model and an LLM fallback come later.

Order of authority:
  1. the user's own earlier correction (exact match)
  2. the merchant's name against the shared keyword list
  3. the description against the shared keyword list
  4. a default: Transfers for person-to-person, otherwise Uncategorized
"""
import re
from typing import NamedTuple

from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.errors import AppError
from app.models import CategorizationResult, Category, CategoryRule


class Suggestion(NamedTuple):
    category_id: int
    method: str  # USER, RULE or FALLBACK


def normalize(text: str | None) -> str:
    """Lowercase words only; numbers such as order IDs and phone numbers are dropped."""
    words = re.sub(r"[^\w]+|_", " ", (text or "").lower()).split()
    return " ".join(w for w in words if not w.isdigit())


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


def suggest(db: Session, user_id: int, *, key: str | None, description: str | None,
            merchant_name: str | None = None, is_transfer: bool = False) -> Suggestion:
    if key is not None:
        learned = db.scalar(select(CategoryRule.category_id).where(
            CategoryRule.user_id == user_id, CategoryRule.pattern == key))
        if learned is not None:
            return Suggestion(learned, "USER")

    rules = list(db.scalars(select(CategoryRule).where(CategoryRule.user_id.is_(None))))
    for text in (merchant_name, description):
        found = _keyword_match(rules, normalize(text))
        if len(found) == 1:
            return Suggestion(found.pop(), "RULE")
        if found:
            break  # keywords from two categories: do not guess

    fallback = "Transfers" if is_transfer else "Uncategorized"
    return Suggestion(default_category(db, fallback), "FALLBACK")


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
           cash_expense_id: int | None = None) -> None:
    """Keep every decision, so accuracy can be measured later."""
    db.add(CategorizationResult(
        transaction_id=transaction_id, cash_expense_id=cash_expense_id,
        category_id=result.category_id, method=result.method))
