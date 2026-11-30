from datetime import datetime
from typing import Annotated, Literal

from pydantic import (BaseModel, ConfigDict, EmailStr, Field, StringConstraints,
                      model_validator)

MAX_TOPUP_PAISE = 10_000_000  # Rs 1,00,000 per simulated top-up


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
