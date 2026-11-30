"""Initial schema: all tables, constraints, ledger triggers, expense view, seed data.

Revision ID: 0001
Revises:
"""
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


# One statement per list item, so a failure points at the exact statement.
UPGRADE = [
    """
    CREATE TABLE users (
        id                    BIGSERIAL PRIMARY KEY,
        email                 TEXT NOT NULL UNIQUE CHECK (email = lower(email)),
        phone                 TEXT NOT NULL UNIQUE,
        full_name             TEXT NOT NULL,
        password_hash         TEXT NOT NULL,
        pin_hash              TEXT,
        role                  TEXT NOT NULL DEFAULT 'USER'
                              CHECK (role IN ('USER', 'MERCHANT')),
        failed_login_attempts INTEGER NOT NULL DEFAULT 0,
        locked_until          TIMESTAMPTZ,
        created_at            TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
    # The SYSTEM account funds top-ups. It has no owner and may go negative.
    """
    CREATE TABLE accounts (
        id            BIGSERIAL PRIMARY KEY,
        user_id       BIGINT REFERENCES users(id),
        type          TEXT NOT NULL CHECK (type IN ('SAVINGS', 'WALLET', 'SYSTEM')),
        nickname      TEXT NOT NULL,
        bank_name     TEXT,
        masked_number TEXT,
        balance_paise BIGINT NOT NULL DEFAULT 0,
        held_paise    BIGINT NOT NULL DEFAULT 0,
        is_primary    BOOLEAN NOT NULL DEFAULT FALSE,
        created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
        CONSTRAINT system_account_has_no_owner
            CHECK ((type = 'SYSTEM') = (user_id IS NULL)),
        CONSTRAINT held_not_negative CHECK (held_paise >= 0),
        CONSTRAINT no_overdraft CHECK (type = 'SYSTEM' OR balance_paise >= held_paise)
    )
    """,
    "CREATE INDEX ix_accounts_user ON accounts (user_id)",
    "CREATE UNIQUE INDEX uq_one_primary_per_user ON accounts (user_id) WHERE is_primary",
    "CREATE UNIQUE INDEX uq_one_system_account ON accounts (type) WHERE type = 'SYSTEM'",
    """
    CREATE TABLE categories (
        id      BIGSERIAL PRIMARY KEY,
        user_id BIGINT REFERENCES users(id),
        name    TEXT NOT NULL,
        UNIQUE NULLS NOT DISTINCT (user_id, name)
    )
    """,
    """
    CREATE TABLE category_rules (
        id          BIGSERIAL PRIMARY KEY,
        user_id     BIGINT REFERENCES users(id),
        pattern     TEXT NOT NULL,
        category_id BIGINT NOT NULL REFERENCES categories(id),
        UNIQUE NULLS NOT DISTINCT (user_id, pattern)
    )
    """,
    """
    CREATE TABLE transactions (
        id                  BIGSERIAL PRIMARY KEY,
        txn_ref             TEXT NOT NULL UNIQUE,
        initiated_by        BIGINT NOT NULL REFERENCES users(id),
        sender_user_id      BIGINT REFERENCES users(id),
        sender_account_id   BIGINT NOT NULL REFERENCES accounts(id),
        receiver_user_id    BIGINT NOT NULL REFERENCES users(id),
        receiver_account_id BIGINT NOT NULL REFERENCES accounts(id),
        amount_paise        BIGINT NOT NULL CHECK (amount_paise > 0),
        type                TEXT NOT NULL
                            CHECK (type IN ('TOPUP', 'PAYMENT', 'TRANSFER', 'SELF_TRANSFER')),
        category_id         BIGINT REFERENCES categories(id),
        description         TEXT NOT NULL DEFAULT '',
        status              TEXT NOT NULL CHECK (status IN ('PENDING', 'SUCCESS', 'FAILED')),
        failure_reason      TEXT,
        idempotency_key     TEXT NOT NULL,
        request_hash        TEXT NOT NULL,
        settle_after        TIMESTAMPTZ,
        created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
        completed_at        TIMESTAMPTZ,
        CONSTRAINT uq_idempotency UNIQUE (initiated_by, idempotency_key),
        CONSTRAINT different_accounts CHECK (sender_account_id <> receiver_account_id),
        CONSTRAINT topup_has_no_sender CHECK ((type = 'TOPUP') = (sender_user_id IS NULL)),
        CONSTRAINT completed_when_final
            CHECK ((status = 'PENDING') = (completed_at IS NULL)),
        CONSTRAINT reason_only_when_failed
            CHECK (status = 'FAILED' OR failure_reason IS NULL)
    )
    """,
    "CREATE INDEX ix_txn_sender ON transactions (sender_user_id, created_at DESC)",
    "CREATE INDEX ix_txn_receiver ON transactions (receiver_user_id, created_at DESC)",
    "CREATE INDEX ix_txn_pending ON transactions (settle_after) WHERE status = 'PENDING'",
    """
    CREATE TABLE ledger_entries (
        id             BIGSERIAL PRIMARY KEY,
        transaction_id BIGINT NOT NULL REFERENCES transactions(id),
        account_id     BIGINT NOT NULL REFERENCES accounts(id),
        amount_paise   BIGINT NOT NULL CHECK (amount_paise <> 0),
        created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
        UNIQUE (transaction_id, account_id)
    )
    """,
    "CREATE INDEX ix_ledger_account ON ledger_entries (account_id)",
    """
    CREATE FUNCTION check_ledger_balanced() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF (SELECT SUM(amount_paise) FROM ledger_entries
             WHERE transaction_id = NEW.transaction_id) <> 0 THEN
            RAISE EXCEPTION 'ledger entries for transaction % do not sum to zero',
                NEW.transaction_id USING ERRCODE = 'check_violation';
        END IF;
        RETURN NULL;
    END $$
    """,
    # DEFERRED: checked at COMMIT, after both sides of the entry have been inserted.
    """
    CREATE CONSTRAINT TRIGGER ledger_must_balance
        AFTER INSERT ON ledger_entries
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW EXECUTE FUNCTION check_ledger_balanced()
    """,
    """
    CREATE FUNCTION forbid_ledger_change() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        RAISE EXCEPTION 'ledger entries are append-only' USING ERRCODE = 'check_violation';
    END $$
    """,
    """
    CREATE TRIGGER ledger_append_only
        BEFORE UPDATE OR DELETE ON ledger_entries
        FOR EACH ROW EXECUTE FUNCTION forbid_ledger_change()
    """,
    """
    CREATE TABLE cash_expenses (
        id           BIGSERIAL PRIMARY KEY,
        user_id      BIGINT NOT NULL REFERENCES users(id),
        amount_paise BIGINT NOT NULL CHECK (amount_paise > 0),
        description  TEXT NOT NULL,
        category_id  BIGINT NOT NULL REFERENCES categories(id),
        spent_on     DATE NOT NULL,
        created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
        deleted_at   TIMESTAMPTZ
    )
    """,
    "CREATE INDEX ix_cash_user_date ON cash_expenses (user_id, spent_on)",
    """
    CREATE TABLE categorization_results (
        id              BIGSERIAL PRIMARY KEY,
        transaction_id  BIGINT REFERENCES transactions(id),
        cash_expense_id BIGINT REFERENCES cash_expenses(id),
        category_id     BIGINT NOT NULL REFERENCES categories(id),
        method          TEXT NOT NULL
                        CHECK (method IN ('USER', 'RULE', 'MODEL', 'LLM', 'FALLBACK')),
        confidence      NUMERIC(5, 4) CHECK (confidence BETWEEN 0 AND 1),
        model_version   TEXT,
        created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
        CONSTRAINT exactly_one_subject
            CHECK (num_nonnulls(transaction_id, cash_expense_id) = 1)
    )
    """,
    """
    CREATE TABLE budgets (
        id          BIGSERIAL PRIMARY KEY,
        user_id     BIGINT NOT NULL REFERENCES users(id),
        month       DATE NOT NULL CHECK (EXTRACT(DAY FROM month) = 1),
        category_id BIGINT REFERENCES categories(id),
        limit_paise BIGINT NOT NULL CHECK (limit_paise > 0),
        created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
        UNIQUE NULLS NOT DISTINCT (user_id, month, category_id)
    )
    """,
    """
    CREATE TABLE budget_changes (
        id         BIGSERIAL PRIMARY KEY,
        budget_id  BIGINT NOT NULL REFERENCES budgets(id),
        old_limit  BIGINT NOT NULL,
        new_limit  BIGINT NOT NULL CHECK (new_limit > 0),
        reason     TEXT NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
    """
    CREATE TABLE notifications (
        id         BIGSERIAL PRIMARY KEY,
        user_id    BIGINT NOT NULL REFERENCES users(id),
        type       TEXT NOT NULL,
        message    TEXT NOT NULL,
        dedupe_key TEXT NOT NULL,
        read_at    TIMESTAMPTZ,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        UNIQUE (user_id, dedupe_key)
    )
    """,
    """
    CREATE VIEW expense_items AS
    SELECT 'DIGITAL' AS source, id AS source_id, sender_user_id AS user_id,
           amount_paise, category_id, description,
           (completed_at AT TIME ZONE 'Asia/Kolkata')::date AS spent_on
      FROM transactions
     WHERE status = 'SUCCESS' AND type IN ('PAYMENT', 'TRANSFER')
    UNION ALL
    SELECT 'CASH', id, user_id, amount_paise, category_id, description, spent_on
      FROM cash_expenses
     WHERE deleted_at IS NULL
    """,
    """
    INSERT INTO categories (name) VALUES
        ('Food'), ('Transportation'), ('Shopping'), ('Utilities'),
        ('Entertainment'), ('Transfers'), ('Uncategorized')
    """,
    "INSERT INTO accounts (type, nickname) VALUES ('SYSTEM', 'Simulated funding source')",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    op.execute("DROP VIEW expense_items")
    for table in (
        "notifications", "budget_changes", "budgets", "categorization_results",
        "cash_expenses", "ledger_entries", "transactions", "category_rules",
        "categories", "accounts", "users",
    ):
        op.execute(f"DROP TABLE {table}")
    op.execute("DROP FUNCTION check_ledger_balanced()")
    op.execute("DROP FUNCTION forbid_ledger_change()")
