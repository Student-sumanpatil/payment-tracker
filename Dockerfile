# One image runs the website+API (default) and the background worker:
#   docker run ... image                        -> uvicorn app.web:app
#   docker run ... image python -m app.worker   -> settles pending payments
# Stage 1 builds the React app; stage 2 is the small Python runtime.

FROM node:22-slim AS frontend
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.13-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /srv
COPY requirements.txt ./
# Skip pytest: the runtime image does not run tests.
RUN grep -vi '^pytest' requirements.txt > runtime-requirements.txt \
    && pip install -r runtime-requirements.txt
COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app
COPY --from=frontend /build/dist ./frontend/dist
RUN useradd --system --uid 10001 --no-create-home appuser
USER appuser
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=40s --retries=5 \
    CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/api/health', timeout=3)"
# --proxy-headers: trust X-Forwarded-* from your host's load balancer.
CMD ["uvicorn", "app.web:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
