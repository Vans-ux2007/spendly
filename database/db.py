import os
import sqlite3
from datetime import date

from werkzeug.security import check_password_hash, generate_password_hash

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# DATABASE_PATH lets a deployment keep the file on a persistent volume.
DB_PATH = os.environ.get("DATABASE_PATH") or os.path.join(PROJECT_ROOT, "spendly.db")

DEMO_EMAIL = "demo@spendly.com"

CATEGORIES = [
    "Food",
    "Transport",
    "Bills",
    "Health",
    "Entertainment",
    "Shopping",
    "Other",
]


def get_db():
    """Return a SQLite connection with dict-like rows and foreign keys on."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    """Create all tables if they do not exist. Safe to call repeatedly."""
    conn = get_db()
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                name          TEXT NOT NULL,
                email         TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                created_at    TEXT DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS expenses (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id     INTEGER NOT NULL REFERENCES users(id),
                amount      REAL NOT NULL,
                category    TEXT NOT NULL,
                date        TEXT NOT NULL,
                description TEXT,
                created_at  TEXT DEFAULT (datetime('now'))
            );
            """
        )
        conn.commit()
    finally:
        conn.close()


def demo_account_enabled():
    """Return False if DEMO_ACCOUNT=off is set. Its password is public."""
    return os.environ.get("DEMO_ACCOUNT", "on").strip().lower() != "off"


def seed_db():
    """Insert a demo user and sample expenses, only if no users exist yet.

    Does nothing when the demo account is turned off.
    """
    if not demo_account_enabled():
        return
    conn = get_db()
    try:
        user_count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        if user_count > 0:
            return

        cursor = conn.execute(
            "INSERT INTO users (name, email, password_hash) VALUES (?, ?, ?)",
            ("Demo User", DEMO_EMAIL, generate_password_hash("demo123")),
        )
        user_id = cursor.lastrowid

        today = date.today()

        def day_in_month(day):
            # Clamp to today so no sample expense is dated in the future.
            return today.replace(day=min(day, today.day)).isoformat()

        sample_expenses = [
            (1, "Bills", 1850.00, "Electricity bill"),
            (3, "Food", 320.50, "Groceries"),
            (5, "Transport", 150.00, "Metro card recharge"),
            (8, "Health", 499.00, "Pharmacy"),
            (12, "Entertainment", 649.00, "Movie tickets"),
            (15, "Shopping", 1299.00, "T-shirt"),
            (18, "Food", 240.00, "Lunch with friends"),
            (22, "Other", 100.00, "Gift wrap"),
        ]
        rows = [
            (user_id, amount, category, day_in_month(day), description)
            for day, category, amount, description in sample_expenses
        ]
        conn.executemany(
            "INSERT INTO expenses (user_id, amount, category, date, description) "
            "VALUES (?, ?, ?, ?, ?)",
            rows,
        )
        conn.commit()
    finally:
        conn.close()


def get_user_by_email(email):
    """Return the users row for this email, or None."""
    conn = get_db()
    try:
        return conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    finally:
        conn.close()


def get_user_by_id(user_id):
    """Return the users row for this id, or None."""
    conn = get_db()
    try:
        return conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    finally:
        conn.close()


def create_user(name, email, password):
    """Insert a user with a hashed password and return the new id.

    Raises ValueError if the email is already registered.
    """
    conn = get_db()
    try:
        cursor = conn.execute(
            "INSERT INTO users (name, email, password_hash) VALUES (?, ?, ?)",
            (name, email, generate_password_hash(password)),
        )
        conn.commit()
        return cursor.lastrowid
    except sqlite3.IntegrityError:
        raise ValueError("An account with this email already exists.") from None
    finally:
        conn.close()


def verify_user(email, password):
    """Return the users row if email and password match, else None.

    The demo account never matches while it is turned off.
    """
    if not email or not password:
        return None
    if email == DEMO_EMAIL and not demo_account_enabled():
        return None
    user = get_user_by_email(email)
    if user is None or not check_password_hash(user["password_hash"], password):
        return None
    return user


def get_expenses_by_user(user_id, start_date, end_date):
    """Return this user's expenses dated start_date..end_date, newest first.

    Both dates are inclusive "YYYY-MM-DD" strings; dates are stored as ISO
    text, so comparing them as text compares them as dates. Each dict has id,
    date, description, category and amount. Rows that share a date are
    ordered by id, so the most recently added comes first. Returns [] if the
    user has no expenses in the range.
    """
    conn = get_db()
    try:
        rows = conn.execute(
            "SELECT id, date, description, category, amount "
            "FROM expenses WHERE user_id = ? AND date BETWEEN ? AND ? "
            "ORDER BY date DESC, id DESC",
            (user_id, start_date, end_date),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def create_expense(user_id, amount, category, expense_date, description=None):
    """Insert an expense for this user and return the new id.

    `expense_date` is a "YYYY-MM-DD" string. The table has no CHECK
    constraints, so callers must validate the values first.
    """
    conn = get_db()
    try:
        cursor = conn.execute(
            "INSERT INTO expenses (user_id, amount, category, date, description) "
            "VALUES (?, ?, ?, ?, ?)",
            (user_id, amount, category, expense_date, description),
        )
        conn.commit()
        return cursor.lastrowid
    finally:
        conn.close()


def get_expense_by_id(expense_id, user_id):
    """Return this user's expense as a dict, or None.

    The dict has id, amount, category, date and description. The query also
    filters on user_id, so another user's expense is never returned.
    """
    conn = get_db()
    try:
        row = conn.execute(
            "SELECT id, amount, category, date, description "
            "FROM expenses WHERE id = ? AND user_id = ?",
            (expense_id, user_id),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def update_expense(
    expense_id, user_id, amount, category, expense_date, description=None
):
    """Update this user's expense and return True if a row was changed.

    `expense_date` is a "YYYY-MM-DD" string. Returns False when no expense
    matches both the id and the user. The table has no CHECK constraints, so
    callers must validate the values first.
    """
    conn = get_db()
    try:
        cursor = conn.execute(
            "UPDATE expenses SET amount = ?, category = ?, date = ?, "
            "description = ? WHERE id = ? AND user_id = ?",
            (amount, category, expense_date, description, expense_id, user_id),
        )
        conn.commit()
        return cursor.rowcount > 0
    finally:
        conn.close()


def remove_expense(expense_id, user_id):
    """Permanently delete this user's expense and return True if a row was deleted.

    Returns False when no expense matches both the id and the user, so another
    user's expense is never deleted.
    """
    conn = get_db()
    try:
        cursor = conn.execute(
            "DELETE FROM expenses WHERE id = ? AND user_id = ?",
            (expense_id, user_id),
        )
        conn.commit()
        return cursor.rowcount > 0
    finally:
        conn.close()
