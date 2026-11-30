"""Transaction history, merchants and notifications."""
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Path, Query
from sqlalchemy import select

from app.deps import CurrentUser, DbSession
from app.models import User
from app.schemas import HistoryPage, MerchantOut, NotificationList
from app.services import history, notifications

router = APIRouter()

NotificationId = Annotated[int, Path(gt=0, le=2**63 - 1)]


@router.get("/transactions", response_model=HistoryPage, tags=["history"])
def search_transactions(
    user: CurrentUser, db: DbSession,
    status: Literal["PENDING", "SUCCESS", "FAILED"] | None = None,
    direction: Literal["SENT", "RECEIVED", "ADDED"] | None = None,
    category: Annotated[int | None, Query(gt=0, le=2**63 - 1)] = None,
    date_from: Annotated[date | None, Query(
        alias="from", ge=date(2000, 1, 1), le=date(2100, 12, 31))] = None,
    date_to: Annotated[date | None, Query(
        alias="to", ge=date(2000, 1, 1), le=date(2100, 12, 31))] = None,
    min_paise: Annotated[int | None, Query(alias="min", ge=0, le=10**12)] = None,
    max_paise: Annotated[int | None, Query(alias="max", ge=0, le=10**12)] = None,
    q: Annotated[str | None, Query(
        max_length=100, pattern=r"^[^\x00-\x1f\x7f]*$",
        description="Name, description or transaction ID")] = None,
    cursor: Annotated[str | None, Query(pattern=r"^[A-Za-z0-9_-]{1,40}$")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
):
    """Newest first. Filters can be combined."""
    return history.search(
        db, user.id, status=status, direction=direction, category_id=category,
        date_from=date_from, date_to=date_to, min_paise=min_paise,
        max_paise=max_paise, q=q, cursor=cursor, limit=limit)


@router.get("/merchants", response_model=list[MerchantOut], tags=["payments"])
def list_merchants(user: CurrentUser, db: DbSession):
    """The simulated shops created by `python -m app.seed`."""
    return db.scalars(select(User).where(User.role == "MERCHANT").order_by(User.phone))


@router.get("/notifications", response_model=NotificationList, tags=["notifications"])
def list_notifications(user: CurrentUser, db: DbSession, unread_only: bool = False,
                       limit: Annotated[int, Query(ge=1, le=100)] = 20):
    return notifications.list_for(db, user.id, unread_only, limit)


@router.patch("/notifications/{notification_id}/read", status_code=204,
              tags=["notifications"])
def mark_read(notification_id: NotificationId, user: CurrentUser, db: DbSession):
    notifications.mark_read(db, user.id, notification_id)


@router.post("/notifications/read-all", status_code=204, tags=["notifications"])
def mark_all_read(user: CurrentUser, db: DbSession,
                  up_to: Annotated[int, Query(
                      gt=0, le=2**63 - 1, description="Newest id you have seen")]):
    notifications.mark_all_read(db, user.id, up_to)
