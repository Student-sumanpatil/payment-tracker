# Payment and Expense Tracker

A **simulated** payment application built with FastAPI and PostgreSQL. All balances are
virtual. No real UPI or bank payment is made, and no real account numbers are collected.

## What works now (Phases 1 to 3)

- Registration and login (Argon2 password hashes, 30-minute JWT, lockout after 5 failures)
- Simulated bank accounts and wallets, with one primary account per user
- Top-ups that are safe to retry, recorded in a double-entry ledger, with a stored notification
- Payment PIN with lockout
- Payments between users: quote, hold, then settlement by a background worker
- `PENDING`, `SUCCESS` and `FAILED` states, expiry, and duplicate protection
- Automatic categorization by rules, which learns from your corrections
- Cash expenses: add, edit and delete, shown together with digital payments
- Monthly and category budgets, 80% and 90% alerts, and cancel or raise the limit
- Simulated merchants to pay
- The full database schema
- Tests against real PostgreSQL

Not built yet: transfers between your own accounts, notification and history APIs,
dashboard, frontend, and AI categorization (trained model and LLM fallback).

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
python -m app.seed
uvicorn app.main:app --reload
```

In a **second terminal**, with the virtual environment activated, start the settlement worker:

```bash
python -m app.worker
```

Open http://127.0.0.1:8000/docs. If port 8000 is busy, add `--port 8001` to the `uvicorn`
command and use that port in the address.

After pulling new code, run `alembic upgrade head` and `python -m app.seed` again, then
restart both processes.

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

## Categories, cash and budgets

`python -m app.seed` creates these simulated merchants:

| Phone | Merchant | Category |
| --- | --- | --- |
| 8000000001, 8000000002 | Swiggy, Zomato | Food |
| 8000000003, 8000000004 | Uber, Ola | Transportation |
| 8000000005, 8000000006 | Amazon, Flipkart | Shopping |
| 8000000007, 8000000008 | Netflix, Spotify | Entertainment |
| 8000000009 | City Electricity Board | Utilities |

1. `GET /categories` and note the id for Food.
2. `POST /budgets` with the **current month**:
   `{"month": "YYYY-MM", "category_id": <Food id>, "limit_paise": 50000}` (Rs 500)
3. `POST /cash-expenses`: `{"amount_paise": 40000, "description": "lunch"}`.
   It is categorized as Food and triggers the 80% alert.
4. `POST /payments` of `20000` to `8000000001`. The answer is `409 BUDGET_EXCEEDED`,
   with the `budget_id` and the minimum new limit. Nothing is saved.
5. To **cancel**, do nothing. To **proceed**, send it again and add
   `"budget_increases": [{"budget_id": <id>, "new_limit_paise": 60000}]`.
6. After the worker marks it `SUCCESS`, check `GET /expenses` and `GET /budgets`.
7. `PATCH /payments/{txn_ref}/category` corrects a category. The next payment to the same
   merchant uses your choice.

If more than one budget is exceeded (category and overall), include an increase for each.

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

-- Why each category was chosen
SELECT t.txn_ref, c.name, r.method
  FROM categorization_results r
  JOIN categories c ON c.id = r.category_id
  JOIN transactions t ON t.id = r.transaction_id
 ORDER BY r.id DESC LIMIT 10;

-- Budget limits that were raised
SELECT * FROM budget_changes ORDER BY id DESC;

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

## How categories and budgets work

**Category**, in order: your earlier correction, the merchant name, words in the
description, then `Transfers` for a person or `Uncategorized`. Keywords match whole words,
so `ola` does not match `cola`. Words from two categories mean no guess.

**Budget use** = successful payments + cash expenses + pending payments (reserved).
It is calculated from the records each time, never stored as a running total.

| Problem | Solution |
| --- | --- |
| Two expenses slip under one limit together | The user's row is locked while checking |
| A payment settles while usage is being totalled | Spent and reserved come from one SQL statement |
| Two workers miss an 80% alert | A per-user advisory lock during alert checks |
| The same alert repeats | A unique key per budget, level and limit |

## Layout

```text
app/
  main.py        application and error responses
  routers/       HTTP layer: input and output only
  services/      business rules and database transactions
  worker.py      settles pending payments
  seed.py        creates the simulated merchants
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
- An approved limit increase stays even if that payment later fails.
- A correction of a payment to a person is remembered only if it has a description.
- Cash expenses have no duplicate protection, so a double submit saves two entries.
- Custom categories and deleting a budget are not supported yet.
- The worker checks for due payments about once a second.
- Someone who knows an email can trigger its 15-minute lockout. Rate limiting by IP address
  would reduce this.
- Access tokens cannot be revoked before they expire, and there are no refresh tokens.
