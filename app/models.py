"""ORM mappings for the tables used so far.

The Alembic migrations are the source of truth for the schema (constraints,
indexes, triggers). Models for the remaining tables arrive with their features.
"""
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    type_annotation_map = {int: BigInteger, datetime: DateTime(timezone=True)}


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str]
    phone: Mapped[str]
    full_name: Mapped[str]
    password_hash: Mapped[str]
    pin_hash: Mapped[str | None]
    role: Mapped[str] = mapped_column(server_default="USER")
    failed_login_attempts: Mapped[int] = mapped_column(server_default="0")
    locked_until: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    failed_pin_attempts: Mapped[int] = mapped_column(server_default="0")
    pin_locked_until: Mapped[datetime | None]

    @property
    def has_pin(self) -> bool:
        return self.pin_hash is not None


class Account(Base):
    __tablename__ = "accounts"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    type: Mapped[str]
    nickname: Mapped[str]
    bank_name: Mapped[str | None]
    masked_number: Mapped[str | None]
    balance_paise: Mapped[int] = mapped_column(server_default="0")
    held_paise: Mapped[int] = mapped_column(server_default="0")
    is_primary: Mapped[bool] = mapped_column(server_default="false")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    @property
    def available_paise(self) -> int:
        return self.balance_paise - self.held_paise


class Transaction(Base):
    __tablename__ = "transactions"

    id: Mapped[int] = mapped_column(primary_key=True)
    txn_ref: Mapped[str]
    initiated_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    sender_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    sender_account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    receiver_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    receiver_account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    amount_paise: Mapped[int]
    type: Mapped[str]
    category_id: Mapped[int | None]
    description: Mapped[str] = mapped_column(server_default="")
    status: Mapped[str]
    failure_reason: Mapped[str | None]
    idempotency_key: Mapped[str]
    request_hash: Mapped[str]
    settle_after: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    completed_at: Mapped[datetime | None]


class LedgerEntry(Base):
    __tablename__ = "ledger_entries"

    id: Mapped[int] = mapped_column(primary_key=True)
    transaction_id: Mapped[int] = mapped_column(ForeignKey("transactions.id"))
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    amount_paise: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    type: Mapped[str]
    message: Mapped[str]
    dedupe_key: Mapped[str]
    read_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
