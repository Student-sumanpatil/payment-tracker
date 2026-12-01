from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Literal

from pydantic import (BaseModel, ConfigDict, EmailStr, Field, StringConstraints,
                      field_validator, model_validator)

MAX_TOPUP_PAISE = 10_000_000    # Rs 1,00,000 per simulated top-up
MAX_PAYMENT_PAISE = 10_000_000  # Rs 1,00,000 per simulated payment


def _text(max_length: int):
    """Trimmed, non-empty text without control characters."""
    return Annotated[str, StringConstraints(
        strip_whitespace=True, min_length=1, max_length=max_length,
        pattern=r"^[^\x00-\x1f\x7f]+$")]


class RegisterIn(BaseModel):
    email: EmailStr
    phone: Annotated[str, StringConstraints(pattern=r"^[6-9][0-9]{9}$")]
    full_name: _text(100)
    password: str = Field(min_length=8, max_length=128)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    phone: str
    full_name: str
    role: str
    has_pin: bool
    created_at: datetime


class TokenOut(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"


class AccountIn(BaseModel):
    type: Literal["SAVINGS", "WALLET"]
    nickname: _text(50)
    bank_name: _text(80) | None = None

    @model_validator(mode="after")
    def bank_name_matches_type(self):
        if self.type == "SAVINGS" and self.bank_name is None:
            raise ValueError("bank_name is required for a SAVINGS account")
        if self.type == "WALLET" and self.bank_name is not None:
            raise ValueError("a WALLET has no bank_name")
        return self


class AccountPatch(BaseModel):
    nickname: _text(50) | None = None
    # Only "make this one primary" is allowed, so a user always keeps one primary.
    is_primary: Literal[True] | None = None


class AccountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    type: str
    nickname: str
    bank_name: str | None
    masked_number: str | None
    balance_paise: int
    held_paise: int
    available_paise: int
    is_primary: bool


class TopupIn(BaseModel):
    # Strict: 100.5 or "100" is rejected instead of being silently converted.
    amount_paise: int = Field(strict=True, gt=0, le=MAX_TOPUP_PAISE)


class TransactionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    txn_ref: str
    type: str
    status: str
    amount_paise: int
    created_at: datetime
    completed_at: datetime | None


class TopupOut(BaseModel):
    transaction: TransactionOut
    account: AccountOut
    replayed: bool


Phone = Annotated[str, StringConstraints(pattern=r"^[6-9][0-9]{9}$")]
Pin = Annotated[str, StringConstraints(pattern=r"^([0-9]{4}|[0-9]{6})$")]
Amount = Annotated[int, Field(strict=True, gt=0, le=MAX_PAYMENT_PAISE)]
RowId = Annotated[int, Field(strict=True, gt=0, le=2**63 - 1)]
Limit = Annotated[int, Field(strict=True, gt=0, le=100_000_000_000)]
CashAmount = Annotated[int, Field(strict=True, gt=0, le=100_000_000)]
MONTH_PATTERN = r"^20[0-9]{2}-(0[1-9]|1[0-2])$"


class ExceededBudget(BaseModel):
    budget_id: int
    name: str
    limit_paise: int
    used_paise: int
    new_total_paise: int
    minimum_new_limit_paise: int


class PinIn(BaseModel):
    pin: Pin
    password: str = Field(max_length=128, description="Your current login password")


class BudgetIncrease(BaseModel):
    budget_id: RowId
    new_limit_paise: Limit


CategoryMethod = Literal["USER", "RULE", "MODEL", "LLM", "FALLBACK"]


class QuoteIn(BaseModel):
    recipient_phone: Phone
    amount_paise: Amount
    account_id: RowId | None = Field(
        default=None, description="Pay from this account; empty means the primary one")
    description: _text(140) | None = None
    category_id: RowId | None = Field(
        default=None, description="Empty means detect the category automatically")


class QuoteOut(BaseModel):
    recipient_name: str
    amount_paise: int
    from_account_id: int
    available_paise: int
    sufficient_funds: bool
    category_id: int
    category_name: str
    category_method: CategoryMethod
    category_confidence: float | None = Field(
        description="Only the trained model reports one (0 to 1)")
    budgets_exceeded: list["ExceededBudget"]


class PaymentIn(QuoteIn):
    pin: Pin
    budget_increases: list[BudgetIncrease] = Field(
        default=[], max_length=2,
        description="Send only to approve going over budget")


class PaymentOut(BaseModel):
    txn_ref: str
    type: str
    status: str
    failure_reason: str | None
    amount_paise: int
    description: str
    category_name: str | None
    direction: Literal["SENT", "RECEIVED"]
    counterparty_name: str
    created_at: datetime
    completed_at: datetime | None


class PaymentResult(BaseModel):
    payment: PaymentOut
    replayed: bool


class CategoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str


class CategoryChange(BaseModel):
    category_id: RowId


def _check_spent_on(value: date | None) -> date | None:
    today = datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
    if value is not None and not date(2000, 1, 1) <= value <= today:
        raise ValueError("must be between 2000-01-01 and today")
    return value


class CashIn(BaseModel):
    amount_paise: CashAmount
    description: _text(140)
    spent_on: date = Field(
        default_factory=lambda: datetime.now(
            timezone(timedelta(hours=5, minutes=30))).date(),
        description="Empty means today")
    category_id: RowId | None = Field(
        default=None, description="Empty means detect it from the description")
    budget_increases: list[BudgetIncrease] = Field(default=[], max_length=2)

    _spent_on = field_validator("spent_on")(_check_spent_on)


class CashPatch(BaseModel):
    """Send only the fields you want to change."""
    amount_paise: CashAmount | None = None
    description: _text(140) | None = None
    spent_on: date | None = None
    category_id: RowId | None = None
    budget_increases: list[BudgetIncrease] = Field(default=[], max_length=2)

    _spent_on = field_validator("spent_on")(_check_spent_on)


class CashOut(BaseModel):
    id: int
    amount_paise: int
    description: str
    spent_on: date
    category_id: int
    category_name: str
    category_method: CategoryMethod
    category_confidence: float | None


class ExpenseOut(BaseModel):
    source: Literal["CASH", "DIGITAL"]
    reference: str
    payee: str | None = Field(description="Who a digital payment went to")
    amount_paise: int
    description: str
    spent_on: date
    category_id: int | None
    category_name: str


class BudgetIn(BaseModel):
    month: Annotated[str, StringConstraints(pattern=MONTH_PATTERN)]
    category_id: RowId | None = None
    limit_paise: Limit


class BudgetPatch(BaseModel):
    limit_paise: Limit


class BudgetOut(BaseModel):
    id: int
    month: str
    category_id: int | None
    name: str
    limit_paise: int
    spent_paise: int
    reserved_paise: int
    remaining_paise: int
    percent_used: int


class HistoryItem(BaseModel):
    txn_ref: str
    type: str
    status: str
    failure_reason: str | None
    amount_paise: int
    description: str
    direction: Literal["SENT", "RECEIVED", "ADDED"]
    counterparty_name: str
    category_id: int | None
    category_name: str | None
    created_at: datetime
    completed_at: datetime | None


class HistoryPage(BaseModel):
    items: list[HistoryItem]
    next_cursor: str | None = Field(description="Send as `cursor` to get older rows")


class MerchantOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    full_name: str
    phone: str


class NotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    type: str
    message: str
    created_at: datetime
    read_at: datetime | None


class NotificationList(BaseModel):
    unread_count: int
    items: list[NotificationOut]


class SummaryOut(BaseModel):
    month: str
    balance_paise: int
    held_paise: int
    available_paise: int
    income_paise: int
    expense_paise: int
    cash_paise: int
    digital_paise: int
    total_income_paise: int
    total_expense_paise: int


class CategorySpendOut(BaseModel):
    category_id: int | None
    name: str
    total_paise: int
    cash_paise: int
    digital_paise: int
    count: int


class TrendPoint(BaseModel):
    start: date
    cash_paise: int
    digital_paise: int
    total_paise: int


class TrendsOut(BaseModel):
    period: Literal["week", "month"]
    points: list[TrendPoint]


QuoteOut.model_rebuild()


class AskIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    question: str = Field(min_length=3, max_length=200)


class AskRow(BaseModel):
    label: str
    amount_paise: int


class AskOut(BaseModel):
    answered: bool = Field(description="False: not a question this feature can answer")
    answer: str
    understood: str | None = Field(
        description="How the question was read. Check it before trusting the answer.")
    rows: list[AskRow]


class SummaryCategory(BaseModel):
    name: str
    amount_paise: int
    previous_amount_paise: int


class SummaryTextOut(BaseModel):
    month: str
    period: str
    month_complete: bool
    sentences: list[str]
    written_by: Literal["APP", "AI"]
    note: str | None
    ai_available: bool
    total_paise: int
    previous_period: str
    previous_total_paise: int
    categories: list[SummaryCategory]
