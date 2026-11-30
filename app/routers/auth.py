from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.security import OAuth2PasswordRequestForm

from app.deps import CurrentUser, DbSession
from app.schemas import PinIn, RegisterIn, TokenOut, UserOut
from app.services import auth as service

router = APIRouter(tags=["auth"])


@router.post("/auth/register", response_model=UserOut, status_code=201)
def register(data: RegisterIn, db: DbSession):
    return service.register(db, data)


@router.post("/auth/login", response_model=TokenOut)
def login(db: DbSession, form: Annotated[OAuth2PasswordRequestForm, Depends()]):
    """Put the email in the `username` field."""
    return TokenOut(access_token=service.login(db, form.username, form.password))


@router.get("/me", response_model=UserOut)
def me(user: CurrentUser):
    return user


@router.put("/me/pin", status_code=204)
def set_pin(data: PinIn, user: CurrentUser, db: DbSession):
    """Create or change your 4 or 6 digit payment PIN."""
    service.set_pin(db, user.id, data.pin, data.password)
