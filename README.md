# Payment and Expense Tracker

A **simulated** payment application built with FastAPI and PostgreSQL. All balances are
virtual. No real UPI or bank payment is made, and no real account numbers are collected.

## What works now (Phases 1 to 6)
## What works now (Phases 1 to 5B)

- Registration and login (Argon2 password hashes, 30-minute JWT, lockout after 5 failures)
- Simulated bank accounts and wallets, with one primary account per user
- Top-ups that are safe to retry, recorded in a double-entry ledger, with a stored notification
- Payment PIN with lockout
- Payments between users: quote, hold, then settlement by a background worker
- `PENDING`, `SUCCESS` and `FAILED` states, expiry, and duplicate protection
- Automatic categorization: your corrections, keyword rules, a trained model, then an
  optional LLM (Gemini)
- Cash expenses: add, edit and delete, shown together with digital payments
- Monthly and category budgets, 80% and 90% alerts, and cancel or raise the limit
- Simulated merchants to pay
- Transaction history with search, filters and paging
- Notifications with an unread count
- Dashboard figures, category and trend charts, and a CSV report
- Ask about your spending in your own words (needs a Gemini key)
- A monthly summary in plain sentences, written by the app or, on request, by Gemini
- A React browser app for all of the above
- The full database schema
- Tests against real PostgreSQL
- One-server mode (API and browser app together), a Dockerfile, a full-stack Docker Compose
  profile, demo data, a CI workflow and a [deployment guide](docs/DEPLOYMENT.md)

Not built yet: transfers between your own accounts.

## Quickest start: the whole app in Docker

You need Docker and nothing else. In a terminal in this folder:

```bash
cp .env.example .env        # Windows PowerShell: copy .env.example .env
python -c "import secrets; print(secrets.token_hex(32))"   # paste it after SECRET_KEY= in .env
docker compose --profile full up --build
```

Wait until the log says the app has started, then open http://localhost:8000. In a second
terminal, add sample people, payments and budgets:

```bash
docker compose --profile full run --rm app python -m app.demo
```

Log in with `asha@demo.example` and `DemoPass123` (payment PIN `4821`). Stop with Ctrl+C;
`docker compose down -v` also deletes the data.

Without Docker, use the steps below, then optionally [one-server mode](#one-server-mode).

## Setup

You need Python 3.11 or later, Node.js 20.19+ or 22.12+ (for the browser app), and either
Docker or a local PostgreSQL 15 or later.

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

`GEMINI_API_KEY=` is optional. Without it, asking questions and AI-written summaries are
switched off and everything else works; see
[Automatic categorization](#automatic-categorization) and
[Insights](#insights-ask-about-your-spending-and-monthly-summary).

```bash
alembic upgrade head
python -m app.seed
uvicorn app.main:app --reload --port 8001
```

In a **second terminal**, with the virtual environment activated, start the settlement worker:

```bash
python -m app.worker
```

The API documentation is at http://127.0.0.1:8001/docs.

### 4. Start the browser app

In a **third terminal**:

```bash
cd frontend
npm install
npm run dev
```

Open the address it prints, normally http://localhost:5173.

The browser app sends its `/api` requests to port 8001. If your API uses another port, set
`VITE_API_TARGET` before `npm run dev`. In PowerShell:
`$env:VITE_API_TARGET="http://127.0.0.1:8000"`

After pulling new code, run `pip install -r requirements.txt`, `alembic upgrade head`,
`python -m app.seed` and `npm install` again, then restart all three processes.

### 5. Test

```bash
pytest
```

The tests use `tracker_test` and **drop all its tables** before each test. They refuse any
database whose name does not end in `_test`.

Browser app tests (money parsing, chart axes and category wording):

```bash
cd frontend
npm test
```

## One-server mode

For a demo or a deployment you do not need the Vite server. Build the browser app once and
let FastAPI serve it together with the API (the API is then under `/api`):

```bash
cd frontend
npm install
npm run build
cd ..
uvicorn app.web:app --port 8000
python -m app.worker        # second terminal
```

Open http://localhost:8000. API documentation is at http://localhost:8000/api/docs.

## Demo data

```bash
python -m app.demo
```

Adds two users (`asha@demo.example` and `ravi@demo.example`, password `DemoPass123`, PIN
`4821`), two accounts each, cash expenses over about ten weeks, payments to the simulated
merchants (one ending `.13`, which the pretend bank refuses), and budgets close enough to
their limits to show alerts. It uses the same service code as the API, so every rule
applies. Running it again adds nothing. It refuses to run when `ENVIRONMENT=production`.
The password is public, so never use this data on a server other people can reach.

## Demo in the browser

Keep the API, worker and web app running. Open **two tabs**: each tab keeps its own login.

| Step | Where | What to show |
| --- | --- | --- |
| 1 | Both tabs | Register Asha (`9000000001`) and Ravi (`9000000002`) |
| 2 | Both tabs, **Accounts** | Add an account, add money. Asha also sets a PIN |
| 3 | Asha, **Budgets** | A Food budget of 500 for this month |
| 4 | Asha, **Pay** | 420 to Swiggy: Food is chosen, `PENDING`, then `SUCCESS`, then an 80% alert |
| 5 | Asha, **Pay** | 200 to Zomato: the budget question. Cancel once, then raise the limit |
| 6 | Asha, **Pay** | 100 to Ravi's number. Ravi's tab updates by itself |
| 7 | Asha, **Pay** | An amount ending `.13` fails; more than the balance fails |
| 8 | Asha, **Expenses** | Add cash `auto fare` (keyword), `veg thali` (model), `house help` (no match). Edit one, delete one |
| 9 | Asha, **History** | Search, filter, correct a category |
| 10 | Asha, **Dashboard** | Totals, categories, digital and cash, trends, CSV |
| 11 | Asha, **Insights** | The summary and its figures. With a key: **Write with AI**, then ask `How much did I spend on food this month?` |

## Try the API in Swagger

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
SELECT COALESCE(t.description, e.description) AS description, c.name, r.method,
       r.confidence, r.model_version
  FROM categorization_results r
  JOIN categories c ON c.id = r.category_id
  LEFT JOIN transactions t ON t.id = r.transaction_id
  LEFT JOIN cash_expenses e ON e.id = r.cash_expense_id
 ORDER BY r.id DESC LIMIT 10;

-- How many decisions each method made
SELECT method, count(*) FROM categorization_results GROUP BY method ORDER BY 2 DESC;

-- Cached LLM answers
SELECT s.text_key, c.name, s.model, s.created_at
  FROM llm_suggestions s JOIN categories c ON c.id = s.category_id
 ORDER BY s.id DESC LIMIT 10;

-- AI requests counted against the daily limit (the question itself is not stored)
SELECT user_id, purpose, created_at FROM llm_usage ORDER BY id DESC LIMIT 10;

-- Saved AI-written summaries
SELECT user_id, month, model, sentences FROM monthly_summaries ORDER BY id DESC LIMIT 5;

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

## Automatic categorization

Picture a teller sorting payment slips. Easy slips are sorted at once; only the puzzling
ones are sent to a specialist. The first step that has an answer wins.

| Order | Method | What it does | Cost |
| --- | --- | --- | --- |
| 1 | `USER` | Your own earlier correction for the same shop or text | Free |
| 2 | `RULE` | Keywords in the shop name, then the description (`ola` does not match `cola`) | Free |
| 3 | `MODEL` | A small trained classifier, only if it is at least 80% sure | Free, local |
| 4 | `LLM` | Gemini chooses from a fixed list. Needs a key | One API call per new text |
| 5 | `FALLBACK` | `Transfers` for a person, otherwise `Uncategorized` | Free |

The confirmation screen and the "saved" message say which method was used. Every decision
is stored in `categorization_results`; when you overrule a suggestion, both are stored.

### The model

- **Input:** the description in lowercase, without numbers, e-mail addresses or UPI IDs.
- **Features:** TF-IDF of character n-grams (2 to 5 letters), so `petrl` still resembles
  `petrol`.
- **Classifier:** logistic regression (scikit-learn), which gives a probability.
- **Classes:** Food, Transportation, Shopping, Utilities, Entertainment and `Other`.
  `Other` (rent, medicine, fees) lets the model say "none of these".
- **Training:** about 480 short examples in `app/ml/data/training.csv`. They were written by
  an AI assistant (Claude) for this project, not collected from real users. The model is
  trained when the API starts, in under a second. No model file is stored.
- **Amount** is not used. It says little about the category and was not tested.

### How accurate is it?

```bash
python -m app.ml.evaluate
```

| Measurement | Result |
| --- | --- |
| Cross-validation: whole ideas held out from training, 80% threshold | Decides 24% of them, 90% right |
| The same, counting every guess | 63% right |
| Fixed test set (90 examples), counting every guess | 86% right, macro-F1 0.855 |
| Test set, 80% threshold | Decides 41 of 90, all 41 right |
| Test set, keyword rules only | Decides 6 of 90, 5 right |
| Test set, rules and model | Decides 43 of 90, 42 right |
| Test examples in which every word is new (only 5) | 1 of 5 right; none decided |

Read these numbers carefully:

- The same AI assistant wrote the training and test examples. 85 of the 90 test examples
  share a word with the training data, so the test result is **optimistic**.
  Cross-validation is the more cautious figure.
- The test set was written before the training data, and the settings and the threshold
  were chosen by cross-validation only.
- These are not real users' descriptions. Accuracy in real use is unknown.
- The model is weak on words it has never seen. The threshold makes it stay silent then.

### The LLM fallback (optional)

1. Create an API key in Google AI Studio.
2. Put it in `.env` after `GEMINI_API_KEY=`. Never commit or share it.
3. Try it, then restart the API:

```bash
python -m app.ml.check_llm "yoga mat"
python -m app.ml.evaluate --llm
```

The second command measures the LLM on the examples the rules and model leave open. It
pauses between questions because free keys are rate limited, so it takes some minutes.

| Risk | Safeguard |
| --- | --- |
| Cost | Asked only when steps 1 to 3 fail; answers are cached; 200 new answers per day |
| Slow or broken service | 3 second timeout, then `Uncategorized`; a 60 second pause after a failure |
| A payment waiting on the network | Only the preview and cash entry may ask. Confirming a payment reads the cache |
| Database locks held while waiting | The question is asked before any lock, with no transaction open |
| Made-up categories | The reply must match a fixed list, and is checked again by the app |
| Instructions hidden in a description | Sent as data; the only possible effect is one listed category |
| Privacy | Notes on payments to people are never sent. Numbers, e-mails and UPI IDs are removed. `store: false` is requested |

**What is still sent:** the words of cash descriptions and of shop payments, including any
names typed there. Google's terms differ for free and paid keys, and free-key data may be
used to improve their products. Do not type private information in a demo with a free key.

Settings you can add to `.env`: `ML_ENABLED`, `ML_THRESHOLD`, `LLM_MODEL`,
`LLM_TIMEOUT_SECONDS`, `LLM_DAILY_LIMIT`, `LLM_INSIGHT_TIMEOUT_SECONDS`,
`LLM_USER_DAILY_LIMIT`.

### Improving the model from corrections

```bash
python -m app.ml.corrections corrections.csv
python -m app.ml.evaluate --extra corrections.csv
```

1. The first command exports the categories users chose themselves.
2. **Read the file.** Delete private or wrong rows.
3. The second command shows the results with those rows added.
4. Add the rows to `training.csv` (with a `group` for similar phrasings) only if the test
   result does not get worse. Never copy test examples into the training data.

### Why not RAG or fine-tuning?

| Option | Decision |
| --- | --- |
| RAG (search for related documents first) | Not needed to pick one label from six; the list fits in the prompt |
| Fine-tuning an LLM | Needs much more labelled data and costs more; not justified yet |
| Sending everything to an LLM | Slower, costs money, shares more data, and fails when the service does |

## Insights: ask about your spending, and monthly summary

Both are on the **Insights** screen. One rule covers both: **the app calculates, the LLM
only reads or words things.**

| API | Purpose | Calls the LLM |
| --- | --- | --- |
| `POST /insights/ask` `{"question": "..."}` | Answer a spending question | Yes |
| `GET /insights/summary?month=` | The month in sentences, with the figures | No |
| `POST /insights/summary?month=` | Ask the LLM to word the summary | Yes, unless saved |

### Ask about your spending

Picture a customer asking the teller a question. A specialist only fills in a search slip;
the teller checks the slip, looks in the records and does the sum.

| Step | What happens | Where |
| --- | --- | --- |
| 1 | E-mail addresses, UPI IDs and long numbers are removed from the question | `ml/text.py` |
| 2 | The daily limit is counted and saved | `services/ai_limits.py` |
| 3 | Gemini fills a form: what, category, period, cash or digital, search word | `services/ask.py` |
| 4 | The app checks every field of the form against fixed lists | `services/ask.py` |
| 5 | The app turns the period into dates and runs its own query for this user only | `services/ask.py` |
| 6 | The app writes the answer and shows a **Read as** line | Screen |

It can answer: a total, spending by category, the biggest category, and the largest
expense. Each can be narrowed by period, category, cash or digital, or one shop or word.
It declines balance, income, budgets, averages, comparisons, predictions, advice, date
ranges and exclusions.

| Risk | Safeguard |
| --- | --- |
| The LLM writes harmful SQL | It never writes SQL; it only chooses from fixed values |
| It invents an amount | It never sees records or amounts, and never writes the answer |
| Another user's data appears | The user comes from the login token, never from the LLM |
| It misreads the question | **Read as** shows the category, dates and filters used |
| Instructions hidden in a question | The only possible effect is one allowed search form |

### Monthly summary

- The app always writes a summary itself: total, change from the previous month, biggest
  category, biggest rise, cash and digital, and budgets. This needs no key.
- A month still running is compared with the **same days** of the previous month.
- **Write with AI** sends category totals and budgets to Gemini. Shops, names and
  descriptions are not sent.
- The AI text is rejected if it contains a number or a category that is not in those
  figures. The app's own text is shown instead.
- Accepted text is saved and reused until the figures change, so reopening costs nothing.

**What the check cannot do:** it cannot tell whether a correct number is attached to the
wrong thing, or whether "more" should be "less", or catch numbers written as words. That
is why the figures table stays on screen and the text is labelled "Written by AI".

### Cost and limits

| Limit | Default |
| --- | --- |
| Questions and AI summaries per user per day | 30 (`LLM_USER_DAILY_LIMIT`) |
| The same, for the whole app | 200 (`LLM_DAILY_LIMIT`, counted apart from categorization) |
| Waiting for an answer | 10 seconds (`LLM_INSIGHT_TIMEOUT_SECONDS`) |
| After a failed call | No AI calls for 60 seconds |

### How well does it understand questions?

The automatic tests use a fake server, so they prove the app's safeguards, **not** how
well Gemini reads questions. Measure that with your own key:

```bash
python -m app.ml.check_questions
```

It sends 27 made-up questions from `app/ml/data/questions.csv`, one every 5 seconds, and
lists each one that was read wrongly. It is a quick check, not proof of real-world
accuracy.

### What is sent to Google

| Feature | Sent | Not sent |
| --- | --- | --- |
| Question | The question as typed, minus IDs and long numbers | Your records, name, balance |
| Summary | Month totals, category totals, counts, budgets | Shops, names, descriptions |

Names typed in a question are sent. Free-key data may be used to improve Google's
products, so use made-up data in demos.

## How budgets work

**Budget use** = successful payments + cash expenses + pending payments (reserved).
It is calculated from the records each time, never stored as a running total.

| Problem | Solution |
| --- | --- |
| Two expenses slip under one limit together | The user's row is locked while checking |
| A payment settles while usage is being totalled | Spent and reserved come from one SQL statement |
| Two workers miss an 80% alert | A per-user advisory lock during alert checks |
| The same alert repeats | A unique key per budget, level and limit |

## History, notifications and dashboard

| API | Purpose |
| --- | --- |
| `GET /transactions` | `status`, `direction`, `category`, `from`, `to`, `min`, `max` (paise), `q`, `cursor`, `limit` |
| `GET /notifications` | Latest alerts and the unread count |
| `PATCH /notifications/{id}/read` | Mark one as read |
| `POST /notifications/read-all?up_to={id}` | Mark everything up to the newest one you saw |
| `GET /dashboard/summary?month=` | Balance, income, expenses, cash and digital |
| `GET /dashboard/categories?month=` | Spending per category |
| `GET /dashboard/trends?period=week\|month&count=` | Spending over time, with empty periods as zero |
| `GET /reports/expenses.csv?month=` | Download one month |
| `GET /merchants` | The demo shops |

| Figure | Meaning |
| --- | --- |
| Income | Successful money received from other users. Top-ups are not income |
| Expenses | Cash expenses + successful payments and transfers you sent |
| Available balance | All account balances minus money held for pending payments |
| Dates | India time (a payment at 01:30 belongs to the new day) |

| Problem | Solution |
| --- | --- |
| Rows repeat when new payments arrive while paging | Keyset paging: "older than the last row you saw" |
| `%` typed in search matches everything | LIKE wildcards are escaped |
| Totals disagree while the worker is settling | Each dashboard figure set comes from one SQL statement |
| A description such as `=1+1` runs in Excel | CSV cells that look like formulas get a leading `'` |
| A receiver sees someone's failed attempt or category | Receivers see only successful payments, without the category |

## How the browser app works

Picture the bank again: React is the customer counter, FastAPI is the teller.

| Topic | How |
| --- | --- |
| Talking to the API | One file, `frontend/src/lib/api.js`. The dev server forwards `/api`, so no CORS |
| Login | The token is kept in `sessionStorage` and sent with every request |
| Money | Typed text becomes integer paise without decimal arithmetic |
| No double payment | One idempotency key per intended payment, reused when retrying |
| Live updates | Notifications are checked every 4 seconds; new ones reload the page data |
| Pending payments | The status is checked every 2 seconds until it is final |
| Charts | Recharts for trends, plain HTML and CSS bars elsewhere, each with a table view |

## Layout

```text
app/
  main.py        application and error responses
  web.py         one server: the API under /api plus the built browser app
  demo.py        sample data for demos
  routers/       HTTP layer: input and output only
  services/      business rules and database transactions
  ml/            the trained categorizer, its data and the evaluation tools
  worker.py      settles pending payments
  seed.py        creates the simulated merchants
  models.py      ORM mappings
  schemas.py     request and response validation
  security.py    password hashing and tokens
alembic/         database migrations (the source of truth for the schema)
Dockerfile       one image for the website/API and the worker
docker-compose.yml  database only by default; `--profile full` runs everything
.github/workflows/ci.yml  tests and a Docker build on every push
docs/DEPLOYMENT.md  what to change before real users
tests/           API, concurrency and database-rule tests
frontend/
  src/pages/       one file per screen
  src/components/  charts, budget dialog, pop-up notifications
  src/lib/         API calls, money, dates, shared hooks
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
- A script injected into the page could read the token in `sessionStorage`. An HttpOnly
  cookie with CSRF protection would be safer for a public deployment.
- The browser app polls for updates. WebSockets or server-sent events would be quicker.
- The Docker image, the CI workflow and the full Compose profile were written but could not
  be run in the environment where this code was produced (it had no access to Docker
  registries). The first CI run is their real test; see the deployment guide.
- Served pages carry basic security headers but no Content-Security-Policy yet.
- There is no rate limiting. A public deployment needs it at the reverse proxy.
- Search scans the user's own rows. A large history would need a text-search index.
- The model knows English and romanised words. Other scripts are not supported.
- The daily categorization limit is shared by all users, so one user could use it up.
- Several users together can use up the app-wide limit for questions and summaries.
- A failed AI request still counts towards the daily limit.
- Each question is separate: "and the month before?" is not understood.
- Questions are not stored, so there is no history of them.
- Amounts in answers are written as "Rs", while tables show the rupee sign.
- LLM answers are cached for everyone and never expire. A wrong one is overruled only for
  the user who corrects it.
- The LLM timeout applies to each network step, and the pause after a failure applies to
  each API process.
- Adding or removing the LLM key needs an API restart.
