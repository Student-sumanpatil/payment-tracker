"""Try your Gemini key with one question:  python -m app.ml.check_llm "veg thali"

This goes straight to the API: no cache, and errors are shown.
"""
import sys
import time

from app.config import get_settings
from app.ml.text import clean_for_ai
from app.services import llm


def main() -> None:
    words = " ".join(sys.argv[1:])
    if not words:
        raise SystemExit('Usage: python -m app.ml.check_llm "veg thali"')
    if not llm.enabled():
        raise SystemExit("No GEMINI_API_KEY found. Add it to the .env file.")
    sent = clean_for_ai(words)
    if not sent:
        raise SystemExit("Nothing is left to send after removing numbers and IDs.")
    print(f"Model:  {get_settings().llm_model}\nSent:   {sent}")
    started = time.monotonic()
    try:
        answer = llm.request_category(sent)
    except llm.LLMError as exc:
        raise SystemExit(f"Failed: {exc}")
    print(f"Answer: {answer}   ({time.monotonic() - started:.1f}s)")


if __name__ == "__main__":
    main()
