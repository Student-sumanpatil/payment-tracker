"""A monthly summary in plain sentences.

The app calculates every figure and can always write the sentences itself. If the
user asks, the LLM words them instead. It receives category totals and budgets
only: no names, shops or descriptions. Its text is rejected if it contains a
number or a category that is not in those figures. That check cannot tell whether
a correct number is attached to the wrong thing, so the screen also shows the
figures themselves.
"""
import hashlib
import json
import re
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import MonthlySummary
from app.schemas import SummaryCategory, SummaryTextOut
from app.services import ai_limits, budgets, llm
from app.services.ask import category_names
from app.services.common import month_start, next_month, rupees, today_ist

INSTRUCTION = """You write a short monthly spending summary for the person who spent
the money, using the JSON figures given. Write 3 to 5 short, simple sentences in
English, speaking to them as "you".
- Use only the figures given and copy every number exactly as written.
- Do not calculate, round or estimate any number.
- Mention only categories that appear in the figures.
- Do not give financial advice or guess reasons.
- If "month_complete" is false, say that this is the month so far."""

REJECTED = ("The AI text contained something that is not in your figures, so this is "
            "the app's own summary.")


def _period(first: date, last: date) -> str:
    if first == last:
        return f"{first.day} {first:%B %Y}"
    return f"{first.day} to {last.day} {first:%B %Y}"


def facts(db: Session, user_id: int, month: date, today: date) -> dict:
    """Every figure the summary may use, already formatted."""
    end = next_month(month) - timedelta(days=1)
    running = month <= today <= end
    through = today if running else end
    previous = month_start(month - timedelta(days=1))
    previous_end = month - timedelta(days=1)
    if running:  # compare the same days, not part of a month with a whole month
        previous_end = min(previous + (through - month), previous_end)

    rows = db.execute(text("""
        SELECT COALESCE(c.name, 'Uncategorized') AS category, e.source,
               e.spent_on >= :month AS current,
               SUM(e.amount_paise) AS total, COUNT(*) AS number
          FROM expense_items e
          LEFT JOIN categories c ON c.id = e.category_id
         WHERE e.user_id = :user_id
           AND (e.spent_on BETWEEN :month AND :through
                OR e.spent_on BETWEEN :previous AND :previous_end)
         GROUP BY 1, 2, 3
    """), {"user_id": user_id, "month": month, "through": through,
           "previous": previous, "previous_end": previous_end}).all()

    now: dict[str, int] = {}
    before: dict[str, int] = {}
    sources = {"CASH": 0, "DIGITAL": 0}
    number = 0
    for row in rows:
        target = now if row.current else before
        target[row.category] = target.get(row.category, 0) + int(row.total)
        if row.current:
            sources[row.source] += int(row.total)
            number += row.number
    total, previous_total = sum(now.values()), sum(before.values())
    difference = total - previous_total

    spent_budgets = []
    for budget in budgets.list_budgets(db, user_id, month):
        if budget.remaining_paise < 0:
            state = "over"
        elif budget.remaining_paise == 0:
            state = "limit reached"
        else:
            state = "near the limit" if budget.percent_used >= 80 else "within"
        spent_budgets.append({
            "name": budget.name, "limit": rupees(budget.limit_paise),
            # includes money held for pending payments, as budget alerts do
            "used": rupees(budget.limit_paise - budget.remaining_paise),
            "percent_used": budget.percent_used, "state": state})

    return {
        "month": f"{month:%B %Y}",
        "period": _period(month, through) if through >= month else f"{month:%B %Y}",
        "month_complete": not running and end < today,
        "total": rupees(total), "total_paise": total, "number_of_expenses": number,
        "previous_period": _period(previous, previous_end),
        "previous_total": rupees(previous_total),
        "previous_total_paise": previous_total,
        "change": rupees(abs(difference)),
        "change_direction": "more" if difference > 0 else
                            "less" if difference < 0 else "the same",
        "change_percent": round(100 * abs(difference) / previous_total)
                          if previous_total else None,
        "cash": rupees(sources["CASH"]), "digital": rupees(sources["DIGITAL"]),
        "categories": [
            {"name": name, "amount": rupees(amount), "amount_paise": amount,
             "share_percent": round(100 * amount / total),
             "previous_amount": rupees(before.get(name, 0)),
             "previous_amount_paise": before.get(name, 0),
             "rise_paise": amount - before.get(name, 0),
             "rise": rupees(max(amount - before.get(name, 0), 0))}
            for name, amount in sorted(now.items(), key=lambda i: (-i[1], i[0]))],
        "budgets": spent_budgets,
    }


def app_sentences(f: dict) -> list[str]:
    """The summary written by the app itself. Always available and exact."""
    count = f["number_of_expenses"]
    if not count:
        so_far = "" if f["month_complete"] else " so far"
        return [f"No expenses are recorded for {f['month']}{so_far}."]
    number = f"{count} expense{'' if count == 1 else 's'}"
    if f["month_complete"]:
        lines = [f"You spent {f['total']} in {f['month']}, across {number}."]
    else:
        lines = [f"So far in {f['month']} you have spent {f['total']}, across "
                 f"{number}."]
    if not f["previous_total_paise"]:
        lines.append(f"There is no spending for {f['previous_period']} to compare "
                     "with.")
    elif f["change_direction"] == "the same":
        lines.append(f"That is the same as for {f['previous_period']}.")
    else:
        lines.append(
            f"That is {f['change']} ({f['change_percent']}%) "
            f"{f['change_direction']} than for {f['previous_period']} "
            f"({f['previous_total']}).")
    top = f["categories"][0]
    lines.append(f"{top['name']} was the biggest category: {top['amount']}, "
                 f"{top['share_percent']}% of the total.")
    risen = max(f["categories"], key=lambda c: c["rise_paise"])
    if f["previous_total_paise"] and risen["rise_paise"] > 0:
        lines.append(f"{risen['name']} rose the most, by {risen['rise']}.")
    lines.append(f"Digital payments came to {f['digital']} and cash to {f['cash']}.")
    troubled = [b for b in f["budgets"] if b["state"] != "within"]
    for budget in troubled:
        lines.append(f"{budget['name']} budget: {budget['state']}, {budget['used']} "
                     f"of {budget['limit']} used.")
    if f["budgets"] and not troubled:
        lines.append("All your budgets for the month are within their limits.")
    return lines


def _for_llm(f: dict) -> dict:
    """The figures without the internal raw values."""
    def public(item: dict) -> dict:
        return {k: v for k, v in item.items() if not k.endswith("_paise")}

    sent = public(f)
    sent["categories"] = [public(c) for c in f["categories"]]
    return sent


_NUMBER = re.compile(r"\d+(?:,\d+)*(?:\.\d+)?")


def _numbers(value: str) -> set[Decimal]:
    return {Decimal(n.replace(",", "")) for n in _NUMBER.findall(value)}


def is_faithful(sentences, sent: dict, categories: list[str]) -> bool:
    """Reject text with a number or category that the figures do not contain."""
    if not (isinstance(sentences, list) and 1 <= len(sentences) <= 6
            and all(isinstance(s, str) and 0 < len(s.strip()) <= 300
                    for s in sentences)):
        return False
    written = " ".join(sentences)
    if not _numbers(written) <= _numbers(json.dumps(sent)):
        return False
    known = {c["name"] for c in sent["categories"]} | {
        b["name"] for b in sent["budgets"]}
    return not any(re.search(rf"\b{name}\b", written, re.IGNORECASE)
                   for name in categories if name not in known)


def request_sentences(sent: dict) -> list:
    """One LLM call. The sentences are NOT checked yet: see is_faithful."""
    answer = llm.request_json(
        INSTRUCTION, "Figures: " + json.dumps(sent),
        {"type": "object",
         "properties": {"sentences": {"type": "array", "items": {"type": "string"}}},
         "required": ["sentences"]},
        get_settings().llm_insight_timeout_seconds)
    sentences = answer.get("sentences") if isinstance(answer, dict) else None
    return sentences if isinstance(sentences, list) else []


def _hash(sent: dict) -> str:
    return hashlib.sha256(json.dumps(sent, sort_keys=True).encode()).hexdigest()


def _out(f: dict, month: date, sentences: list[str], written_by: str,
         note: str | None = None) -> SummaryTextOut:
    return SummaryTextOut(
        month=f"{month:%Y-%m}", period=f["period"],
        month_complete=f["month_complete"], sentences=sentences,
        written_by=written_by, note=note, ai_available=llm.enabled(),
        total_paise=f["total_paise"],
        previous_period=f["previous_period"],
        previous_total_paise=f["previous_total_paise"],
        categories=[SummaryCategory(
            name=c["name"], amount_paise=c["amount_paise"],
            previous_amount_paise=c["previous_amount_paise"])
            for c in f["categories"]])


def _saved(db: Session, user_id: int, month: date, digest: str) -> list | None:
    return db.scalar(select(MonthlySummary.sentences).where(
        MonthlySummary.user_id == user_id, MonthlySummary.month == month,
        MonthlySummary.facts_hash == digest,
        MonthlySummary.model == get_settings().llm_model))


def get(db: Session, user_id: int, month: date) -> SummaryTextOut:
    """Never calls the LLM. Shows saved AI wording while the figures are unchanged."""
    f = facts(db, user_id, month, today_ist())
    saved = _saved(db, user_id, month, _hash(_for_llm(f)))
    if saved:
        return _out(f, month, saved, "AI")
    return _out(f, month, app_sentences(f), "APP")


def write_with_ai(db: Session, user_id: int, month: date) -> SummaryTextOut:
    f = facts(db, user_id, month, today_ist())
    sent = _for_llm(f)
    digest = _hash(sent)
    saved = _saved(db, user_id, month, digest)
    if saved:
        return _out(f, month, saved, "AI")
    if not f["number_of_expenses"]:
        return _out(f, month, app_sentences(f), "APP",
                    "There is nothing to summarise yet.")
    categories = category_names(db)
    ai_limits.reserve(db, user_id, "SUMMARY")  # commits: no lock held below
    sentences = llm.attempt("monthly summary", lambda: request_sentences(sent))
    if sentences is None:
        raise ai_limits.unavailable()
    if not is_faithful(sentences, sent, categories):
        return _out(f, month, app_sentences(f), "APP", REJECTED)
    sentences = [s.strip() for s in sentences]
    db.execute(insert(MonthlySummary).values(
        user_id=user_id, month=month, facts_hash=digest,
        model=get_settings().llm_model, sentences=sentences,
    ).on_conflict_do_nothing(constraint="monthly_summaries_once"))
    db.commit()
    return _out(f, month, sentences, "AI")
