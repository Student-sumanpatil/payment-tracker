"""Global category rules, categories for older payments, spend date = initiation date.

Revision ID: 0003
Revises: 0002
"""
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


RULES = {
    "Food": ["swiggy", "zomato", "restaurant", "cafe", "canteen", "food", "breakfast",
             "lunch", "dinner", "snacks", "tea", "coffee", "pizza", "grocery", "groceries"],
    "Transportation": ["uber", "ola", "rapido", "auto", "rickshaw", "cab", "taxi", "bus",
                       "metro", "train", "petrol", "diesel", "fuel", "parking"],
    "Shopping": ["amazon", "flipkart", "myntra", "shopping", "clothes", "shoes"],
    "Utilities": ["electricity", "water bill", "gas bill", "recharge", "broadband",
                  "wifi", "internet bill"],
    "Entertainment": ["netflix", "spotify", "hotstar", "movie", "cinema", "concert"],
}

# A payment counts on the day it was made, even if the bank settles it after midnight.
VIEW = """
    CREATE OR REPLACE VIEW expense_items AS
    SELECT 'DIGITAL' AS source, id AS source_id, sender_user_id AS user_id,
           amount_paise, category_id, description,
           ({column} AT TIME ZONE 'Asia/Kolkata')::date AS spent_on
      FROM transactions
     WHERE status = 'SUCCESS' AND type IN ('PAYMENT', 'TRANSFER')
    UNION ALL
    SELECT 'CASH', id, user_id, amount_paise, category_id, description, spent_on
      FROM cash_expenses
     WHERE deleted_at IS NULL
"""


def upgrade() -> None:
    for category, patterns in RULES.items():
        for pattern in patterns:
            op.execute(
                "INSERT INTO category_rules (pattern, category_id) "
                f"SELECT '{pattern}', id FROM categories "
                f"WHERE user_id IS NULL AND name = '{category}'")
    # Payments made before categorization existed.
    for txn_type, category in (("TRANSFER", "Transfers"), ("PAYMENT", "Uncategorized")):
        op.execute(
            "UPDATE transactions SET category_id = (SELECT id FROM categories "
            f"WHERE user_id IS NULL AND name = '{category}') "
            f"WHERE type = '{txn_type}' AND category_id IS NULL")
    op.execute(VIEW.format(column="created_at"))


def downgrade() -> None:
    op.execute(VIEW.format(column="completed_at"))
    op.execute("DELETE FROM category_rules WHERE user_id IS NULL")
