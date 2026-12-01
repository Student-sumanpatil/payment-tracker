"""Cash expenses. They count toward budgets but never change account balances."""
from datetime import date, datetime, timezone

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.errors import AppError
from app.models import CashExpense, CategorizationResult, Category
from app.schemas import CashIn, CashOut, CashPatch
from app.services import budgets, categorizer
from app.services.common import lock_user, next_month, rupees


def _latest_result(db: Session, expense_id: int) -> CategorizationResult:
    return db.scalars(select(CategorizationResult)
                      .where(CategorizationResult.cash_expense_id == expense_id)
                      .order_by(CategorizationResult.id.desc()).limit(1)).one()


def to_out(db: Session, expense: CashExpense) -> CashOut:
    latest = _latest_result(db, expense.id)
    return CashOut(
        id=expense.id, amount_paise=expense.amount_paise,
        description=expense.description, spent_on=expense.spent_on,
        category_id=expense.category_id,
        category_name=db.get(Category, expense.category_id).name,
        category_method=latest.method, category_confidence=latest.confidence)


def _get(db: Session, user_id: int, expense_id: int) -> CashExpense:
    expense = db.scalar(select(CashExpense).where(
        CashExpense.id == expense_id, CashExpense.user_id == user_id,
        CashExpense.deleted_at.is_(None)))
    if expense is None:
        raise AppError(404, "EXPENSE_NOT_FOUND", "Cash expense not found")
    return expense


def _ask_llm_first(db: Session, user_id: int, description: str) -> None:
    """Fetch the LLM's answer (if one is needed) BEFORE any lock is taken.

    The answer is cached, so the locked part of the request only reads it.
    """
    categorizer.suggest(db, user_id, key=categorizer.cash_key(description),
                        description=description, may_call_llm=True)
    db.commit()


def _needs_detection(db: Session, user_id: int, expense_id: int,
                     description: str) -> bool:
    """Will an edit to this description need a new category? Asked before locking.

    Reads single columns only, so nothing stale stays in the session.
    """
    old = db.scalar(select(CashExpense.description).where(
        CashExpense.id == expense_id, CashExpense.user_id == user_id,
        CashExpense.deleted_at.is_(None)))
    return (old is not None and old != description
            and _latest_result(db, expense_id).method != "USER")


def add(db: Session, user_id: int, data: CashIn) -> CashExpense:
    if data.category_id is None:
        _ask_llm_first(db, user_id, data.description)
    lock_user(db, user_id)
    key = categorizer.cash_key(data.description)
    suggestion = categorizer.suggest(db, user_id, key=key, description=data.description)
    result = categorizer.decide(db, user_id, suggestion, data.category_id, key)

    problems = budgets.exceeded(db, user_id, data.spent_on, result.category_id,
                                data.amount_paise)
    budgets.require_approval(
        db, problems, data.budget_increases,
        f"Approved for a cash expense of {rupees(data.amount_paise)}")

    expense = CashExpense(
        user_id=user_id, amount_paise=data.amount_paise, description=data.description,
        category_id=result.category_id, spent_on=data.spent_on)
    db.add(expense)
    db.flush()
    categorizer.record(db, result, cash_expense_id=expense.id, replaced=suggestion)
    budgets.send_alerts(db, user_id, expense.spent_on, {expense.category_id})
    db.commit()
    return expense


def update(db: Session, user_id: int, expense_id: int, data: CashPatch) -> CashExpense:
    if (data.category_id is None and data.description is not None
            and _needs_detection(db, user_id, expense_id, data.description)):
        _ask_llm_first(db, user_id, data.description)
    lock_user(db, user_id)
    expense = _get(db, user_id, expense_id)
    amount = data.amount_paise or expense.amount_paise
    description = data.description or expense.description
    spent_on = data.spent_on or expense.spent_on
    key = categorizer.cash_key(description)

    result = suggestion = None  # a new categorization decision, if there is one
    if data.category_id is not None:
        suggestion = categorizer.suggest(db, user_id, key=key, description=description)
        result = categorizer.decide(db, user_id, suggestion, data.category_id, key)
    elif (description != expense.description
          and _latest_result(db, expense.id).method != "USER"):
        # Re-detect after a new description, but never override the user's choice.
        result = categorizer.suggest(db, user_id, key=key, description=description)
    category_id = result.category_id if result else expense.category_id

    problems = budgets.exceeded(db, user_id, spent_on, category_id, amount,
                                old_cash=expense)
    budgets.require_approval(
        db, problems, data.budget_increases,
        f"Approved for editing cash expense {expense.id}")

    expense.amount_paise = amount
    expense.description = description
    expense.spent_on = spent_on
    expense.category_id = category_id
    expense.updated_at = datetime.now(timezone.utc)
    if result:
        categorizer.record(db, result, cash_expense_id=expense.id,
                           replaced=suggestion)
    budgets.send_alerts(db, user_id, spent_on, {category_id})
    db.commit()
    return expense


def delete(db: Session, user_id: int, expense_id: int) -> None:
    lock_user(db, user_id)
    _get(db, user_id, expense_id).deleted_at = datetime.now(timezone.utc)
    db.commit()


def list_cash(db: Session, user_id: int, month: date) -> list[CashExpense]:
    return list(db.scalars(select(CashExpense).where(
        CashExpense.user_id == user_id, CashExpense.deleted_at.is_(None),
        CashExpense.spent_on >= month, CashExpense.spent_on < next_month(month),
    ).order_by(CashExpense.spent_on.desc(), CashExpense.id.desc())))


def list_all_expenses(db: Session, user_id: int, month: date) -> list[dict]:
    """Cash and successful digital spending in one list."""
    rows = db.execute(text("""
        SELECT e.source, COALESCE(t.txn_ref, e.source_id::text) AS reference,
               u.full_name AS payee,
               e.amount_paise, e.description, e.spent_on, e.category_id,
               COALESCE(c.name, 'Uncategorized') AS category_name
          FROM expense_items e
          LEFT JOIN categories c ON c.id = e.category_id
          LEFT JOIN transactions t ON e.source = 'DIGITAL' AND t.id = e.source_id
          LEFT JOIN users u ON u.id = t.receiver_user_id
         WHERE e.user_id = :user_id AND e.spent_on >= :start AND e.spent_on < :end
         ORDER BY e.spent_on DESC, e.source, e.source_id DESC
    """), {"user_id": user_id, "start": month, "end": next_month(month)})
    return [dict(r) for r in rows.mappings()]
