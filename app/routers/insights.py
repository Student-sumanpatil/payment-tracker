"""Questions about spending, and monthly summaries."""
from fastapi import APIRouter

from app.deps import CurrentUser, DbSession, Month
from app.schemas import AskIn, AskOut, SummaryTextOut
from app.services import ask as questions
from app.services import summaries

router = APIRouter(prefix="/insights", tags=["insights"])


@router.post("/ask", response_model=AskOut)
def ask(data: AskIn, user: CurrentUser, db: DbSession):
    """Needs a Gemini key. The LLM reads the question; the app calculates."""
    return questions.ask(db, user.id, data.question)


@router.get("/summary", response_model=SummaryTextOut)
def summary(month: Month, user: CurrentUser, db: DbSession):
    """The month in plain sentences. Never calls the LLM."""
    return summaries.get(db, user.id, month)


@router.post("/summary", response_model=SummaryTextOut)
def write_summary(month: Month, user: CurrentUser, db: DbSession):
    """Ask the LLM to word the summary. Sends category totals and budgets only."""
    return summaries.write_with_ai(db, user.id, month)
