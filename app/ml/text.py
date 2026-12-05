"""Text cleaning shared by the keyword rules, the model and the LLM."""
import re


def normalize(text: str | None) -> str:
    """Lowercase words only; numbers such as order IDs and phone numbers are dropped."""
    words = re.sub(r"[^\w]+|_", " ", (text or "").lower()).split()
    return " ".join(w for w in words if not w.isdigit())


def clean_for_ai(text: str | None) -> str:
    """What the model and the LLM are allowed to see.

    Removes e-mail addresses and UPI IDs (anything with @) and every word that
    contains a digit: phone numbers, order IDs, payment references.
    Names written as ordinary words are NOT detected.
    """
    without_ids = re.sub(r"\S*@\S*", " ", text or "")
    return " ".join(w for w in normalize(without_ids).split()
                    if not any(c.isdigit() for c in w))


def redact_question(text: str) -> str:
    """A spending question as it may be sent to the LLM.

    Removes e-mail addresses and UPI IDs, long numbers (phone numbers, account and
    payment references). Short numbers such as years and "30 days" stay.
    Names written as ordinary words are NOT detected.
    """
    text = re.sub(r"\S*@\S*", " ", text)
    text = re.sub(r"(?:\d[ -]?){9,}\d", " ", text)  # phone numbers written in groups
    text = re.sub(r"\S*\d{5,}\S*", " ", text)
    return " ".join(text.split())
