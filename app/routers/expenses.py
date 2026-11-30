"""Categories, cash expenses, the combined expense list and budgets."""
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from app.deps import CurrentUser, DbSession
from app.schemas import (BudgetIn, BudgetOut, BudgetPatch, CashIn, CashOut, CashPatch,
                         CategoryOut, ExpenseOut, MONTH_PATTERN)
from app.services import budgets, cash, categorizer
from app.services.common import month_start, today_ist

router = APIRouter()

RowIdPath = Annotated[int, Path(gt=0, le=2**63 - 1)]


def month_query(month: Annotated[str | None, Query(
        pattern=MONTH_PATTERN, description="YYYY-MM; empty means this month")] = None
) -> date:
    return date.fromisoformat(f"{month}-01") if month else month_start(today_ist())


Month = Annotated[date, Depends(month_query)]


@router.get("/categories", response_model=list[CategoryOut], tags=["categories"])
def list_categories(user: CurrentUser, db: DbSession):
    return categorizer.list_categories(db, user.id)


@router.get("/expenses", response_model=list[ExpenseOut], tags=["expenses"])
def list_expenses(month: Month, user: CurrentUser, db: DbSession):
    """Cash and successful digital spending together."""
    return cash.list_all_expenses(db, user.id, month)


@router.post("/cash-expenses", response_model=CashOut, status_code=201,
             tags=["cash expenses"])
def add_cash(data: CashIn, user: CurrentUser, db: DbSession):
    return cash.to_out(db, cash.add(db, user.id, data))


@router.get("/cash-expenses", response_model=list[CashOut], tags=["cash expenses"])
def list_cash(month: Month, user: CurrentUser, db: DbSession):
    return [cash.to_out(db, e) for e in cash.list_cash(db, user.id, month)]


@router.patch("/cash-expenses/{expense_id}", response_model=CashOut,
              tags=["cash expenses"])
def edit_cash(expense_id: RowIdPath, data: CashPatch, user: CurrentUser, db: DbSession):
    return cash.to_out(db, cash.update(db, user.id, expense_id, data))


@router.delete("/cash-expenses/{expense_id}", status_code=204, tags=["cash expenses"])
def delete_cash(expense_id: RowIdPath, user: CurrentUser, db: DbSession):
    cash.delete(db, user.id, expense_id)


@router.post("/budgets", response_model=BudgetOut, status_code=201, tags=["budgets"])
def create_budget(data: BudgetIn, user: CurrentUser, db: DbSession):
    """Leave `category_id` empty for an overall monthly budget."""
    return budgets.create_budget(db, user.id, data)


@router.get("/budgets", response_model=list[BudgetOut], tags=["budgets"])
def list_budgets(month: Month, user: CurrentUser, db: DbSession):
    return budgets.list_budgets(db, user.id, month)


@router.patch("/budgets/{budget_id}", response_model=BudgetOut, tags=["budgets"])
def update_budget(budget_id: RowIdPath, data: BudgetPatch, user: CurrentUser,
                  db: DbSession):
    return budgets.update_budget(db, user.id, budget_id, data.limit_paise)
