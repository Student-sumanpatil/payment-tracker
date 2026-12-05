# Deployment guide

This app moves **simulated** money only. Deploying it is still a good exercise, and the same
steps apply to a real service. Read "Before real users" first.

## What runs

| Process | Command | Purpose |
| --- | --- | --- |
| Website + API | `uvicorn app.web:app --host 0.0.0.0 --port 8000 --proxy-headers` | Serves the browser app and `/api` |
| Worker | `python -m app.worker` | Settles pending payments. Without it every payment stays `PENDING` until it expires |
| Migrations | `alembic upgrade head` | Run once per release, before the new code starts |
| PostgreSQL | managed service | All data |

The Docker image runs the first two (the worker just overrides the command). More than one
worker is safe: they take rows with `FOR UPDATE SKIP LOCKED`.

## Settings (environment variables)

| Name | Required | Notes |
| --- | --- | --- |
| `DATABASE_URL` | yes | `postgresql+psycopg://USER:PASSWORD@HOST:5432/DBNAME` |
| `SECRET_KEY` | yes | Random, 32+ characters. Changing it logs everyone out |
| `ENVIRONMENT` | recommended | Set `production`. It rejects placeholder secret keys and disables `python -m app.demo` |
| `GEMINI_API_KEY` | no | Leave empty to switch the LLM features off |

Generate a key: `python -c "import secrets; print(secrets.token_hex(32))"`.
Keep secrets in your host's secret store, never in git.

## Option A: one machine with Docker Compose

1. Install Docker. Copy the project to the machine.
2. Create `.env` with `SECRET_KEY=...` and `ENVIRONMENT=production`.
3. `docker compose --profile full up -d --build`
4. Put a reverse proxy with HTTPS (Caddy or nginx) in front of port 8000.

The bundled Compose file uses the password `tracker` and a published database port. That is
fine for a laptop, not for a server. For a server, use a managed PostgreSQL (or change the
password and remove the `ports:` entry of `db`) and set `DATABASE_URL` accordingly.

## Option B: a container platform (Render, Railway, Fly.io and similar)

1. Create a managed PostgreSQL and copy its connection string. Change the start of the string
   to `postgresql+psycopg://`.
2. Create a **web service** from the `Dockerfile`. Set the environment variables above.
   Health check path: `/api/health`.
3. Run `alembic upgrade head` once as a release/pre-deploy command.
4. Create a **background worker** service from the same image with the command
   `python -m app.worker`, and the same variables.
5. Open the web address and register. Do **not** run the demo command.

Each platform words these steps differently; check its documentation for "release command" and
"background worker".

## Before real users

This list is honest: the app is a learning project and is not ready for public use as is.

- Use HTTPS only (the proxy or platform does this).
- Add rate limiting at the proxy for `/api/auth/login` and the recipient lookup.
- Add a Content-Security-Policy header at the proxy.
- Move the login token from `sessionStorage` to an HttpOnly cookie with CSRF protection.
- Back up PostgreSQL and test a restore.
- Run a second web process only if you accept that the LLM pause after a failure is per process.
- Keep `ENVIRONMENT=production` and never load the demo data.
- If you ever connected this to real money, every simulated part (the gateway, top-ups) would
  have to be replaced by a regulated provider, and the legal side is a project of its own.

## Checking a deployment

```bash
curl https://YOUR-HOST/api/health     # {"status":"ok"}
```

Then register, add money, pay a simulated merchant, and watch the payment move from
`PENDING` to `SUCCESS`. If it stays `PENDING`, the worker is not running.
