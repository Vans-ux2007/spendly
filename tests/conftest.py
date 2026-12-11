import os
import sys
import tempfile
from datetime import date

import pytest

# Make the project root importable (app.py and database/ live there).
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import database.db as db  # noqa: E402

# app.py runs init_db() and seed_db() when it is imported. Point the DB at a
# throwaway file first so the real spendly.db is never touched, even at import.
db.DB_PATH = os.path.join(tempfile.mkdtemp(prefix="spendly-import-"), "import.db")

from app import app as flask_app  # noqa: E402


@pytest.fixture
def app(tmp_path, monkeypatch):
    """The Flask app, pointed at a fresh empty SQLite DB for each test.

    get_db() reads db.DB_PATH on every call, so patching it redirects all
    queries. Tables exist but no demo user is seeded.
    """
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    flask_app.config.update(TESTING=True, SECRET_KEY="test-secret")
    yield flask_app


# pytest-flask supplies `client` from the `app` fixture above.


@pytest.fixture
def user(app):
    """A registered user. The plain password is in user["password"]."""
    password = "password123"
    user_id = db.create_user("Test User", "test@example.com", password)
    return {
        "id": user_id,
        "name": "Test User",
        "email": "test@example.com",
        "password": password,
    }


@pytest.fixture
def logged_in_client(client, user):
    """A test client whose session is signed in as `user`."""
    with client.session_transaction() as sess:
        sess["user_id"] = user["id"]
        sess["user_name"] = user["name"]
    return client


@pytest.fixture
def add_expense(app):
    """Insert an expense row directly; returns its id.

    Usage: add_expense(user_id, 250.0, "Food", date.today().isoformat(), "Lunch")
    """

    def _add(user_id, amount, category="Food", on=None, description="Test"):
        conn = db.get_db()
        try:
            cur = conn.execute(
                "INSERT INTO expenses (user_id, amount, category, date, description) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    user_id,
                    amount,
                    category,
                    on or date.today().isoformat(),
                    description,
                ),
            )
            conn.commit()
            return cur.lastrowid
        finally:
            conn.close()

    return _add
