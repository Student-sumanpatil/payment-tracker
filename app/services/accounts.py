import hashlib
import json
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.errors import AppError
from app.models import Account, LedgerEntry, Notification, Transaction, User
from app.schemas import AccountIn, AccountPatch

IST = timezone(timedelta(hours=5, minutes=30))  # India has no daylight saving


def _lock_user(db: Session, user_id: int) -> None:
    """Make this user's money-related requests wait in line until commit.

    Lock order everywhere: the user row first, then account rows by ascending id.
    """
    db.execute(select(User.id).where(User.id == user_id).with_for_update(key_share=True))


def _lock_accounts(db: Session, condition) -> list[Account]:
    return list(db.scalars(
        select(Account).where(condition).order_by(Account.id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)  # re-read values under the lock
    ))


def list_accounts(db: Session, user_id: int) -> list[Account]:
    return list(db.scalars(
        select(Account).where(Account.user_id == user_id).order_by(Account.id)
    ))


def get_account(db: Session, user_id: int, account_id: int) -> Account:
    account = db.scalar(
        select(Account).where(Account.id == account_id, Account.user_id == user_id)
    )
    if account is None:
        # Same answer for "missing" and "someone else's", so ids reveal nothing.
        raise AppError(404, "ACCOUNT_NOT_FOUND", "Account not found")
    return account


def create_account(db: Session, user_id: int, data: AccountIn) -> Account:
    _lock_user(db, user_id)
    count = db.scalar(
        select(func.count()).select_from(Account).where(Account.user_id == user_id)
    )
    limit = get_settings().max_accounts_per_user
    if count >= limit:
        raise AppError(409, "ACCOUNT_LIMIT", f"You can add up to {limit} accounts")

    account = Account(
        user_id=user_id,
        type=data.type,
        nickname=data.nickname,
        bank_name=data.bank_name,
        # Generated, never typed in: the app must not collect real account numbers.
        masked_number=(f"XXXX{secrets.randbelow(10_000):04d}"
                       if data.type == "SAVINGS" else None),
        is_primary=count == 0,
    )
    db.add(account)
    db.commit()
    db.refresh(account)
    return account


def update_account(db: Session, user_id: int, account_id: int,
                   data: AccountPatch) -> Account:
    _lock_user(db, user_id)
    owned = _lock_accounts(db, Account.user_id == user_id)
    account = get_account(db, user_id, account_id)

    if data.nickname is not None:
        account.nickname = data.nickname
    if data.is_primary and not account.is_primary:
        for other in owned:
            other.is_primary = False
        db.flush()  # clear the old primary first; the unique index allows only one
        account.is_primary = True
    db.commit()
    return account


def _new_txn_ref() -> str:
    return f"TXN{datetime.now(IST):%Y%m%d}{secrets.token_hex(6).upper()}"


def _request_hash(**fields) -> str:
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()


def top_up(db: Session, user_id: int, account_id: int, amount_paise: int,
           idempotency_key: str) -> tuple[Transaction, Account, bool]:
    """Add simulated money. Returns (transaction, account, replayed).

    Everything below commits together or not at all.
    """
    request_hash = _request_hash(
        operation="topup", account_id=account_id, amount_paise=amount_paise
    )
    _lock_user(db, user_id)

    existing = db.scalar(select(Transaction).where(
        Transaction.initiated_by == user_id,
        Transaction.idempotency_key == idempotency_key,
    ))
    if existing is not None:
        if existing.request_hash != request_hash:
            raise AppError(409, "IDEMPOTENCY_KEY_REUSED",
                           "This Idempotency-Key was used for a different request")
        account = get_account(db, user_id, existing.receiver_account_id)
        return existing, account, True

    get_account(db, user_id, account_id)  # ownership check before locking
    system_id = db.scalar(select(Account.id).where(Account.type == "SYSTEM"))
    locked = {a.id: a for a in _lock_accounts(db, Account.id.in_([system_id, account_id]))}
    source, target = locked[system_id], locked[account_id]

    now = datetime.now(timezone.utc)
    txn = Transaction(
        txn_ref=_new_txn_ref(),
        initiated_by=user_id,
        sender_account_id=source.id,
        receiver_user_id=user_id,
        receiver_account_id=target.id,
        amount_paise=amount_paise,
        type="TOPUP",
        description="Simulated top-up",
        status="SUCCESS",
        idempotency_key=idempotency_key,
        request_hash=request_hash,
        completed_at=now,
    )
    db.add(txn)
    db.flush()  # assigns txn.id

    source.balance_paise -= amount_paise
    target.balance_paise += amount_paise
    rupees = f"{amount_paise // 100:,}.{amount_paise % 100:02d}"
    db.add_all([
        LedgerEntry(transaction_id=txn.id, account_id=source.id,
                    amount_paise=-amount_paise),
        LedgerEntry(transaction_id=txn.id, account_id=target.id,
                    amount_paise=amount_paise),
        Notification(user_id=user_id, type="TOPUP_SUCCESS",
                     message=f"Rs {rupees} (simulated) added to {target.nickname}",
                     dedupe_key=f"txn:{txn.id}:topup"),
    ])
    db.commit()
    db.refresh(txn)
    return txn, target, False
