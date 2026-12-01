"""Step 1 (quote) and step 2 (confirm and hold). Step 3 lives in settlement.py."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.errors import AppError
from app.models import Account, Category, Notification, Transaction, User
from app.schemas import PaymentIn, PaymentOut, QuoteIn, QuoteOut
from app.services import budgets, categorizer
from app.services.accounts import get_account
from app.services.auth import check_pin
from app.services.common import (IST, find_replay, lock_accounts, lock_user, new_txn_ref,
                                 request_hash, rupees, today_ist)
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


def _categorize(db: Session, user_id: int, recipient: User, data: QuoteIn,
                may_call_llm: bool = False
                ) -> tuple[categorizer.Suggestion, str | None]:
    """Return (automatic suggestion, key under which a correction is remembered)."""
    merchant = recipient.role == "MERCHANT"
    key = categorizer.payee_key(recipient.id, merchant, data.description)
    suggestion = categorizer.suggest(
        db, user_id, key=key, description=data.description,
        merchant_name=recipient.full_name if merchant else None,
        is_transfer=not merchant, may_call_llm=may_call_llm)
    return suggestion, key


def quote(db: Session, user_id: int, data: QuoteIn) -> QuoteOut:
    """A preview for the confirmation screen. Nothing is reserved or saved."""
    recipient, source, _ = _resolve_parties(db, user_id, data)
    # Only a preview may wait for the LLM. The payment itself reads the saved answer.
    suggestion, _ = _categorize(db, user_id, recipient, data,
                                may_call_llm=data.category_id is None)
    category = categorizer.require_category(
        db, user_id, data.category_id or suggestion.category_id)
    own_choice = category.id != suggestion.category_id
    db.refresh(source)  # the balance may have changed while the LLM was answering
    return QuoteOut(
        category_id=category.id,
        category_name=category.name,
        category_method="USER" if own_choice else suggestion.method,
        category_confidence=None if own_choice else suggestion.confidence,
        budgets_exceeded=budgets.exceeded(
            db, user_id, today_ist(), category.id, data.amount_paise),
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
        description=data.description, category_id=data.category_id,
    )  # the PIN and budget approvals are deliberately left out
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
    suggestion, key = _categorize(db, user_id, recipient, data)
    category = categorizer.decide(db, user_id, suggestion, data.category_id, key)
    txn_ref = new_txn_ref()
    if funded:  # a payment that cannot happen never raises a limit
        problems = budgets.exceeded(
            db, user_id, today_ist(), category.category_id, data.amount_paise)
        budgets.require_approval(db, problems, data.budget_increases,
                                 f"Approved for payment {txn_ref}")
    txn = Transaction(
        txn_ref=txn_ref,
        category_id=category.category_id,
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
    categorizer.record(db, category, transaction_id=txn.id, replaced=suggestion)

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
    category = db.get(Category, txn.category_id) if sent and txn.category_id else None
    return PaymentOut(
        category_name=category.name if category else None,  # private to the sender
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


def change_category(db: Session, user_id: int, txn_ref: str,
                    category_id: int) -> Transaction:
    """Correct a completed payment. The money has moved, so budgets only notify."""
    lock_user(db, user_id)
    txn = get_payment(db, user_id, txn_ref)
    if txn.sender_user_id != user_id:
        raise AppError(404, "PAYMENT_NOT_FOUND", "Payment not found")
    if txn.status != "SUCCESS":
        raise AppError(409, "PAYMENT_NOT_COMPLETED",
                       "Only a successful payment can be recategorized")
    categorizer.require_category(db, user_id, category_id)
    if txn.category_id != category_id:
        receiver = db.get(User, txn.receiver_user_id)
        key = categorizer.payee_key(
            receiver.id, txn.type == "PAYMENT", txn.description)
        categorizer.learn(db, user_id, key, category_id)
        txn.category_id = category_id
        categorizer.record(db, categorizer.Suggestion(category_id, "USER"),
                           transaction_id=txn.id)
        spent_on = txn.created_at.astimezone(IST).date()
        budgets.send_alerts(db, user_id, spent_on, {category_id})
    db.commit()
    return txn
