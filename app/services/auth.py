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
    settings = get_settings()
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
        raise invalid

    user.failed_login_attempts = 0
    user.locked_until = None
    db.commit()
    return create_access_token(user.id)
