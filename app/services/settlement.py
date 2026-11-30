"""Step 3: finish one PENDING payment, moving or releasing the held money."""
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Account, LedgerEntry, Notification, Transaction, User
from app.services import budgets, gateway
from app.services.common import IST, lock_accounts, rupees

log = logging.getLogger("settlement")


def settle_next(db: Session, now: datetime | None = None) -> tuple[str, str] | None:
    """Process one due payment. Returns (txn_ref, outcome), or None if none is due.

    Safe to run in several workers: SKIP LOCKED gives each a different payment.
    """
    now = now or datetime.now(timezone.utc)
    txn = db.scalars(
        select(Transaction)
        .where(Transaction.status == "PENDING", Transaction.settle_after <= now)
        .order_by(Transaction.settle_after, Transaction.id)
        .limit(1)
        .with_for_update(skip_locked=True, key_share=True)
        .execution_options(populate_existing=True)
    ).first()
    if txn is None:
        db.rollback()
        return None

    txn_id, txn_ref = txn.id, txn.txn_ref
    try:
        outcome = _settle(db, txn, now)
        db.commit()
    except Exception:
        db.rollback()  # nothing moved; the money stays held
        _postpone(db, txn_id, now)  # so one bad payment cannot block the queue
        raise
    return txn_ref, outcome


def _settle(db: Session, txn: Transaction, now: datetime) -> str:
    settings = get_settings()
    decision = gateway.decide(txn.amount_paise, txn.created_at, now, settings)

    if decision.outcome == "WAIT":
        deadline = txn.created_at + timedelta(seconds=settings.payment_expiry_seconds)
        txn.settle_after = min(
            now + timedelta(seconds=settings.retry_delay_seconds), deadline)
        return "WAIT"

    accounts = {a.id: a for a in lock_accounts(db, Account.id.in_(
        [txn.sender_account_id, txn.receiver_account_id]))}
    sender = accounts[txn.sender_account_id]
    receiver = accounts[txn.receiver_account_id]
    amount = txn.amount_paise
    sender_name = db.get(User, txn.sender_user_id).full_name
    receiver_name = db.get(User, txn.receiver_user_id).full_name

    sender.held_paise -= amount  # release the hold either way
    txn.status = decision.outcome
    txn.failure_reason = decision.reason
    txn.completed_at = now

    if decision.outcome == "SUCCESS":
        sender.balance_paise -= amount
        receiver.balance_paise += amount
        db.add_all([
            LedgerEntry(transaction_id=txn.id, account_id=sender.id,
                        amount_paise=-amount),
            LedgerEntry(transaction_id=txn.id, account_id=receiver.id,
                        amount_paise=amount),
            Notification(
                user_id=txn.sender_user_id, type="PAYMENT_SENT",
                message=f"{rupees(amount)} (simulated) sent to {receiver_name}",
                dedupe_key=f"txn:{txn.id}:sent"),
            Notification(
                user_id=txn.receiver_user_id, type="PAYMENT_RECEIVED",
                message=f"{rupees(amount)} (simulated) received from {sender_name}",
                dedupe_key=f"txn:{txn.id}:received"),
        ])
        budgets.send_alerts(db, txn.sender_user_id,
                            txn.created_at.astimezone(IST).date(), {txn.category_id})
    else:
        reason = decision.reason.replace("_", " ").lower()
        db.add(Notification(
            user_id=txn.sender_user_id, type="PAYMENT_FAILED",
            message=f"Payment of {rupees(amount)} to {receiver_name} failed: {reason}",
            dedupe_key=f"txn:{txn.id}:failed"))
    return decision.outcome


def _postpone(db: Session, txn_id: int, now: datetime) -> None:
    try:
        delay = timedelta(seconds=get_settings().retry_delay_seconds)
        db.execute(update(Transaction)
                   .where(Transaction.id == txn_id, Transaction.status == "PENDING")
                   .values(settle_after=now + delay))
        db.commit()
    except Exception:
        db.rollback()
        log.exception("could not postpone transaction %s", txn_id)
