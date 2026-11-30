"""Budget usage, the cancel-or-increase check, and threshold alerts.

Every function that changes spending or limits runs while the caller holds the
user's row lock, so two requests cannot both slip under the same limit.
"""
from datetime import date
from typing import NamedTuple

from sqlalchemy import or_, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.errors import AppError
from app.models import Budget, BudgetChange, Category, Notification
from app.schemas import BudgetIn, BudgetIncrease, BudgetOut
from app.services.categorizer import require_category
from app.services.common import lock_user, month_start, next_month, rupees, today_ist


class Usage(NamedTuple):
    spent: int     # successful payments + cash
    reserved: int  # payments still PENDING

    @property
    def total(self) -> int:
        return self.spent + self.reserved


# ONE statement, so both numbers come from the same snapshot. With two queries, a
# payment settling in between could be counted in neither.
_USAGE = text("""
    SELECT COALESCE(SUM(amount_paise) FILTER (WHERE NOT pending), 0),
           COALESCE(SUM(amount_paise) FILTER (WHERE pending), 0)
      FROM (
        SELECT amount_paise, FALSE AS pending
          FROM expense_items
         WHERE user_id = :user_id AND spent_on >= :start AND spent_on < :end
           AND (CAST(:category AS BIGINT) IS NULL OR category_id = :category)
           AND NOT (source = 'CASH' AND source_id = :skip_cash)
        UNION ALL
        SELECT amount_paise, TRUE
          FROM transactions
         WHERE sender_user_id = :user_id AND status = 'PENDING'
           AND type IN ('PAYMENT', 'TRANSFER')
           AND (created_at AT TIME ZONE 'Asia/Kolkata')::date >= :start
           AND (created_at AT TIME ZONE 'Asia/Kolkata')::date < :end
           AND (CAST(:category AS BIGINT) IS NULL OR category_id = :category)
      ) AS items
""")


def usage(db: Session, budget: Budget, skip_cash_id: int | None = None) -> Usage:
    row = db.execute(_USAGE, {
        "user_id": budget.user_id, "category": budget.category_id,
        "start": budget.month, "end": next_month(budget.month),
        "skip_cash": skip_cash_id if skip_cash_id is not None else -1,
    }).one()
    return Usage(int(row[0]), int(row[1]))


def _applicable(db: Session, user_id: int, month: date,
                category_ids: set[int]) -> list[Budget]:
    """The category budgets and the overall budget that these categories count toward."""
    return list(db.scalars(select(Budget).where(
        Budget.user_id == user_id, Budget.month == month,
        or_(Budget.category_id.is_(None), Budget.category_id.in_(category_ids)),
    ).order_by(Budget.id)))


def _name(db: Session, budget: Budget) -> str:
    if budget.category_id is None:
        return "Overall"
    return db.get(Category, budget.category_id).name


def exceeded(db: Session, user_id: int, spent_on: date, category_id: int, amount: int,
             old_cash=None) -> list[dict]:
    """Budgets that this new (or edited) expense would push over the limit.

    `old_cash` is the cash expense being edited, as it is before the edit.
    """
    month = month_start(spent_on)
    problems = []
    for budget in _applicable(db, user_id, month, {category_id}):
        others = usage(db, budget, old_cash.id if old_cash else None).total
        already = 0  # how much the old version of this expense counted here
        if (old_cash and month_start(old_cash.spent_on) == month
                and budget.category_id in (None, old_cash.category_id)):
            already = old_cash.amount_paise
        new_total = others + amount
        # An edit that does not add spending to this budget is always allowed.
        if new_total > budget.limit_paise and amount > already:
            problems.append({
                "budget_id": budget.id, "name": _name(db, budget),
                "limit_paise": budget.limit_paise, "used_paise": others + already,
                "new_total_paise": new_total, "minimum_new_limit_paise": new_total,
            })
    return problems


def require_approval(db: Session, problems: list[dict],
                     increases: list[BudgetIncrease], reason: str) -> None:
    """Stop with 409, or raise every exceeded limit as the user approved."""
    approved = {i.budget_id: i.new_limit_paise for i in increases}
    if any(approved.get(p["budget_id"], 0) < p["new_total_paise"] for p in problems):
        raise AppError(
            409, "BUDGET_EXCEEDED",
            "This expense exceeds your budget. Cancel it, or resend it with "
            "budget_increases to raise each limit.",
            details={"budgets": problems})
    for problem in problems:
        budget = db.get(Budget, problem["budget_id"])
        _change_limit(db, budget, approved[budget.id], reason)


def _change_limit(db: Session, budget: Budget, new_limit: int, reason: str) -> None:
    db.add(BudgetChange(budget_id=budget.id, old_limit=budget.limit_paise,
                        new_limit=new_limit, reason=reason))
    budget.limit_paise = new_limit


def send_alerts(db: Session, user_id: int, spent_on: date,
                category_ids: set[int]) -> None:
    """Notify at 80%, 90% and over the limit, based on money actually spent.

    Call this last, just before commit.
    """
    db.flush()
    # The worker does not hold user locks. This per-user lock, released at commit,
    # makes concurrent alert checks see each other's spending.
    db.execute(text("SELECT pg_advisory_xact_lock(:user_id)"), {"user_id": user_id})
    month = month_start(spent_on)
    for budget in _applicable(db, user_id, month, category_ids):
        spent, limit = usage(db, budget).spent, budget.limit_paise
        if spent > limit:
            level, words = "EXCEEDED", "exceeded"
        elif spent * 100 >= limit * 90:
            level, words = "90", "has reached 90%"
        elif spent * 100 >= limit * 80:
            level, words = "80", "has reached 80%"
        else:
            continue
        message = (f"{_name(db, budget)} budget for {month:%b %Y} {words}: "
                   f"{rupees(spent)} of {rupees(limit)} spent")
        # One alert per level per limit; raising the limit allows it to fire again.
        db.execute(insert(Notification).values(
            user_id=user_id, type=f"BUDGET_{level}", message=message,
            dedupe_key=f"budget:{budget.id}:{level}:{limit}",
        ).on_conflict_do_nothing())


def to_out(db: Session, budget: Budget) -> BudgetOut:
    used = usage(db, budget)
    return BudgetOut(
        id=budget.id, month=f"{budget.month:%Y-%m}", category_id=budget.category_id,
        name=_name(db, budget), limit_paise=budget.limit_paise,
        spent_paise=used.spent, reserved_paise=used.reserved,
        remaining_paise=budget.limit_paise - used.total,
        percent_used=used.total * 100 // budget.limit_paise)


def list_budgets(db: Session, user_id: int, month: date | None) -> list[BudgetOut]:
    month = month or month_start(today_ist())
    rows = db.scalars(select(Budget).where(
        Budget.user_id == user_id, Budget.month == month).order_by(Budget.id))
    return [to_out(db, b) for b in rows]


def create_budget(db: Session, user_id: int, data: BudgetIn) -> BudgetOut:
    lock_user(db, user_id)
    if data.category_id is not None:
        require_category(db, user_id, data.category_id)
    budget = Budget(user_id=user_id, month=date.fromisoformat(f"{data.month}-01"),
                    category_id=data.category_id, limit_paise=data.limit_paise)
    db.add(budget)
    try:
        db.flush()
    except IntegrityError as exc:
        if getattr(exc.orig, "sqlstate", None) != "23505":
            raise
        raise AppError(409, "BUDGET_EXISTS",
                       "That budget already exists. Edit it instead.") from exc
    send_alerts(db, user_id, budget.month, {budget.category_id or 0})
    db.commit()
    db.refresh(budget)
    return to_out(db, budget)


def update_budget(db: Session, user_id: int, budget_id: int,
                  new_limit: int) -> BudgetOut:
    lock_user(db, user_id)
    budget = db.scalar(select(Budget).where(
        Budget.id == budget_id, Budget.user_id == user_id))
    if budget is None:
        raise AppError(404, "BUDGET_NOT_FOUND", "Budget not found")
    if new_limit != budget.limit_paise:
        _change_limit(db, budget, new_limit, "Edited by user")
        send_alerts(db, user_id, budget.month, {budget.category_id or 0})
    db.commit()
    return to_out(db, budget)
