"""How good is automatic categorization?   python -m app.ml.evaluate

  1. Cross-validation on the training data (used to choose the settings).
  2. The fixed test set (data/test.csv), which was never used to choose anything.
  3. The pipeline: keyword rules alone, then rules plus the model.

Options:
  --llm            also ask Gemini about the examples still unsure (needs a key)
  --extra FILE     add reviewed examples to the training data for this run, to see
                   whether they improve the test result before keeping them
"""
import argparse
import time
from pathlib import Path

from sklearn.metrics import accuracy_score, classification_report, confusion_matrix, f1_score
from sklearn.model_selection import StratifiedGroupKFold
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import engine
from app.ml import model
from app.models import Category
from app.services import categorizer, llm

THRESHOLDS = (0.5, 0.6, 0.7, 0.8, 0.9)


def percent(part: int, whole: int) -> str:
    return f"{100 * part / whole:5.1f}%" if whole else "    -"


def cross_validate(examples: list[model.Example], repeats: int = 5):
    """[(true category, prediction)], each made by a model that never saw the group."""
    texts = [e.text for e in examples]
    labels = [e.category for e in examples]
    groups = [e.group for e in examples]
    results = []
    for seed in range(repeats):
        folds = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=seed)
        for train_rows, held_out in folds.split(texts, labels, groups):
            pipeline = model.train([examples[i] for i in train_rows])
            results += [(labels[i], model.predict_with(pipeline, texts[i]))
                        for i in held_out]
    return results


def accepted(prediction: model.Prediction | None, threshold: float) -> bool:
    return (prediction is not None and prediction.category != model.OTHER
            and prediction.confidence >= threshold)


def at_threshold(results, threshold: float) -> tuple[int, int]:
    """(how many were categorized automatically, how many of those are right)"""
    taken = [(truth, p) for truth, p in results if accepted(p, threshold)]
    return len(taken), sum(truth == p.category for truth, p in taken)


def threshold_table(results) -> None:
    print("  threshold   categorized automatically   right when it does")
    for threshold in THRESHOLDS:
        taken, right = at_threshold(results, threshold)
        mark = "  <- in use" if threshold == get_settings().ml_threshold else ""
        print(f"     {threshold:.2f}            {percent(taken, len(results))}"
              f"                {percent(right, taken)}{mark}")


def report_new_words(examples, results, test) -> None:
    """Recognising a known word in a new phrase is much easier than a new word."""
    known = {w for e in examples for w in e.text.split() if len(w) > 2}
    buckets = {"shares a word with training": [], "every word is new": []}
    for example, result in zip(test, results):
        seen = known.intersection(example.text.split())
        buckets["shares a word with training" if seen else "every word is new"] \
            .append(result)
    print()
    for title, rows in buckets.items():
        right = sum(p is not None and truth == p.category for truth, p in rows)
        taken, taken_right = at_threshold(rows, get_settings().ml_threshold)
        print(f"  {title:28} {len(rows):3} examples   accuracy "
              f"{percent(right, len(rows))}   categorized {percent(taken, len(rows))}"
              f"   right when it does {percent(taken_right, taken)}")


def report_model(examples, test) -> None:
    pipeline = model.train(examples)
    results = [(e.category, model.predict_with(pipeline, e.text)) for e in test]
    truth = [t for t, _ in results]
    guess = [p.category if p else model.OTHER for _, p in results]
    names = sorted(set(truth))

    print(f"\n2. FIXED TEST SET ({len(test)} examples)")
    print(f"  accuracy {accuracy_score(truth, guess):.3f}   "
          f"macro-F1 {f1_score(truth, guess, average='macro'):.3f}   "
          "(every guess counted, however unsure)")
    print(classification_report(truth, guess, digits=2, zero_division=0))
    print("  Confusion matrix (rows: true category, columns: the model's guess)")
    print(" " * 17 + "".join(f"{n[:6]:>8}" for n in names))
    for name, row in zip(names, confusion_matrix(truth, guess, labels=names)):
        print(f"  {name:15}" + "".join(f"{v:8}" for v in row))
    print()
    threshold_table(results)
    report_new_words(examples, results, test)

    wrong = [(e, p) for e, (_, p) in zip(test, results)
             if accepted(p, get_settings().ml_threshold) and p.category != e.category]
    print("\n  Confident mistakes at the threshold in use:")
    for example, prediction in wrong:
        print(f"    '{example.text}' is {example.category}, model said "
              f"{prediction.category} ({prediction.confidence:.0%})")
    if not wrong:
        print("    none")


def run_pipeline(test) -> list[dict]:
    """What the app would do with each test text entered as a cash expense."""
    with Session(engine) as db:
        names = dict(db.execute(select(Category.id, Category.name)).all())
        rules = categorizer.shared_rules(db)
        rows = []
        for example in test:
            ruled = categorizer.rule_guess(rules, None, example.text)
            modelled = categorizer.model_guess(db, example.text)
            rows.append({
                "text": example.text, "truth": example.category,
                "rules": names[ruled.category_id] if ruled else None,
                "model": names[modelled.category_id] if modelled else None,
            })
    return rows


def summary_line(title: str, rows: list[dict], answer) -> None:
    decided = [(r, answer(r)) for r in rows]
    decided = [(r, a) for r, a in decided if a is not None]
    right = sum(r["truth"] == a for r, a in decided)
    print(f"  {title:24} categorized {percent(len(decided), len(rows))}   "
          f"right when it does {percent(right, len(decided))}   "
          f"correct out of all {percent(right, len(rows))}")


def report_pipeline(test, use_llm: bool, pause: float) -> None:
    rows = run_pipeline(test)
    print("\n3. THE PIPELINE ON THE TEST SET")
    print("  ('Other' examples such as rent should be left for the user.)")
    summary_line("keyword rules only", rows, lambda r: r["rules"])
    summary_line("rules + model", rows, lambda r: r["rules"] or r["model"])
    unsure = [r for r in rows if not (r["rules"] or r["model"])]
    print(f"\n  Still unsure: {len(unsure)} of {len(rows)} -> about "
          f"{100 * len(unsure) / len(rows):.0f} LLM questions per 100 new cash "
          "descriptions like these.")
    print("  Known merchants and repeated texts need none, so real use needs fewer.")
    if not use_llm:
        return
    if not llm.enabled():
        print("\n  --llm: no GEMINI_API_KEY in .env, so the LLM was not tested.")
        return

    print(f"\n  Asking {get_settings().llm_model} about {len(unsure)} examples "
          f"({pause:g}s apart)...")
    failures, started = 0, time.monotonic()
    for number, row in enumerate(unsure):
        if number:
            time.sleep(pause)
        try:
            answer = llm.request_category(row["text"])
        except llm.LLMError as exc:
            failures += 1
            print(f"    failed: {exc}")
            if failures == 3:
                print("    Stopping after 3 failures.")
                return
            continue
        row["llm"] = None if answer == llm.UNSURE else answer
        row["llm_raw"] = answer
    asked = [r for r in unsure if "llm_raw" in r]
    if not asked:
        return
    right = sum(r["llm_raw"] == (llm.UNSURE if r["truth"] == model.OTHER
                                 else r["truth"]) for r in asked)
    print(f"  LLM: {right} of {len(asked)} right ({percent(right, len(asked)).strip()}),"
          f" counting 'Uncategorized' as right for Other; {failures} failed; "
          f"{time.monotonic() - started:.0f}s in total")
    summary_line("rules + model + LLM", rows,
                 lambda r: r["rules"] or r["model"] or r.get("llm"))
    for r in asked:
        expected = llm.UNSURE if r["truth"] == model.OTHER else r["truth"]
        if r["llm_raw"] != expected:
            print(f"    wrong: '{r['text']}' is {expected}, LLM said {r['llm_raw']}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--llm", action="store_true")
    parser.add_argument("--pause", type=float, default=5.0,
                        help="seconds between LLM questions (free keys are rate limited)")
    parser.add_argument("--extra", type=Path, help="CSV with text,category[,group]")
    args = parser.parse_args()

    examples = model.load_examples(model.TRAINING_FILE)
    if args.extra:
        examples += model.load_examples(args.extra)
    test = model.load_examples(model.TEST_FILE)

    groups = len({e.group for e in examples})
    print(f"1. CROSS-VALIDATION on {len(examples)} training examples "
          f"in {groups} groups (whole groups held out)")
    results = cross_validate(examples)
    right = sum(p is not None and truth == p.category for truth, p in results)
    print(f"  accuracy on unseen groups {right / len(results):.3f}")
    threshold_table(results)
    report_model(examples, test)
    if args.extra:
        print("\n(--extra changes sections 1 and 2 only; section 3 uses the app's model.)")
    report_pipeline(test, args.llm, args.pause)


if __name__ == "__main__":
    main()
