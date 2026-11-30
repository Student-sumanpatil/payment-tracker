"""The settlement worker. Run it next to the API:  python -m app.worker"""
import logging
import time

from sqlalchemy.orm import Session

from app.db import engine
from app.services.settlement import settle_next

log = logging.getLogger("settlement")


def run(idle_seconds: float = 1.0) -> None:
    log.info("worker started; press Ctrl+C to stop")
    while True:
        try:
            with Session(engine, expire_on_commit=False) as db:
                result = settle_next(db)
        except Exception:
            log.exception("settlement failed; will retry")
            result = None
        if result is None:
            time.sleep(idle_seconds)
        else:
            log.info("%s -> %s", *result)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    try:
        run()
    except KeyboardInterrupt:
        log.info("worker stopped")
