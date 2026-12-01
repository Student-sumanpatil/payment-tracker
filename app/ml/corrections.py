"""Export the categories users chose themselves:  python -m app.ml.corrections out.csv

READ THE FILE before using it: delete private or wrong rows. Then check whether
the rows help:  python -m app.ml.evaluate --extra out.csv
Add them to data/training.csv only if the fixed test set gets better.
"""
import csv
import sys
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db import engine
from app.ml import model
from app.ml.text import clean_for_ai

# The latest decision of each expense, where that decision was the user's own.
QUERY = text("""
    SELECT COALESCE(t.description, e.description) AS description, c.name
      FROM (SELECT DISTINCT ON (transaction_id, cash_expense_id) *
              FROM categorization_results
             ORDER BY transaction_id, cash_expense_id, id DESC) r
      JOIN categories c ON c.id = r.category_id AND c.user_id IS NULL
      LEFT JOIN transactions t ON t.id = r.transaction_id
      LEFT JOIN cash_expenses e ON e.id = r.cash_expense_id
     WHERE r.method = 'USER'
     ORDER BY r.id
""")


def export(db: Session) -> list[tuple[str, str]]:
    classes = {e.category for e in model.load_examples(model.TRAINING_FILE)}
    rows: dict[str, str] = {}
    for description, category in db.execute(QUERY):
        cleaned = clean_for_ai(description)
        if category in ("Transfers", "Uncategorized"):
            category = model.OTHER
        if cleaned and category in classes:
            rows[cleaned] = category  # the newest choice wins
    return list(rows.items())


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python -m app.ml.corrections out.csv")
    if Path(sys.argv[1]).exists():
        raise SystemExit(f"{sys.argv[1]} already exists. Choose another name.")
    with Session(engine) as db:
        rows = export(db)
    with open(sys.argv[1], "x", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["text", "category"])
        writer.writerows(rows)
    print(f"{len(rows)} corrected examples written to {sys.argv[1]}")


if __name__ == "__main__":
    main()
