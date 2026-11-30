from typing import Annotated

from fastapi import APIRouter, Header, Path, Response

from app.deps import CurrentUser, DbSession
from app.schemas import AccountIn, AccountOut, AccountPatch, TopupIn, TopupOut
from app.services import accounts as service

router = APIRouter(prefix="/accounts", tags=["accounts"])

AccountId = Annotated[int, Path(gt=0, le=2**63 - 1)]
IdempotencyKey = Annotated[str, Header(
    alias="Idempotency-Key", min_length=8, max_length=100, pattern=r"^[A-Za-z0-9_-]+$",
    description="A new random value (such as a UUID) per intended top-up; "
                "reuse it only when retrying that same request.")]


@router.get("", response_model=list[AccountOut])
def list_accounts(user: CurrentUser, db: DbSession):
    return service.list_accounts(db, user.id)


@router.post("", response_model=AccountOut, status_code=201)
def create_account(data: AccountIn, user: CurrentUser, db: DbSession):
    return service.create_account(db, user.id, data)


@router.get("/{account_id}", response_model=AccountOut)
def get_account(account_id: AccountId, user: CurrentUser, db: DbSession):
    return service.get_account(db, user.id, account_id)


@router.patch("/{account_id}", response_model=AccountOut)
def update_account(account_id: AccountId, data: AccountPatch,
                   user: CurrentUser, db: DbSession):
    return service.update_account(db, user.id, account_id, data)


@router.post("/{account_id}/topup", response_model=TopupOut, status_code=201,
             responses={200: {"model": TopupOut, "description": "Replay of an earlier request"}})
def top_up(account_id: AccountId, data: TopupIn, key: IdempotencyKey,
           response: Response, user: CurrentUser, db: DbSession):
    txn, account, replayed = service.top_up(db, user.id, account_id, data.amount_paise, key)
    if replayed:
        response.status_code = 200
    return {"transaction": txn, "account": account, "replayed": replayed}
