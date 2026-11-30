"""A pretend bank. Outcomes depend on the amount, so demos are predictable.

    ends in .13  ->  the bank declines it
    ends in .17  ->  slow: stays PENDING for about 30 seconds, then succeeds
    ends in .19  ->  the bank never answers; the payment expires
    anything else -> succeeds after a few seconds
"""
from datetime import datetime, timedelta
from typing import Literal, NamedTuple

from app.config import Settings


class Decision(NamedTuple):
    outcome: Literal["SUCCESS", "FAILED", "WAIT"]
    reason: str | None = None


def first_check_delay(amount_paise: int, settings: Settings) -> int:
    if amount_paise % 100 == 17:
        return settings.slow_delay_seconds
    return settings.settle_delay_seconds


def decide(amount_paise: int, created_at: datetime, now: datetime,
           settings: Settings) -> Decision:
    # Expiry comes first: a payment that waited too long fails whatever its amount.
    if now >= created_at + timedelta(seconds=settings.payment_expiry_seconds):
        return Decision("FAILED", "TIMEOUT")
    ending = amount_paise % 100
    if ending == 13:
        return Decision("FAILED", "BANK_DECLINED")
    if ending == 19:
        return Decision("WAIT")
    return Decision("SUCCESS")
