from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.errors import AppError
from app.models import User
from app.schemas import RegisterIn
from app.security import (DUMMY_HASH, create_access_token, hash_password,
                          verify_password)
from app.services.common import lock_user


def register(db: Session, data: RegisterIn) -> User:
    user = User(
        email=data.email.lower(),
        phone=data.phone,
        full_name=data.full_name,
        password_hash=hash_password(data.password),
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        # 23505 = unique violation. Anything else is a bug and should surface.
        if getattr(exc.orig, "sqlstate", None) != "23505":
            raise
        raise AppError(409, "ALREADY_REGISTERED",
                       "That email or phone number is already registered") from exc
    return user


def login(db: Session, email: str, password: str) -> str:
    invalid = AppError(401, "INVALID_CREDENTIALS", "Wrong email or password",
                       {"WWW-Authenticate": "Bearer"})
    if "\x00" in email or len(password) > 128:
        raise invalid

    # The row lock makes parallel guesses wait in line, so none escapes the counter.
    user = db.scalar(
        select(User).where(User.email == email.strip().lower())
        .with_for_update(key_share=True)
    )
    if user is None:
        verify_password(DUMMY_HASH, password)
        raise invalid

    _check_password(db, user, password, invalid)
    db.commit()
    return create_access_token(user.id)


def _check_password(db: Session, user: User, password: str, wrong: AppError) -> None:
    """Verify a password with lockout. The caller must hold the user's row lock."""
    settings = get_settings()
    now = datetime.now(timezone.utc)
    if user.locked_until and user.locked_until > now:
        wait = int((user.locked_until - now).total_seconds()) + 1
        raise AppError(429, "ACCOUNT_LOCKED", "Too many failed attempts. Try again later.",
                       {"Retry-After": str(wait)})

    if not verify_password(user.password_hash, password):
        user.failed_login_attempts += 1
        if user.failed_login_attempts >= settings.max_failed_logins:
            user.locked_until = now + timedelta(minutes=settings.lockout_minutes)
            user.failed_login_attempts = 0
        db.commit()  # save the counter before raising, or it would be rolled back
        raise wrong

    user.failed_login_attempts = 0
    user.locked_until = None


def set_pin(db: Session, user_id: int, pin: str, password: str) -> None:
    """Create or change the payment PIN. Needs the password, not just a token."""
    user = lock_user(db, user_id)
    _check_password(db, user, password,
                    AppError(403, "WRONG_PASSWORD", "Wrong password"))
    user.pin_hash = hash_password(pin)
    user.failed_pin_attempts = 0
    user.pin_locked_until = None
    db.commit()


def check_pin(db: Session, user: User, pin: str) -> None:
    """Verify the PIN with lockout. The caller must hold the user's row lock."""
    settings = get_settings()
    if user.pin_hash is None:
        raise AppError(409, "PIN_NOT_SET", "Set a payment PIN first")
    now = datetime.now(timezone.utc)
    if user.pin_locked_until and user.pin_locked_until > now:
        wait = int((user.pin_locked_until - now).total_seconds()) + 1
        raise AppError(429, "PIN_LOCKED", "Too many wrong PINs. Try again later.",
                       {"Retry-After": str(wait)})

    if not verify_password(user.pin_hash, pin):
        user.failed_pin_attempts += 1
        if user.failed_pin_attempts >= settings.max_failed_pins:
            user.pin_locked_until = now + timedelta(minutes=settings.lockout_minutes)
            user.failed_pin_attempts = 0
        db.commit()
        raise AppError(403, "WRONG_PIN", "Wrong payment PIN")

    user.failed_pin_attempts = 0
    user.pin_locked_until = None
