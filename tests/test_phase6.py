"""Phase 6: one-server web app, production settings, and the demo-data command."""
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app import demo
from app.config import Settings
from app.db import engine
from app.web import create_app


@pytest.fixture
def site(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<html>APP-SHELL</html>")
    (tmp_path / "assets" / "app.js").write_text("console.log(1)")
    (tmp_path.parent / "secret.txt").write_text("outside")
    with TestClient(create_app(tmp_path)) as c:
        yield c


def test_api_is_under_api_prefix(site):
    assert site.get("/api/health").json() == {"status": "ok"}
    assert site.get("/api/accounts").status_code == 401  # needs login, but exists


def test_unknown_api_path_is_json_not_the_page(site):
    r = site.get("/api/nope/nothing")
    assert r.status_code == 404
    assert "APP-SHELL" not in r.text


def test_static_file_is_served(site):
    r = site.get("/assets/app.js")
    assert r.status_code == 200 and r.text == "console.log(1)"


def test_deep_link_returns_the_app_shell(site):
    for path in ("/", "/insights", "/budgets/2026-12"):
        r = site.get(path)
        assert r.status_code == 200 and "APP-SHELL" in r.text


def test_cannot_read_files_outside_the_build_folder(site):
    r = site.get("/..%2fsecret.txt")
    assert "outside" not in r.text
    r = site.get("/%2e%2e/secret.txt")
    assert "outside" not in r.text


def test_security_headers_present(site):
    h = site.get("/insights").headers
    assert h["x-content-type-options"] == "nosniff"
    assert h["x-frame-options"] == "DENY"
    assert "x-content-type-options" in site.get("/api/health").headers


def test_missing_build_gives_clear_message(tmp_path):
    with TestClient(create_app(tmp_path / "nothing")) as c:
        r = c.get("/")
        assert r.status_code == 503 and r.json()["code"] == "FRONTEND_NOT_BUILT"


def test_production_rejects_placeholder_secret():
    base = dict(database_url="postgresql+psycopg://x:y@h/db", environment="production")
    for bad in ("change-me-" + "x" * 30, "a" * 40, "my-secret-key-" + "q" * 20):
        with pytest.raises(ValidationError):
            Settings(secret_key=bad, _env_file=None, **base)
    Settings(secret_key="9f3a1c7e5b2d8046fa91c3e7d5b82a40", _env_file=None, **base)


def test_development_accepts_simple_secret():
    Settings(database_url="postgresql+psycopg://x:y@h/db", _env_file=None,
             secret_key="test-only-secret-key-0123456789abcdef")


def test_demo_builds_working_data_and_is_repeatable(client, sql):
    with Session(engine) as db:
        first = demo.run(db)
    assert [r["email"] for r in first] == ["asha@demo.example", "ravi@demo.example"]
    with Session(engine) as db:
        assert demo.run(db) == []  # second run adds nothing

    users = sql("SELECT count(*) FROM users WHERE role = 'USER'")[0][0]
    assert users == 2
    # the pretend bank refused exactly the .13 payment of each user
    failed = sql("SELECT failure_reason FROM transactions WHERE status = 'FAILED'")
    assert [f[0] for f in failed] == ["BANK_DECLINED"] * 2
    # the books still balance and no payment is left hanging
    assert sql("SELECT count(*) FROM transactions WHERE status = 'PENDING'")[0][0] == 0
    assert sql("SELECT coalesce(sum(amount_paise), 0) FROM ledger_entries")[0][0] == 0
    assert sql("SELECT count(*) FROM budgets")[0][0] == 4

    # the demo login really works through the API
    r = client.post("/auth/login", data={"username": "asha@demo.example",
                                         "password": demo.PASSWORD})
    assert r.status_code == 200 and "access_token" in r.json()


def test_demo_refuses_production(monkeypatch, sql):
    from app import config
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("SECRET_KEY", "9f3a1c7e5b2d8046fa91c3e7d5b82a40")
    config.get_settings.cache_clear()
    try:
        with Session(engine) as db, pytest.raises(SystemExit):
            demo.run(db)
    finally:
        monkeypatch.undo()
        config.get_settings.cache_clear()
    # sql() opens and closes its own connection, so no lock is left behind
    assert sql("SELECT count(*) FROM users WHERE role = 'USER'")[0][0] == 0
