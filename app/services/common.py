"""Helpers shared by everything that touches money.

Lock order everywhere: the sender's user row first, then account rows by
ascending id. The settlement worker locks a pending transaction and then
accounts; it never locks a user row, so the two orders cannot deadlock.
"""
import hashlib
import json
import secrets
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import AppError
from app.models import Account, Transaction, User

IST = timezone(timedelta(hours=5, minutes=30))  # India has no daylight saving


def today_start() -> datetime:
    """Midnight today in India."""
    return datetime.combine(today_ist(), time.min, IST)


def lock_user(db: Session, user_id: int) -> User:
    """Make this user's sensitive requests wait in line until commit."""
    return db.scalars(
        select(User).where(User.id == user_id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)  # re-read values under the lock
    ).one()


def lock_accounts(db: Session, condition) -> list[Account]:
    return list(db.scalars(
        select(Account).where(condition).order_by(Account.id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    ))


def new_txn_ref() -> str:
    return f"TXN{datetime.now(IST):%Y%m%d}{secrets.token_hex(6).upper()}"


def request_hash(**fields) -> str:
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()


def find_replay(db: Session, user_id: int, key: str,
                expected_hash: str) -> Transaction | None:
    """Return the earlier transaction for this key, if this is a true retry."""
    existing = db.scalar(select(Transaction).where(
        Transaction.initiated_by == user_id, Transaction.idempotency_key == key,
    ))
    if existing is not None and existing.request_hash != expected_hash:
        raise AppError(409, "IDEMPOTENCY_KEY_REUSED",
                       "This Idempotency-Key was used for a different request")
    return existing


def rupees(paise: int) -> str:
    return f"Rs {paise // 100:,}.{paise % 100:02d}"


def today_ist() -> date:
    return datetime.now(IST).date()


def month_start(day: date) -> date:
    return day.replace(day=1)


def next_month(first: date) -> date:
    return (first + timedelta(days=32)).replace(day=1)
