"""Numbers for the dashboard, calculated by PostgreSQL from the stored records.

What the figures mean:
  income    successful money received from other users (a top-up is not income)
  expenses  cash expenses plus successful payments and transfers you sent
  balance   the sum of your accounts; available = balance minus held money
All dates are India dates.

Each function runs ONE statement, so its numbers come from one moment in time
even while the worker is settling payments.
"""
import csv
import io
from datetime import date, timedelta

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.schemas import CategorySpendOut, SummaryOut, TrendPoint, TrendsOut
from app.services import cash
from app.services.common import month_start, next_month, today_ist

_SUMMARY = text("""
    WITH money AS (
        SELECT COALESCE(SUM(balance_paise), 0) AS balance,
               COALESCE(SUM(held_paise), 0) AS held
          FROM accounts
         WHERE user_id = :user_id
    ), received AS (
        SELECT amount_paise,
               (created_at AT TIME ZONE 'Asia/Kolkata')::date AS received_on
          FROM transactions
         WHERE receiver_user_id = :user_id AND sender_user_id <> :user_id
           AND status = 'SUCCESS' AND type IN ('PAYMENT', 'TRANSFER')
    ), income AS (
        SELECT COALESCE(SUM(amount_paise) FILTER (
                   WHERE received_on >= :start AND received_on < :end), 0) AS in_month,
               COALESCE(SUM(amount_paise), 0) AS ever
          FROM received
    ), spending AS (
        SELECT COALESCE(SUM(amount_paise) FILTER (
                   WHERE source = 'CASH'
                     AND spent_on >= :start AND spent_on < :end), 0) AS cash,
               COALESCE(SUM(amount_paise) FILTER (
                   WHERE source = 'DIGITAL'
                     AND spent_on >= :start AND spent_on < :end), 0) AS digital,
               COALESCE(SUM(amount_paise), 0) AS ever
          FROM expense_items
         WHERE user_id = :user_id
    )
    SELECT money.balance, money.held, income.in_month, income.ever AS income_ever,
           spending.cash, spending.digital, spending.ever AS spending_ever
      FROM money, income, spending
""")


def summary(db: Session, user_id: int, month: date) -> SummaryOut:
    row = db.execute(_SUMMARY, {
        "user_id": user_id, "start": month, "end": next_month(month)}).one()
    # PostgreSQL returns SUM of BIGINT as an exact decimal; paise are whole numbers.
    balance, held, income, income_ever, cash_total, digital, spending_ever = map(int, row)
    return SummaryOut(
        month=f"{month:%Y-%m}", balance_paise=balance, held_paise=held,
        available_paise=balance - held, income_paise=income,
        expense_paise=cash_total + digital, cash_paise=cash_total,
        digital_paise=digital, total_income_paise=income_ever,
        total_expense_paise=spending_ever)


def by_category(db: Session, user_id: int, month: date) -> list[CategorySpendOut]:
    rows = db.execute(text("""
        SELECT MIN(c.id) AS category_id,
               COALESCE(c.name, 'Uncategorized') AS name,
               SUM(e.amount_paise) AS total_paise,
               COALESCE(SUM(e.amount_paise)
                        FILTER (WHERE e.source = 'CASH'), 0) AS cash_paise,
               COALESCE(SUM(e.amount_paise)
                        FILTER (WHERE e.source = 'DIGITAL'), 0) AS digital_paise,
               COUNT(*) AS count
          FROM expense_items e
          LEFT JOIN categories c ON c.id = e.category_id
         WHERE e.user_id = :user_id AND e.spent_on >= :start AND e.spent_on < :end
         GROUP BY COALESCE(c.name, 'Uncategorized')
         ORDER BY total_paise DESC, name
    """), {"user_id": user_id, "start": month, "end": next_month(month)})
    return [CategorySpendOut(**r) for r in rows.mappings()]


def _starts(period: str, count: int, today: date) -> list[date]:
    """The first day of each of the last `count` weeks (Mondays) or months."""
    if period == "week":
        monday = today - timedelta(days=today.weekday())
        return [monday - timedelta(weeks=n) for n in range(count - 1, -1, -1)]
    starts = [month_start(today)]
    while len(starts) < count:
        starts.append(month_start(starts[-1] - timedelta(days=1)))
    return starts[::-1]


def trends(db: Session, user_id: int, period: str, count: int) -> TrendsOut:
    today = today_ist()
    starts = _starts(period, count, today)
    rows = db.execute(text("""
        SELECT date_trunc(CAST(:period AS TEXT), spent_on::timestamp)::date AS start,
               source, SUM(amount_paise) AS total
          FROM expense_items
         WHERE user_id = :user_id AND spent_on >= :first AND spent_on <= :today
         GROUP BY 1, 2
    """), {"user_id": user_id, "period": period, "first": starts[0], "today": today})
    totals = {(r.start, r.source): int(r.total) for r in rows}
    points = []
    for start in starts:  # periods without spending still appear, as zero
        cash_total = totals.get((start, "CASH"), 0)
        digital = totals.get((start, "DIGITAL"), 0)
        points.append(TrendPoint(start=start, cash_paise=cash_total,
                                 digital_paise=digital,
                                 total_paise=cash_total + digital))
    return TrendsOut(period=period, points=points)


def _safe_cell(value: str) -> str:
    """Spreadsheets run text starting with these characters as a formula."""
    return f"'{value}" if value.startswith(("=", "+", "-", "@", "\t", "\r")) else value


def expenses_csv(db: Session, user_id: int, month: date) -> str:
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Date", "Source", "Reference", "Paid to", "Description",
                     "Category", "Amount (Rs)"])
    for row in cash.list_all_expenses(db, user_id, month):
        paise = row["amount_paise"]
        writer.writerow([
            row["spent_on"].isoformat(), row["source"], row["reference"],
            _safe_cell(row["payee"] or ""), _safe_cell(row["description"]),
            _safe_cell(row["category_name"]),
            f"{paise // 100}.{paise % 100:02d}"])
    return "﻿" + output.getvalue()  # the mark tells Excel the file is UTF-8
