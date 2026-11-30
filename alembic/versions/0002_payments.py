"""Payments: PIN attempt tracking and protection of finished transactions.

Revision ID: 0002
Revises: 0001
"""
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


UPGRADE = [
    """
    ALTER TABLE users
        ADD COLUMN failed_pin_attempts INTEGER NOT NULL DEFAULT 0,
        ADD COLUMN pin_locked_until    TIMESTAMPTZ
    """,
    # A payment's money details never change, and SUCCESS / FAILED are final.
    # Other columns (such as category_id) can still be updated.
    """
    CREATE FUNCTION protect_transaction() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF (NEW.amount_paise, NEW.sender_account_id, NEW.receiver_account_id, NEW.type)
           IS DISTINCT FROM
           (OLD.amount_paise, OLD.sender_account_id, OLD.receiver_account_id, OLD.type)
        THEN
            RAISE EXCEPTION 'transaction money details cannot change'
                USING ERRCODE = 'check_violation';
        END IF;
        IF OLD.status <> 'PENDING'
           AND (NEW.status, NEW.failure_reason, NEW.completed_at)
               IS DISTINCT FROM (OLD.status, OLD.failure_reason, OLD.completed_at)
        THEN
            RAISE EXCEPTION 'a finished transaction cannot change status'
                USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END $$
    """,
    """
    CREATE TRIGGER transaction_protected
        BEFORE UPDATE ON transactions
        FOR EACH ROW EXECUTE FUNCTION protect_transaction()
    """,
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    op.execute("DROP TRIGGER transaction_protected ON transactions")
    op.execute("DROP FUNCTION protect_transaction()")
    op.execute("ALTER TABLE users DROP COLUMN failed_pin_attempts, "
               "DROP COLUMN pin_locked_until")
