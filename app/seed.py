"""Create the simulated merchants:  python -m app.seed

Safe to run more than once. Merchants cannot log in: their password is random
and never shown. They exist only to receive simulated payments.
"""
import secrets

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.db import engine
from app.models import Account, User
from app.security import hash_password

MERCHANTS = [
    ("8000000001", "swiggy", "Swiggy (demo)"),
    ("8000000002", "zomato", "Zomato (demo)"),
    ("8000000003", "uber", "Uber (demo)"),
    ("8000000004", "ola", "Ola (demo)"),
    ("8000000005", "amazon", "Amazon (demo)"),
    ("8000000006", "flipkart", "Flipkart (demo)"),
    ("8000000007", "netflix", "Netflix (demo)"),
    ("8000000008", "spotify", "Spotify (demo)"),
    ("8000000009", "electricity", "City Electricity Board (demo)"),
]


def seed(db: Session) -> list[tuple[str, str, bool]]:
    """Returns (phone, name, created) for each merchant."""
    report = []
    for phone, slug, name in MERCHANTS:
        email = f"{slug}@merchant.example"
        taken = db.scalar(select(User.id).where(
            or_(User.phone == phone, User.email == email)))
        if taken is None:
            merchant = User(email=email, phone=phone, full_name=name, role="MERCHANT",
                            password_hash=hash_password(secrets.token_urlsafe(32)))
            db.add(merchant)
            db.flush()
            db.add(Account(user_id=merchant.id, type="WALLET", nickname="Business",
                           is_primary=True))
        report.append((phone, name, taken is None))
    db.commit()
    return report


if __name__ == "__main__":
    with Session(engine) as session:
        for phone, name, created in seed(session):
            print(f"{phone}  {name:32} {'created' if created else 'already there'}")
