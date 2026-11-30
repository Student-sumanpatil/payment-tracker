from typing import Annotated

from fastapi import APIRouter, Path, Response

from app.deps import CurrentUser, DbSession, IdempotencyKey
from app.schemas import (CategoryChange, PaymentIn, PaymentOut, PaymentResult, QuoteIn,
                         QuoteOut)
from app.services import payments as service

router = APIRouter(prefix="/payments", tags=["payments"])

TxnRef = Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]{1,40}$")]


@router.post("/quote", response_model=QuoteOut)
def quote(data: QuoteIn, user: CurrentUser, db: DbSession):
    """Preview who will be paid and whether the balance is enough."""
    return service.quote(db, user.id, data)


@router.post("", response_model=PaymentResult, status_code=201,
             responses={200: {"model": PaymentResult,
                              "description": "Replay of an earlier request"}})
def pay(data: PaymentIn, key: IdempotencyKey, response: Response,
        user: CurrentUser, db: DbSession):
    """Hold the money. The worker then marks the payment SUCCESS or FAILED."""
    txn, replayed = service.create_payment(db, user.id, data, key)
    if replayed:
        response.status_code = 200
    return {"payment": service.describe(db, txn, user.id), "replayed": replayed}


@router.get("/{txn_ref}", response_model=PaymentOut)
def get_payment(txn_ref: TxnRef, user: CurrentUser, db: DbSession):
    """Check the current status of a payment."""
    return service.describe(db, service.get_payment(db, user.id, txn_ref), user.id)


@router.patch("/{txn_ref}/category", response_model=PaymentOut)
def change_category(txn_ref: TxnRef, data: CategoryChange, user: CurrentUser,
                    db: DbSession):
    """Correct the category of a successful payment. It is remembered for next time."""
    txn = service.change_category(db, user.id, txn_ref, data.category_id)
    return service.describe(db, txn, user.id)
