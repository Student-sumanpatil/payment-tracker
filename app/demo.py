"""Fill a development database with believable demo data:  python -m app.demo

Everything goes through the same service functions the API uses, so the demo
data obeys every rule (ledger, budgets, categorizer, PIN). Safe to run twice:
if the demo users already exist, nothing is added.

Demo logins (password and PIN are public, because this is only sample data):
    asha@demo.example   password  DemoPass123   PIN 4821
    ravi@demo.example   password  DemoPass123   PIN 4821

Refuses to run when ENVIRONMENT=production.
"""
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import engine
from app.models import Budget, Category, Transaction, User
from app.schemas import (AccountIn, BudgetIn, CashIn, PaymentIn, RegisterIn)
from app.seed import seed
from app.services import accounts, auth, budgets, cash, payments, settlement
from app.services.common import month_start, today_ist

PASSWORD = "DemoPass123"
PIN = "4821"
USERS = [
    ("asha@demo.example", "9000000001", "Asha Demo"),
    ("ravi@demo.example", "9000000002", "Ravi Demo"),
]

# (days ago, rupees, description) - the categorizer decides the category.
CASH = [
    (1, 60, "chai and samosa"), (2, 120, "auto rickshaw to office"),
    (3, 450, "groceries from local market"), (4, 90, "lunch at canteen"),
    (6, 250, "movie ticket"), (8, 180, "bus pass recharge"),
    (11, 700, "vegetables and fruits"), (14, 320, "dinner with friends"),
    (20, 150, "metro card recharge"), (27, 540, "tea and snacks for guests"),
    (35, 800, "grocery shopping"), (41, 210, "taxi to station"),
    (48, 360, "restaurant lunch"), (57, 130, "bus ticket"),
    (66, 900, "monthly groceries"), (75, 280, "cinema popcorn"),
]
# Digital payments to the pretend merchants: (phone, rupees, description).
# The last one ends in .13 so the pretend bank refuses it (shows a Failed payment).
PAYMENTS = [
    ("8000000001", 349.00, "Swiggy dinner"),
    ("8000000003", 186.00, "Uber ride home"),
    ("8000000007", 499.00, "Netflix monthly plan"),
    ("8000000009", 1240.00, "Electricity bill"),
    ("8000000005", 899.00, "Amazon order"),
    ("8000000002", 100.13, "Zomato lunch (will fail on purpose)"),
]


def _paise(rupees: float) -> int:
    return round(rupees * 100)


def _state(db: Session, email: str) -> str:
    """"missing", "done", or "half" (an earlier run stopped part-way)."""
    user_id = db.scalar(select(User.id).where(User.email == email))
    if user_id is None:
        return "missing"
    has_budget = db.scalar(select(Budget.id).where(Budget.user_id == user_id).limit(1))
    return "done" if has_budget else "half"


def _build_user(db: Session, email: str, phone: str, name: str, scale: float) -> dict:
    user = auth.register(db, RegisterIn(
        email=email, phone=phone, full_name=name, password=PASSWORD))
    bank = accounts.create_account(db, user.id, AccountIn(
        type="SAVINGS", nickname="Salary account", bank_name="Demo Bank"))
    wallet = accounts.create_account(db, user.id, AccountIn(
        type="WALLET", nickname="Pocket wallet"))
    auth.set_pin(db, user.id, PIN, PASSWORD)
    accounts.top_up(db, user.id, bank.id, _paise(50000), f"demo-{phone}-bank")
    accounts.top_up(db, user.id, wallet.id, _paise(3000), f"demo-{phone}-wallet")

    today = today_ist()
    for days_ago, rupees, desc in CASH:
        cash.add(db, user.id, CashIn(
            amount_paise=_paise(rupees * scale), description=desc,
            spent_on=today - timedelta(days=days_ago)))

    for i, (merchant, rupees, desc) in enumerate(PAYMENTS):
        payments.create_payment(db, user.id, PaymentIn(
            recipient_phone=merchant, amount_paise=_paise(rupees * scale if rupees % 1 == 0 else rupees),
            description=desc, pin=PIN), f"demo-{phone}-pay-{i}")
    # Let the pretend bank answer right away instead of waiting for the worker.
    later = datetime.now(timezone.utc) + timedelta(seconds=30)  # past the 3s delay, before the 120s expiry
    while settlement.settle_next(db, now=later) is not None:
        pass

    # Budgets last, sized from this month's real spending so alerts are visible.
    month = month_start(today)
    spent = {k: int(v) for k, v in db.execute(text(
        "SELECT category_id, SUM(amount_paise) FROM expense_items "
        "WHERE user_id = :u AND date_trunc('month', spent_on) = :m "
        "GROUP BY category_id"), {"u": user.id, "m": month}).all()}
    total = int(sum(spent.values())) or _paise(1000)
    budgets.create_budget(db, user.id, BudgetIn(
        month=month.strftime("%Y-%m"), limit_paise=max(_paise(10000), int(total * 1.15))))
    food = db.scalar(select(Category.id).where(Category.name == "Food"))
    if spent.get(food):
        budgets.create_budget(db, user.id, BudgetIn(
            month=month.strftime("%Y-%m"), category_id=food,
            limit_paise=int(spent[food] / 0.92)))  # about 92% used: alert shown
    return {"email": email, "transactions": db.scalar(
        select(func.count(Transaction.id)).where(Transaction.sender_user_id == user.id))}


def run(db: Session) -> list[dict]:
    if get_settings().environment == "production":
        raise SystemExit("Refusing to add demo data when ENVIRONMENT=production.")
    seed(db)
    states = [_state(db, email) for email, _, _ in USERS]
    if "half" in states:
        raise SystemExit("A previous demo run stopped half-way. Reset the database "
                         "(docker compose down -v) and run it again.")
    return [_build_user(db, email, phone, name, scale)
            for (email, phone, name), scale, state in zip(USERS, (1.0, 1.5), states)
            if state == "missing"]


if __name__ == "__main__":
    with Session(engine) as session:
        created = run(session)
    if not created:
        print("Demo data is already there. Nothing added.")
    else:
        for row in created:
            print(f"created {row['email']} with {row['transactions']} payments/top-ups")
        print(f"\nLog in with  asha@demo.example  /  {PASSWORD}   (payment PIN {PIN})")
