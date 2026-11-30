"""Step 1 (quote) and step 2 (confirm and hold). Step 3 lives in settlement.py."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.errors import AppError
from app.models import Account, Notification, Transaction, User
from app.schemas import PaymentIn, PaymentOut, QuoteIn, QuoteOut
from app.services.accounts import get_account
from app.services.auth import check_pin
from app.services.common import (find_replay, lock_accounts, lock_user, new_txn_ref,
                                 request_hash, rupees)
from app.services.gateway import first_check_delay

PAYMENT_TYPES = ("PAYMENT", "TRANSFER")


def _primary_account(db: Session, user_id: int) -> Account | None:
    return db.scalar(select(Account).where(
        Account.user_id == user_id, Account.is_primary))


def _resolve_parties(db: Session, sender_id: int,
                     data: QuoteIn) -> tuple[User, Account, Account]:
    """Return (recipient, sender's account, recipient's account)."""
    recipient = db.scalar(select(User).where(User.phone == data.recipient_phone))
    if recipient is None:
        raise AppError(404, "RECIPIENT_NOT_FOUND", "No user has that phone number")
    if recipient.id == sender_id:
        raise AppError(422, "SELF_PAYMENT", "You cannot send money to yourself")

    if data.account_id is not None:
        source = get_account(db, sender_id, data.account_id)
    else:
        source = _primary_account(db, sender_id)
        if source is None:
            raise AppError(409, "NO_ACCOUNT", "Add an account before paying")

    target = _primary_account(db, recipient.id)
    if target is None:
        raise AppError(409, "RECIPIENT_NOT_READY",
                       "The recipient has not added an account yet")
    return recipient, source, target


def quote(db: Session, user_id: int, data: QuoteIn) -> QuoteOut:
    """A preview for the confirmation screen. Nothing is reserved or saved."""
    recipient, source, _ = _resolve_parties(db, user_id, data)
    return QuoteOut(
        recipient_name=recipient.full_name,
        amount_paise=data.amount_paise,
        from_account_id=source.id,
        available_paise=source.available_paise,
        sufficient_funds=source.available_paise >= data.amount_paise,
    )


def create_payment(db: Session, user_id: int, data: PaymentIn,
                   idempotency_key: str) -> tuple[Transaction, bool]:
    """Check the PIN, then hold the money. Returns (transaction, replayed).

    Everything below commits together or not at all.
    """
    fingerprint = request_hash(
        operation="payment", recipient_phone=data.recipient_phone,
        amount_paise=data.amount_paise, account_id=data.account_id,
        description=data.description,
    )  # the PIN is deliberately left out
    user = lock_user(db, user_id)
    check_pin(db, user, data.pin)

    existing = find_replay(db, user_id, idempotency_key, fingerprint)
    if existing is not None:
        db.commit()
        return existing, True

    recipient, source, target = _resolve_parties(db, user_id, data)
    # Only the sender's account is locked here; no money reaches the receiver yet.
    source = lock_accounts(db, Account.id == source.id)[0]

    now = datetime.now(timezone.utc)
    funded = source.available_paise >= data.amount_paise
    txn = Transaction(
        txn_ref=new_txn_ref(),
        initiated_by=user_id,
        sender_user_id=user_id,
        sender_account_id=source.id,
        receiver_user_id=recipient.id,
        receiver_account_id=target.id,
        amount_paise=data.amount_paise,
        type="PAYMENT" if recipient.role == "MERCHANT" else "TRANSFER",
        description=data.description or "",
        status="PENDING" if funded else "FAILED",
        failure_reason=None if funded else "INSUFFICIENT_FUNDS",
        idempotency_key=idempotency_key,
        request_hash=fingerprint,
        settle_after=(now + timedelta(seconds=first_check_delay(
            data.amount_paise, get_settings()))) if funded else None,
        completed_at=None if funded else now,
    )
    db.add(txn)
    db.flush()

    if funded:
        source.held_paise += data.amount_paise
    else:
        db.add(Notification(
            user_id=user_id, type="PAYMENT_FAILED",
            message=f"Payment of {rupees(data.amount_paise)} to {recipient.full_name} "
                    "failed: insufficient funds",
            dedupe_key=f"txn:{txn.id}:failed"))
    db.commit()
    db.refresh(txn)
    return txn, False


def describe(db: Session, txn: Transaction, viewer_id: int) -> PaymentOut:
    sent = txn.sender_user_id == viewer_id
    other = db.get(User, txn.receiver_user_id if sent else txn.sender_user_id)
    return PaymentOut(
        txn_ref=txn.txn_ref, type=txn.type, status=txn.status,
        failure_reason=txn.failure_reason, amount_paise=txn.amount_paise,
        description=txn.description, direction="SENT" if sent else "RECEIVED",
        counterparty_name=other.full_name, created_at=txn.created_at,
        completed_at=txn.completed_at,
    )


def get_payment(db: Session, user_id: int, txn_ref: str) -> Transaction:
    txn = db.scalar(select(Transaction).where(
        Transaction.txn_ref == txn_ref, Transaction.type.in_(PAYMENT_TYPES)))
    # The sender sees every state. The receiver sees only money that arrived.
    visible = txn is not None and (
        txn.sender_user_id == user_id
        or (txn.receiver_user_id == user_id and txn.status == "SUCCESS"))
    if not visible:
        raise AppError(404, "PAYMENT_NOT_FOUND", "Payment not found")
    return txn
