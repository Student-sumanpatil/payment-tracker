"""Spending questions and monthly summaries.

Revision ID: 0005
Revises: 0004
"""
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # One row per question or summary sent to the LLM, to enforce daily limits.
    # The question itself is not stored.
    op.execute("""
        CREATE TABLE llm_usage (
            id         BIGSERIAL PRIMARY KEY,
            user_id    BIGINT NOT NULL REFERENCES users(id),
            purpose    TEXT NOT NULL CHECK (purpose IN ('QUESTION', 'SUMMARY')),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute("CREATE INDEX ix_llm_usage_user_day ON llm_usage (user_id, created_at)")
    op.execute("CREATE INDEX ix_llm_usage_day ON llm_usage (created_at)")
    # An AI-written summary is reused while the figures behind it stay the same.
    op.execute("""
        CREATE TABLE monthly_summaries (
            id         BIGSERIAL PRIMARY KEY,
            user_id    BIGINT NOT NULL REFERENCES users(id),
            month      DATE NOT NULL,
            facts_hash TEXT NOT NULL,
            model      TEXT NOT NULL,
            sentences  JSONB NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT monthly_summaries_once
                UNIQUE (user_id, month, facts_hash, model)
        )
    """)


def downgrade() -> None:
    op.execute("DROP TABLE monthly_summaries")
    op.execute("DROP TABLE llm_usage")
