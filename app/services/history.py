"""Searching a user's transaction history."""
from datetime import date, datetime, time, timedelta

from sqlalchemy import and_, case, or_, select
from sqlalchemy.orm import Session

from app.errors import AppError
from app.models import Category, Transaction, User
from app.schemas import HistoryItem, HistoryPage
from app.services.common import IST


def _visible_to(user_id: int):
    """You see everything you sent, but only the money that actually reached you."""
    return or_(
        Transaction.sender_user_id == user_id,
        and_(Transaction.receiver_user_id == user_id, Transaction.status == "SUCCESS"))


def _start_of(day: date) -> datetime:
    """Midnight in India, as an exact point in time."""
    return datetime.combine(day, time.min, tzinfo=IST)


def _contains(text: str) -> str:
    """A LIKE pattern in which the user's % and _ are ordinary characters."""
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def search(db: Session, user_id: int, *, status: str | None = None,
           direction: str | None = None, category_id: int | None = None,
           date_from: date | None = None, date_to: date | None = None,
           min_paise: int | None = None, max_paise: int | None = None,
           q: str | None = None, cursor: str | None = None,
           limit: int = 20) -> HistoryPage:
    if date_from and date_to and date_from > date_to:
        raise AppError(422, "INVALID_RANGE", "'from' must not be after 'to'")
    if min_paise is not None and max_paise is not None and min_paise > max_paise:
        raise AppError(422, "INVALID_RANGE", "'min' must not be more than 'max'")

    # The other person: the receiver if you sent it, otherwise the sender.
    other_id = case(
        (Transaction.sender_user_id == user_id, Transaction.receiver_user_id),
        else_=Transaction.sender_user_id)
    query = (
        select(Transaction, User.full_name, Category.name)
        .outerjoin(User, User.id == other_id)  # a top-up has no other person
        .outerjoin(Category, Category.id == Transaction.category_id)
        .where(_visible_to(user_id)))

    if status:
        query = query.where(Transaction.status == status)
    if direction == "SENT":
        query = query.where(Transaction.sender_user_id == user_id)
    elif direction == "RECEIVED":
        query = query.where(Transaction.receiver_user_id == user_id,
                            Transaction.type != "TOPUP")
    elif direction == "ADDED":
        query = query.where(Transaction.type == "TOPUP")
    if category_id is not None:
        # Categories are private to the sender, so only sent payments can match.
        query = query.where(Transaction.sender_user_id == user_id,
                            Transaction.category_id == category_id)
    if date_from:
        query = query.where(Transaction.created_at >= _start_of(date_from))
    if date_to:
        query = query.where(
            Transaction.created_at < _start_of(date_to + timedelta(days=1)))
    if min_paise is not None:
        query = query.where(Transaction.amount_paise >= min_paise)
    if max_paise is not None:
        query = query.where(Transaction.amount_paise <= max_paise)
    if q and q.strip():
        pattern = _contains(q.strip())
        query = query.where(or_(*(
            column.ilike(pattern, escape="\\")
            for column in (User.full_name, Transaction.description, Transaction.txn_ref))))
    if cursor:
        # Keyset pagination: "rows older than the last one you saw". Unlike
        # OFFSET, new payments arriving meanwhile cannot shift or repeat rows.
        last_id = db.scalar(select(Transaction.id).where(
            Transaction.txn_ref == cursor, _visible_to(user_id)))
        if last_id is None:
            raise AppError(422, "INVALID_CURSOR", "Unknown cursor")
        query = query.where(Transaction.id < last_id)

    # One extra row tells us whether an older page exists.
    rows = db.execute(query.order_by(Transaction.id.desc()).limit(limit + 1)).all()
    items = [_item(user_id, *row) for row in rows[:limit]]
    return HistoryPage(
        items=items,
        next_cursor=items[-1].txn_ref if len(rows) > limit else None)


def _item(user_id: int, txn: Transaction, other_name: str | None,
          category_name: str | None) -> HistoryItem:
    if txn.type == "TOPUP":
        direction, name = "ADDED", "Simulated top-up"
    else:
        direction = "SENT" if txn.sender_user_id == user_id else "RECEIVED"
        name = other_name
    sent = direction == "SENT"
    return HistoryItem(
        txn_ref=txn.txn_ref, type=txn.type, status=txn.status,
        failure_reason=txn.failure_reason, amount_paise=txn.amount_paise,
        description=txn.description, direction=direction, counterparty_name=name,
        category_id=txn.category_id if sent else None,
        category_name=category_name if sent else None,
        created_at=txn.created_at, completed_at=txn.completed_at)
