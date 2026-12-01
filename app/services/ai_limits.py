"""Daily limits for the features a user starts: questions and AI summaries."""
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.errors import AppError
from app.models import LlmUsage
from app.services import llm
from app.services.common import lock_user, today_start


def unavailable() -> AppError:
    return AppError(503, "AI_UNAVAILABLE",
                    "The AI service did not answer. Try again in a minute.")


def reserve(db: Session, user_id: int, purpose: str) -> None:
    """Count one request against today's limits, then COMMIT.

    The count is taken under the user's lock, so parallel requests cannot slip
    past the limit. The lock is released before the caller goes to the network.
    A request that later fails still counts.
    """
    if not llm.enabled():
        raise AppError(503, "AI_NOT_CONFIGURED",
                       "AI is switched off. Add GEMINI_API_KEY to .env and restart "
                       "the API.")
    if llm.paused():
        raise unavailable()
    settings = get_settings()
    lock_user(db, user_id)
    today = select(func.count()).select_from(LlmUsage).where(
        LlmUsage.created_at >= today_start())
    if db.scalar(today.where(LlmUsage.user_id == user_id)) >= \
            settings.llm_user_daily_limit:
        raise AppError(429, "AI_LIMIT",
                       "You have used today's AI requests. Try again tomorrow.")
    if db.scalar(today) >= settings.llm_daily_limit:
        raise AppError(429, "AI_LIMIT",
                       "The app has used today's AI requests. Try again tomorrow.")
    db.add(LlmUsage(user_id=user_id, purpose=purpose))
    db.commit()
