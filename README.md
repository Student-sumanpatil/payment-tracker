# Payment and Expense Tracker

A **simulated** payment application built with FastAPI and PostgreSQL. All balances are
virtual. No real UPI or bank payment is made, and no real account numbers are collected.

## What works now (Phases 1 and 2)

- Registration and login (Argon2 password hashes, 30-minute JWT, lockout after 5 failures)
- Simulated bank accounts and wallets, with one primary account per user
- Top-ups that are safe to retry, recorded in a double-entry ledger, with a stored notification
- Payment PIN with lockout
- Payments between users: quote, hold, then settlement by a background worker
- `PENDING`, `SUCCESS` and `FAILED` states, expiry, and duplicate protection
- The full database schema, including tables used by later phases
- Tests against real PostgreSQL

Not built yet: categorization, cash expenses, budgets, transfers between your own accounts,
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

In a **second terminal**, with the virtual environment activated, start the settlement worker:

```bash
python -m app.worker
```

Open http://127.0.0.1:8000/docs. If port 8000 is busy, add `--port 8001` to the `uvicorn`
command and use that port in the address.

After pulling new code, run `alembic upgrade head` again and restart both processes.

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

## Send money to another user

Keep the worker running. If it stays off for more than 2 minutes, waiting payments expire.

1. Register a second user, for example Ravi with phone `9000000002`.
2. **Authorize** as Ravi and create an account. A user needs one to receive money.
3. **Logout** in the Authorize box, then authorize as the first user.
4. `PUT /me/pin`: `{"pin": "4826", "password": "<your login password>"}`
5. `POST /payments/quote`: `{"recipient_phone": "9000000002", "amount_paise": 10000}`
6. `POST /payments`: the same body plus `"pin": "4826"`, with a new `Idempotency-Key`.
   The status is `PENDING` and the money is held.
7. After a few seconds, `GET /payments/{txn_ref}` shows `SUCCESS`.

Choose the amount to choose the outcome:

| `amount_paise` ends in | Example | Result |
| --- | --- | --- |
| 13 | `10013` | `FAILED`, `BANK_DECLINED` |
| 17 | `10017` | `PENDING` for about 30 seconds, then `SUCCESS` |
| 19 | `10019` | `FAILED`, `TIMEOUT` after about 2 minutes |
| anything else | `10000` | `SUCCESS` after a few seconds |

More than your available balance gives `FAILED`, `INSUFFICIENT_FUNDS` immediately.

## Show it in PostgreSQL

Connect with `docker compose exec db psql -U tracker` (or `psql -h localhost -U tracker tracker`).

```sql
SELECT id, type, nickname, balance_paise / 100.0 AS rupees FROM accounts ORDER BY id;

SELECT t.txn_ref, t.type, t.status, l.account_id, l.amount_paise / 100.0 AS rupees
  FROM transactions t
  JOIN ledger_entries l ON l.transaction_id = t.id
 ORDER BY t.id DESC, l.amount_paise;

-- Held money and payment states
SELECT id, balance_paise / 100.0 AS balance, held_paise / 100.0 AS held
  FROM accounts ORDER BY id;
SELECT txn_ref, type, status, failure_reason, amount_paise / 100.0 AS rupees
  FROM transactions ORDER BY id DESC LIMIT 10;
SELECT user_id, message FROM notifications ORDER BY id DESC LIMIT 5;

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

## How a payment works

| Step | Code | At the bank counter |
| --- | --- | --- |
| Quote | `quote()` in `services/payments.py` | "You are paying Ravi. Is that right?" |
| Confirm and hold | `create_payment()` in the same file | Check the PIN, set the money aside |
| Settle | `settle_next()` in `services/settlement.py` | The back-office clerk moves or releases it |

- **Hold:** the balance is unchanged, but held money cannot be spent again.
- **Row locks:** two payments cannot use the same money.
- **`SKIP LOCKED`:** two workers never process the same payment.
- **One database transaction:** a crash during settlement moves nothing.

## Layout

```text
app/
  main.py        application and error responses
  routers/       HTTP layer: input and output only
  services/      business rules and database transactions
  worker.py      settles pending payments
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
- The quote shows the recipient's name for a phone number, as payment apps commonly do.
  Without rate limiting, someone logged in could look up many numbers.
- The worker checks for due payments about once a second.
- Someone who knows an email can trigger its 15-minute lockout. Rate limiting by IP address
  would reduce this.
- Access tokens cannot be revoked before they expire, and there are no refresh tokens.
