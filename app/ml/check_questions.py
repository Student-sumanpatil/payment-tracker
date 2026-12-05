"""How well does your Gemini model read spending questions?

    python -m app.ml.check_questions              all questions in data/questions.csv
    python -m app.ml.check_questions --limit 5    only the first five

Each question is one real API call with your key. Nothing is written to the
database. The questions are a small made-up set: the score is a quick check, not
proof of how the app behaves on real users' questions.
"""
import argparse
import csv
import time
from pathlib import Path

from sqlalchemy.orm import Session

from app.db import engine
from app.ml.text import normalize, redact_question
from app.services import ask, llm

QUESTIONS = Path(__file__).parent / "data" / "questions.csv"
FIELDS = ("intent", "category", "period", "month", "year", "source", "search")


def load() -> list[dict]:
    with QUESTIONS.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


def differences(row: dict, form: ask.SearchForm) -> list[str]:
    """Fields where the form disagrees. An empty expected field is not checked."""
    wrong = []
    for field in FIELDS:
        expected, got = row[field], str(getattr(form, field))
        if field == "search":
            # an empty search matters whenever the question should be answered
            if row["intent"] != "unsupported" and normalize(got) != expected:
                wrong.append(f"search {got!r} (expected {expected!r})")
        elif expected and got != expected:
            wrong.append(f"{field} {got} (expected {expected})")
    return wrong


def main(argv: list[str] | None = None) -> None:
    options = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    options.add_argument("--limit", type=int, help="only the first N questions")
    options.add_argument("--pause", type=float, default=5.0,
                         help="seconds between calls, for free-tier rate limits")
    args = options.parse_args(argv)
    if not llm.enabled():
        raise SystemExit("No GEMINI_API_KEY found. Add it to the .env file.")
    with Session(engine) as db:
        categories = ask.category_names(db)

    rows = load()[:args.limit]
    correct = answered = 0
    for number, row in enumerate(rows, 1):
        if number > 1:
            time.sleep(args.pause)
        try:
            answer = ask.request_form(redact_question(row["question"]), categories)
        except llm.LLMError as exc:
            print(f"{number:2}. NO ANSWER  {row['question']}\n    {exc}")
            continue
        answered += 1
        form = ask.parse_form(answer, categories)
        wrong = ["the form is not valid"] if form is None else differences(row, form)
        correct += not wrong
        print(f"{number:2}. {'ok   ' if not wrong else 'WRONG'}      {row['question']}")
        for line in wrong:
            print(f"    {line}")
    print(f"\n{correct} of {answered} answered questions were read correctly "
          f"({len(rows) - answered} got no answer).")


if __name__ == "__main__":
    main()
