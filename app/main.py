from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.config import get_settings
from app.deps import DbSession
from app.errors import AppError
from app.routers import (accounts, activity, auth, dashboard, expenses, insights,
                         payments)


@asynccontextmanager
async def lifespan(app: FastAPI):
    if get_settings().ml_enabled:  # train now, not during the first payment
        from app.ml import model
        model.get_model()
    yield


app = FastAPI(
    title="Payment and Expense Tracker",
    version="0.6.1",
    lifespan=lifespan,
    description="A **simulated** payment environment. Balances are virtual; "
                "no real UPI or bank payment is ever made.",
)
app.include_router(auth.router)
app.include_router(accounts.router)
app.include_router(payments.router)
app.include_router(expenses.router)
app.include_router(activity.router)
app.include_router(dashboard.router)
app.include_router(insights.router)


@app.exception_handler(AppError)
def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
    content = {"code": exc.code, "message": exc.message}
    if exc.details is not None:
        content["details"] = exc.details
    return JSONResponse(status_code=exc.status_code, headers=exc.headers, content=content)


@app.exception_handler(RequestValidationError)
def handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    # Report which field failed without echoing the input (it may hold a password).
    errors = [{"field": ".".join(str(p) for p in e["loc"]), "message": e["msg"]}
              for e in exc.errors()]
    return JSONResponse(status_code=422, content={
        "code": "VALIDATION_ERROR", "message": "Invalid request", "errors": errors})


@app.get("/health", tags=["system"])
def health(db: DbSession):
    db.execute(text("SELECT 1"))
    return {"status": "ok"}
