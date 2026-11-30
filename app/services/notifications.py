"""Reading notifications. They are created next to the events that cause them."""
from datetime import datetime, timezone

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.errors import AppError
from app.models import Notification
from app.schemas import NotificationList, NotificationOut


def list_for(db: Session, user_id: int, unread_only: bool, limit: int) -> NotificationList:
    mine = Notification.user_id == user_id
    query = select(Notification).where(mine)
    if unread_only:
        query = query.where(Notification.read_at.is_(None))
    rows = db.scalars(query.order_by(Notification.id.desc()).limit(limit))
    unread = db.scalar(select(func.count()).select_from(Notification).where(
        mine, Notification.read_at.is_(None)))
    return NotificationList(
        unread_count=unread,
        items=[NotificationOut.model_validate(n) for n in rows])


def mark_read(db: Session, user_id: int, notification_id: int) -> None:
    notification = db.scalar(select(Notification).where(
        Notification.id == notification_id, Notification.user_id == user_id))
    if notification is None:
        raise AppError(404, "NOTIFICATION_NOT_FOUND", "Notification not found")
    if notification.read_at is None:  # keep the first time it was read
        notification.read_at = datetime.now(timezone.utc)
        db.commit()


def mark_all_read(db: Session, user_id: int, up_to_id: int) -> None:
    """Only up to the newest one on screen, so an unseen alert stays unread."""
    db.execute(update(Notification).where(
        Notification.user_id == user_id, Notification.id <= up_to_id,
        Notification.read_at.is_(None),
    ).values(read_at=datetime.now(timezone.utc)))
    db.commit()
