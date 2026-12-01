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
