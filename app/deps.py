from datetime import date
from typing import Annotated

from fastapi import Depends, Header, Query
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.db import get_db
from app.errors import AppError
from app.models import User
from app.schemas import MONTH_PATTERN
from app.security import decode_access_token
from app.services.common import month_start, today_ist

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")

DbSession = Annotated[Session, Depends(get_db)]


def get_current_user(db: DbSession, token: Annotated[str, Depends(oauth2_scheme)]) -> User:
    user_id = decode_access_token(token)
    user = db.get(User, user_id) if user_id is not None else None
    if user is None:
        raise AppError(401, "INVALID_TOKEN", "Please log in again",
                       {"WWW-Authenticate": "Bearer"})
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]

IdempotencyKey = Annotated[str, Header(
    alias="Idempotency-Key", min_length=8, max_length=100, pattern=r"^[A-Za-z0-9_-]+$",
    description="A new random value (such as a UUID) for each intended money movement; "
                "reuse it only when retrying that same request.")]


def month_query(month: Annotated[str | None, Query(
        pattern=MONTH_PATTERN, description="YYYY-MM; empty means this month")] = None
) -> date:
    return date.fromisoformat(f"{month}-01") if month else month_start(today_ist())


Month = Annotated[date, Depends(month_query)]
