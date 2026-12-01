"""The trained classifier, for descriptions the keyword rules do not recognise.

TF-IDF over character n-grams (pieces of words, so small spelling mistakes still
match) followed by logistic regression. It is trained from data/training.csv the
first time it is needed, which takes well under a second for a few hundred rows,
so no model file has to be stored or trusted.
"""
import csv
import hashlib
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

import sklearn
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline, make_pipeline

from app.ml.text import clean_for_ai

DATA_DIR = Path(__file__).parent / "data"
TRAINING_FILE = DATA_DIR / "training.csv"
TEST_FILE = DATA_DIR / "test.csv"

# A class the model learns so that it can say "none of these" (rent, medicine...).
OTHER = "Other"

# Chosen by cross-validation on the training data only (python -m app.ml.evaluate).
NGRAMS = (2, 5)
C = 30.0


class Example(NamedTuple):
    text: str
    category: str
    group: str  # phrasings of one idea share a group and are held out together


class Prediction(NamedTuple):
    category: str
    confidence: float  # the probability the model gives its top category


def load_examples(path: Path) -> list[Example]:
    with open(path, newline="", encoding="utf-8-sig") as handle:
        return [Example(clean_for_ai(row["text"]), row["category"].strip(),
                        (row.get("group") or row["text"]).strip())
                for row in csv.DictReader(handle)]


def build_pipeline() -> Pipeline:
    return make_pipeline(
        TfidfVectorizer(analyzer="char_wb", ngram_range=NGRAMS, sublinear_tf=True),
        LogisticRegression(C=C, class_weight="balanced", max_iter=2000))


def train(examples: list[Example]) -> Pipeline:
    pipeline = build_pipeline()
    pipeline.fit([e.text for e in examples], [e.category for e in examples])
    return pipeline


def predict_with(pipeline: Pipeline, text: str) -> Prediction | None:
    cleaned = clean_for_ai(text)
    if not cleaned:
        return None
    probabilities = pipeline.predict_proba([cleaned])[0]
    best = probabilities.argmax()
    return Prediction(str(pipeline.classes_[best]), float(probabilities[best]))


@lru_cache(maxsize=1)
def get_model() -> tuple[Pipeline, str]:
    """(trained pipeline, version). The version changes when data or code changes."""
    fingerprint = hashlib.sha256(
        TRAINING_FILE.read_bytes().replace(b"\r\n", b"\n")  # same on Windows
        + f"{NGRAMS}{C}{sklearn.__version__}".encode()).hexdigest()[:10]
    return train(load_examples(TRAINING_FILE)), f"tfidf-lr-{fingerprint}"


def predict(text: str) -> tuple[Prediction, str] | None:
    pipeline, version = get_model()
    prediction = predict_with(pipeline, text)
    return (prediction, version) if prediction else None
