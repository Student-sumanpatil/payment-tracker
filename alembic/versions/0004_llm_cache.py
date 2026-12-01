"""Remember the LLM's answers, so the same text is never paid for twice.

Revision ID: 0004
Revises: 0003
"""
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE llm_suggestions (
            id          BIGSERIAL PRIMARY KEY,
            text_key    TEXT NOT NULL,
            model       TEXT NOT NULL,
            category_id BIGINT NOT NULL REFERENCES categories(id),
            created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT llm_suggestions_once UNIQUE (text_key, model)
        )
    """)
    op.execute("CREATE INDEX ix_llm_suggestions_created ON llm_suggestions (created_at)")


def downgrade() -> None:
    op.execute("DROP TABLE llm_suggestions")
