# Payment and Expense Tracker

A **simulated** payment application built with FastAPI and PostgreSQL. All balances are
virtual. No real UPI or bank payment is made, and no real account numbers are collected.

## What works now (Phase 1)

- Registration and login (Argon2 password hashes, 30-minute JWT, lockout after 5 failures)
- Simulated bank accounts and wallets, with one primary account per user
- Top-ups that are safe to retry, recorded in a double-entry ledger, with a stored notification
- The full database schema, including tables used by later phases
- Tests against real PostgreSQL

Not built yet: user-to-user payments, payment PIN, categorization, cash expenses, budgets,
notification and history APIs, dashboard, frontend.

## Setup

You need Python 3.11 or later, and either Docker or a local PostgreSQL 15 or later.

### 1. Start PostgreSQL

With Docker:

```bash
docker compose up -d --wait
```

With a local PostgreSQL instead, run these in `psql` as an administrator:

```sql
CREATE ROLE tracker LOGIN PASSWORD 'tracker';
CREATE DATABASE tracker OWNER tracker;
CREATE DATABASE tracker_test OWNER tracker;
```

### 2. Install

macOS or Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Windows PowerShell:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

### 3. Configure, migrate and run

Generate a key and paste it after `SECRET_KEY=` in `.env`:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

```bash
alembic upgrade head
uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000/docs.

### 4. Test

```bash
pytest
```

The tests use `tracker_test` and **drop all its tables** before each test. They refuse any
database whose name does not end in `_test`.

## Try it in the browser

1. `POST /auth/register`: email, 10-digit phone, name, password of 8 or more characters.
2. Click **Authorize**. Enter the email as `username`, plus the password.
3. `POST /accounts`: `{"type": "SAVINGS", "nickname": "Main", "bank_name": "Demo Bank"}`
4. `POST /accounts/{account_id}/topup`: use the returned `id`, body
   `{"amount_paise": 50000}` (Rs 500), and an `Idempotency-Key` such as `demo-topup-001`.
5. Send step 4 again. The response is `200` with `"replayed": true` and the balance is unchanged.
6. `GET /accounts` shows the balance.

## Show it in PostgreSQL

Connect with `docker compose exec db psql -U tracker` (or `psql -h localhost -U tracker tracker`).

```sql
SELECT id, type, nickname, balance_paise / 100.0 AS rupees FROM accounts ORDER BY id;

SELECT t.txn_ref, t.type, t.status, l.account_id, l.amount_paise / 100.0 AS rupees
  FROM transactions t
  JOIN ledger_entries l ON l.transaction_id = t.id
 ORDER BY t.id DESC, l.amount_paise;

-- Always 0: every rupee that arrives somewhere left somewhere else.
SELECT SUM(amount_paise) FROM ledger_entries;
```

The `SYSTEM` account has a negative balance on purpose. It is where simulated money comes from.

## How a top-up works

Picture a bank branch. The API is the teller and the database is the ledger book.

| Step | In the code | At the counter |
| --- | --- | --- |
| 1 | Lock the user row | The teller serves one slip per customer at a time |
| 2 | Look up the idempotency key | "Have I already processed this token number?" |
| 3 | Lock both accounts, lowest id first | Open the ledger pages in a fixed order |
| 4 | Write the transaction, two ledger entries, balances, notification | Fill in the book |
| 5 | Commit | Sign it. Until then, nothing counts |

All of this is in `top_up()` in `app/services/accounts.py`.

## Layout

```text
app/
  main.py        application and error responses
  routers/       HTTP layer: input and output only
  services/      business rules and database transactions
  models.py      ORM mappings
  schemas.py     request and response validation
  security.py    password hashing and tokens
alembic/         database migrations (the source of truth for the schema)
tests/           API, concurrency and database-rule tests
```

## Design decisions to explain in an interview

| Decision | Reason |
| --- | --- |
| Money stored as integer paise | Floats cannot represent most decimal amounts exactly |
| Constraints in the database | Overdrafts and unbalanced entries are rejected even if the code has a bug |
| Ledger is append-only | History is corrected by new entries, not by editing old ones |
| `initiated_by` + idempotency key is unique | A top-up has no sending user, so duplicates are scoped to whoever made the request |
| `404` for another user's account | The response does not reveal whether that account exists |

## Known limits

- Every top-up locks the one system account, so top-ups run one at a time. Acceptable here;
  a larger system would split the funding account.
- Someone who knows an email can trigger its 15-minute lockout. Rate limiting by IP address
  would reduce this.
- Access tokens cannot be revoked before they expire, and there are no refresh tokens.
