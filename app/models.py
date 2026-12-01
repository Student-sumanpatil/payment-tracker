"""ORM mappings.

The Alembic migrations are the source of truth for the schema (constraints,
indexes, triggers).
"""
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import BigInteger, DateTime, ForeignKey, Numeric, func
from sqlalchemy.dialects.postgresql import JSONB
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


class Category(Base):
    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    name: Mapped[str]


class CategoryRule(Base):
    __tablename__ = "category_rules"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    pattern: Mapped[str]
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id"))


class CategorizationResult(Base):
    __tablename__ = "categorization_results"

    id: Mapped[int] = mapped_column(primary_key=True)
    transaction_id: Mapped[int | None] = mapped_column(ForeignKey("transactions.id"))
    cash_expense_id: Mapped[int | None] = mapped_column(ForeignKey("cash_expenses.id"))
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id"))
    method: Mapped[str]
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    model_version: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class LlmSuggestion(Base):
    __tablename__ = "llm_suggestions"

    id: Mapped[int] = mapped_column(primary_key=True)
    text_key: Mapped[str]
    model: Mapped[str]
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class LlmUsage(Base):
    __tablename__ = "llm_usage"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    purpose: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class MonthlySummary(Base):
    __tablename__ = "monthly_summaries"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    month: Mapped[date]
    facts_hash: Mapped[str]
    model: Mapped[str]
    sentences: Mapped[list] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class CashExpense(Base):
    __tablename__ = "cash_expenses"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    amount_paise: Mapped[int]
    description: Mapped[str]
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id"))
    spent_on: Mapped[date]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())
    deleted_at: Mapped[datetime | None]


class Budget(Base):
    __tablename__ = "budgets"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    month: Mapped[date]
    category_id: Mapped[int | None] = mapped_column(ForeignKey("categories.id"))
    limit_paise: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class BudgetChange(Base):
    __tablename__ = "budget_changes"

    id: Mapped[int] = mapped_column(primary_key=True)
    budget_id: Mapped[int] = mapped_column(ForeignKey("budgets.id"))
    old_limit: Mapped[int]
    new_limit: Mapped[int]
    reason: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
