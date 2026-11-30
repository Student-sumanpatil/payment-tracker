"""Dashboard analytics and the CSV report."""
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Response

from app.deps import CurrentUser, DbSession, Month
from app.schemas import CategorySpendOut, SummaryOut, TrendsOut
from app.services import dashboard as service

router = APIRouter()


@router.get("/dashboard/summary", response_model=SummaryOut, tags=["dashboard"])
def summary(month: Month, user: CurrentUser, db: DbSession):
    """Balance now, plus income and spending for the month and for all time."""
    return service.summary(db, user.id, month)


@router.get("/dashboard/categories", response_model=list[CategorySpendOut],
            tags=["dashboard"])
def categories(month: Month, user: CurrentUser, db: DbSession):
    """Spending per category in one month, largest first."""
    return service.by_category(db, user.id, month)


@router.get("/dashboard/trends", response_model=TrendsOut, tags=["dashboard"])
def trends(user: CurrentUser, db: DbSession,
           period: Literal["week", "month"] = "month",
           count: Annotated[int, Query(ge=1, le=26)] = 6):
    """Cash and digital spending for the last `count` weeks or months."""
    return service.trends(db, user.id, period, count)


@router.get("/reports/expenses.csv", tags=["reports"], response_class=Response,
            responses={200: {"content": {"text/csv": {}}}})
def expenses_report(month: Month, user: CurrentUser, db: DbSession):
    return Response(
        service.expenses_csv(db, user.id, month), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition":
                 f'attachment; filename="expenses-{month:%Y-%m}.csv"'})
