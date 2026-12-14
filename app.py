import os
import re
from datetime import date, timedelta
from decimal import Decimal

from flask import (
    Flask,
    abort,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from database.db import (
    CATEGORIES,
    init_db,
    seed_db,
    get_user_by_email,
    get_user_by_id,
    get_expenses_by_user,
    create_expense,
    create_user,
    get_expense_by_id,
    remove_expense,
    update_expense,
    verify_user,
)

app = Flask(__name__)
# Signs the session cookie (sign-in and flash). The fallback is for local development only.
app.secret_key = os.environ.get("SECRET_KEY", "dev-only-insecure-key")

with app.app_context():
    init_db()
    seed_db()


# ------------------------------------------------------------------ #
# Profile helpers                                                     #
# ------------------------------------------------------------------ #

# The "Recent transactions" table shows at most this many rows.
RECENT_TRANSACTIONS_LIMIT = 10

# Period filter options, in display order. Each is a rolling window ending
# today: days_back is how many days before today it also includes.
PERIODS = {
    "today": {"label": "Today", "days_back": 0, "phrase": "today"},
    "week": {"label": "Last week", "days_back": 6, "phrase": "in the last 7 days"},
    "month": {"label": "Last month", "days_back": 29, "phrase": "in the last 30 days"},
}
DEFAULT_PERIOD = "today"


def get_period_range(period, today=None):
    """Return the (start, end) ISO dates for a PERIODS key, both inclusive."""
    end = today or date.today()
    start = end - timedelta(days=PERIODS[period]["days_back"])
    return start.isoformat(), end.isoformat()


DATE_FORMAT_ERROR = "Enter dates as YYYY-MM-DD."
DATE_ORDER_ERROR = "Start date must be on or before the end date."

# Exactly YYYY-MM-DD with ASCII digits. date.fromisoformat alone is too lenient:
# it also accepts forms such as "20261201".
ISO_DATE_PATTERN = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def parse_iso_date(value):
    """Return a date for an exact "YYYY-MM-DD" string of a real day, else None."""
    if not ISO_DATE_PATTERN.fullmatch(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:  # well-formed but impossible, e.g. 2026-02-30
        return None


def format_short_date(value):
    """Turn a date or "2026-12-10" into "10 Dec 2026"."""
    if isinstance(value, str):
        value = date.fromisoformat(value)
    return value.strftime("%d %b %Y")


def preset_period(key, today=None):
    """Return the resolved period dict for a PERIODS key."""
    start, end = get_period_range(key, today)
    return {
        "key": key,
        "label": PERIODS[key]["label"],
        "phrase": PERIODS[key]["phrase"],
        "start": start,
        "end": end,
    }


def custom_period(start, end):
    """Return the resolved period dict for a custom range of two dates."""
    if start == end:
        phrase = f"on {format_short_date(start)}"
    else:
        phrase = f"from {format_short_date(start)} to {format_short_date(end)}"
    return {
        "key": "custom",
        "label": "Custom range",
        "phrase": phrase,
        "start": start.isoformat(),
        "end": end.isoformat(),
    }


def resolve_date_filter(args, today=None):
    """Work out which dates the profile page shows from its query string.

    Returns (period, error). `period` is a dict with key, label, phrase and
    inclusive ISO start/end dates; `error` is a message or None.

    - No start or end: the `period` preset (unknown values become the default).
    - One date only: just that day. Both dates: that range. `period` is ignored.
    - Invalid dates: the default preset plus an error message.
    """
    raw_start = args.get("start", "").strip()
    raw_end = args.get("end", "").strip()

    if not raw_start and not raw_end:
        key = args.get("period", DEFAULT_PERIOD)
        if key not in PERIODS:
            key = DEFAULT_PERIOD
        return preset_period(key, today), None

    start = parse_iso_date(raw_start) if raw_start else None
    end = parse_iso_date(raw_end) if raw_end else None
    if (raw_start and start is None) or (raw_end and end is None):
        return preset_period(DEFAULT_PERIOD, today), DATE_FORMAT_ERROR

    # A single date means just that day.
    start = start or end
    end = end or start
    if start > end:
        return preset_period(DEFAULT_PERIOD, today), DATE_ORDER_ERROR
    return custom_period(start, end), None


def profile_view_args(period):
    """Return the profile query args that show this resolved period again."""
    if period["key"] == "custom":
        return {"start": period["start"], "end": period["end"]}
    return {"period": period["key"]}


def requested_view_args(args):
    """Return the profile view named in a query string, as clean query args.

    Returns {} if the query string names no view or its dates are invalid.
    """
    if not any(args.get(name, "").strip() for name in ("period", "start", "end")):
        return {}
    period, error = resolve_date_filter(args)
    return {} if error else profile_view_args(period)


def get_initials(name):
    """Return up to two upper-case initials from a name, or "?" if empty."""
    parts = name.split()[:2]
    return "".join(part[0] for part in parts).upper() or "?"


def summarise_categories(transactions):
    """Group spending by category: name, amount and whole-number percent.

    Sorted by amount, largest first. Any rounding difference goes to the
    largest category so the percentages always add up to 100.
    """
    totals = {}
    for txn in transactions:
        totals[txn["category"]] = totals.get(txn["category"], 0) + txn["amount"]
    grand_total = sum(totals.values())
    if not grand_total:
        return []

    categories = [
        {"name": name, "amount": amount, "percent": round(amount * 100 / grand_total)}
        for name, amount in sorted(
            totals.items(), key=lambda item: item[1], reverse=True
        )
    ]
    categories[0]["percent"] += 100 - sum(c["percent"] for c in categories)
    return categories


def build_profile_context(user, expenses, period):
    """Return the template variables for profile.html.

    `user` is the signed-in user's row. `period` is the dict returned by
    resolve_date_filter (a preset or a custom range). `expenses` is all of
    that user's expenses in the period, newest first (from
    get_expenses_by_user). The stats and the category breakdown cover every
    one of them; the "Recent transactions" table gets only the newest
    RECENT_TRANSACTIONS_LIMIT.
    """
    categories = summarise_categories(expenses)
    return {
        "user": {
            "name": user["name"],
            "email": user["email"],
            # created_at is "YYYY-MM-DD HH:MM:SS"; keep just the date part.
            "member_since": (user["created_at"] or "")[:10],
            "initials": get_initials(user["name"]),
        },
        "stats": {
            "total_spent": sum(expense["amount"] for expense in expenses),
            "transaction_count": len(expenses),
            "top_category": categories[0]["name"] if categories else "—",
        },
        "transactions": expenses[:RECENT_TRANSACTIONS_LIMIT],
        "categories": categories,
        "period": period,
        "view_args": profile_view_args(period),
        "periods": [
            {"key": key, "label": option["label"]} for key, option in PERIODS.items()
        ],
    }


# ------------------------------------------------------------------ #
# Analytics helpers                                                   #
# ------------------------------------------------------------------ #

# Range options for /analytics, in display order. Each range starts on the
# first day of a calendar month and ends today.
ANALYTICS_RANGES = {
    "3m": {"label": "Last 3 months", "months": 3},
    "6m": {"label": "Last 6 months", "months": 6},
    "12m": {"label": "Last 12 months", "months": 12},
}
DEFAULT_ANALYTICS_RANGE = "6m"

# The "Largest expenses" table shows at most this many rows.
LARGEST_EXPENSES_LIMIT = 5


def month_start(today, months_back):
    """Return the first day of the month `months_back` months before today's."""
    year, month_index = divmod(today.year * 12 + today.month - 1 - months_back, 12)
    return date(year, month_index + 1, 1)


def resolve_analytics_range(key, today=None):
    """Work out the dates for an ANALYTICS_RANGES key.

    An unknown key becomes the default, so the raw query-string text never
    reaches the date maths. Returns a dict with key, label, months, days (an
    int, start and end both counted), the ISO start/end of the range, and the
    ISO previous_start/previous_end of the equally long period right before it.
    """
    if key not in ANALYTICS_RANGES:
        key = DEFAULT_ANALYTICS_RANGE
    option = ANALYTICS_RANGES[key]
    end = today or date.today()
    start = month_start(end, option["months"] - 1)
    days = (end - start).days + 1
    previous_end = start - timedelta(days=1)
    previous_start = previous_end - timedelta(days=days - 1)
    return {
        "key": key,
        "label": option["label"],
        "months": option["months"],
        "days": days,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "previous_start": previous_start.isoformat(),
        "previous_end": previous_end.isoformat(),
    }


def build_monthly_trend(expenses, start, end):
    """Return one dict per calendar month from start to end, zero-filled.

    `start` and `end` are ISO dates. Each dict has label ("Dec 2026"), amount
    and is_current (True for the month that holds `end`).
    """
    first = date.fromisoformat(start)
    last = date.fromisoformat(end)

    totals = {}
    for expense in expenses:
        month_key = expense["date"][:7]  # "YYYY-MM"
        totals[month_key] = totals.get(month_key, 0) + expense["amount"]

    trend = []
    current = first.replace(day=1)
    while current <= last:
        trend.append(
            {
                "label": current.strftime("%b %Y"),
                "amount": totals.get(current.strftime("%Y-%m"), 0),
                "is_current": (current.year, current.month) == (last.year, last.month),
            }
        )
        current = month_start(current, -1)
    return trend


def compare_totals(current_total, previous_total, days):
    """Compare this period's total with the previous period's.

    Returns a dict with direction ("up", "down", "same" or "none"), the
    absolute change `amount`, whole-number `percent` (None when there is no
    previous spending to compare with), the two totals and `days`.
    "none" means the previous total is 0. Totals are rounded to paise first,
    so floating-point noise never reads as a change.
    """
    current_total = round(current_total, 2)
    previous_total = round(previous_total, 2)
    change = round(current_total - previous_total, 2)

    if previous_total == 0:
        direction, percent = "none", None
    elif change == 0:
        direction, percent = "same", 0
    else:
        direction = "up" if change > 0 else "down"
        percent = round(abs(change) * 100 / previous_total)

    return {
        "direction": direction,
        "amount": abs(change),
        "percent": percent,
        "current_total": current_total,
        "previous_total": previous_total,
        "days": days,
    }


def compare_categories(current, previous):
    """Add each category's change against the previous period.

    `current` and `previous` are summarise_categories() results. Returns the
    current categories (same order) with `change` ("new", "up", "down" or
    "same") and `change_amount` (absolute, in rupees) added.
    """
    previous_amounts = {c["name"]: c["amount"] for c in previous}
    compared = []
    for category in current:
        row = dict(category)
        if category["name"] not in previous_amounts:
            row["change"], row["change_amount"] = "new", category["amount"]
        else:
            difference = round(
                category["amount"] - previous_amounts[category["name"]], 2
            )
            if difference == 0:
                row["change"] = "same"
            else:
                row["change"] = "up" if difference > 0 else "down"
            row["change_amount"] = abs(difference)
        compared.append(row)
    return compared


def build_analytics_context(range_info, expenses, previous_expenses):
    """Return the template variables for analytics.html.

    `range_info` is the dict from resolve_analytics_range. `expenses` are the
    user's expenses in that range and `previous_expenses` those in the equally
    long period before it, both newest first (from get_expenses_by_user).
    """
    total = sum(expense["amount"] for expense in expenses)
    previous_total = sum(expense["amount"] for expense in previous_expenses)
    # sorted() is stable, so equal amounts keep their newest-first order.
    by_amount = sorted(expenses, key=lambda expense: expense["amount"], reverse=True)
    trend = build_monthly_trend(expenses, range_info["start"], range_info["end"])

    return {
        "range_info": range_info,
        "ranges": [
            {"key": key, "label": option["label"]}
            for key, option in ANALYTICS_RANGES.items()
        ],
        "stats": {
            "total_spent": total,
            "average_per_day": total / range_info["days"],
            "transaction_count": len(expenses),
            "largest": by_amount[0] if by_amount else None,
        },
        "comparison": compare_totals(total, previous_total, range_info["days"]),
        "trend": trend,
        "trend_max": max((month["amount"] for month in trend), default=0) or 1,
        "categories": compare_categories(
            summarise_categories(expenses), summarise_categories(previous_expenses)
        ),
        "largest": by_amount[:LARGEST_EXPENSES_LIMIT],
    }


# ------------------------------------------------------------------ #
# Template filters                                                    #
# ------------------------------------------------------------------ #


def format_inr(amount):
    """Format a number as rupees with Indian digit grouping: ₹1,23,456.00."""
    sign = "-" if amount < 0 else ""
    whole, paise = f"{abs(amount):.2f}".split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        groups.insert(0, head)
        whole = ",".join(groups) + "," + tail
    return f"{sign}₹{whole}.{paise}"


@app.template_filter("inr")
def inr_filter(amount):
    return format_inr(amount)


@app.template_filter("short_date")
def short_date_filter(iso_date):
    """Turn "2026-12-10" into "10 Dec 2026"."""
    return format_short_date(iso_date)


# ------------------------------------------------------------------ #
# Expense form helpers                                                #
# ------------------------------------------------------------------ #

MAX_EXPENSE_AMOUNT = 10000000  # rupees (1 crore)
MAX_DESCRIPTION_LENGTH = 200

# Plain ASCII digits with up to 2 decimals. Decimal and float alone are too
# lenient: they also accept "nan", "inf" and "1e5".
AMOUNT_PATTERN = re.compile(r"[0-9]+(\.[0-9]{1,2})?")

AMOUNT_FORMAT_ERROR = "Enter an amount such as 250 or 250.50."
AMOUNT_RANGE_ERROR = (
    "Amount must be more than ₹0 and at most "
    f"{format_inr(MAX_EXPENSE_AMOUNT).removesuffix('.00')}."
)
CATEGORY_ERROR = "Choose a category from the list."
EXPENSE_DATE_FORMAT_ERROR = "Enter the date as YYYY-MM-DD."
FUTURE_DATE_ERROR = "Date can't be in the future."
DESCRIPTION_LENGTH_ERROR = (
    f"Description must be {MAX_DESCRIPTION_LENGTH} characters or fewer."
)


def validate_expense_form(form, today=None):
    """Check a submitted expense form. Returns (expense, error).

    When valid, `expense` is a dict with amount, category, date (ISO string)
    and description (None if blank), and `error` is None. Otherwise `expense`
    is None and `error` is the message for the first problem found. A blank
    date means today.
    """
    today = today or date.today()
    raw_amount = form.get("amount", "").strip()
    category = form.get("category", "").strip()
    raw_date = form.get("date", "").strip()
    description = form.get("description", "").strip()

    if not AMOUNT_PATTERN.fullmatch(raw_amount):
        return None, AMOUNT_FORMAT_ERROR
    amount = Decimal(raw_amount)
    if not 0 < amount <= MAX_EXPENSE_AMOUNT:
        return None, AMOUNT_RANGE_ERROR
    if category not in CATEGORIES:
        return None, CATEGORY_ERROR
    expense_date = parse_iso_date(raw_date) if raw_date else today
    if expense_date is None:
        return None, EXPENSE_DATE_FORMAT_ERROR
    if expense_date > today:
        return None, FUTURE_DATE_ERROR
    if len(description) > MAX_DESCRIPTION_LENGTH:
        return None, DESCRIPTION_LENGTH_ERROR

    return {
        "amount": float(amount),
        "category": category,
        "date": expense_date.isoformat(),
        "description": description or None,
    }, None


def expense_to_form(expense):
    """Turn a stored expense dict into the values the expense form shows."""
    return {
        "amount": f"{expense['amount']:.2f}",
        "category": expense["category"],
        "date": expense["date"],
        "description": expense["description"] or "",
    }


# ------------------------------------------------------------------ #
# Routes                                                              #
# ------------------------------------------------------------------ #


@app.route("/")
def landing():
    return render_template("landing.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if session.get("user_id"):
        flash("You're already signed in — log out to create another account.", "info")
        return redirect(url_for("landing"))
    if request.method == "GET":
        return render_template("register.html")

    name = request.form.get("name", "").strip()
    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "").strip()

    error = None
    if not name or not email or not password:
        error = "All fields are required."
    elif "@" not in email or "." not in email.rsplit("@", 1)[1]:
        error = "Please enter a valid email address."
    elif len(password) < 8:
        error = "Password must be at least 8 characters."
    elif get_user_by_email(email) is not None:
        error = "An account with this email already exists."
    else:
        try:
            create_user(name, email, password)
        except ValueError as exc:
            error = str(exc)

    if error:
        return (
            render_template("register.html", error=error, name=name, email=email),
            400,
        )

    flash("Account created — please sign in.", "success")
    return redirect(url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("user_id"):
        flash("You're already signed in.", "info")
        return redirect(url_for("landing"))
    if request.method == "GET":
        return render_template("login.html")

    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "").strip()  # register() strips it too
    user = verify_user(email, password)
    if user is None:
        return (
            render_template(
                "login.html", error="Invalid email or password.", email=email
            ),
            401,
        )

    session.clear()  # avoid session fixation
    session["user_id"] = user["id"]
    session["user_name"] = user["name"]
    return redirect(url_for("profile"))


@app.route("/logout")
def logout():
    session.clear()
    flash("You've been signed out.", "success")
    return redirect(url_for("login"))


@app.route("/terms")
def terms():
    return render_template("terms.html")


@app.route("/privacy")
def privacy():
    return render_template("privacy.html")


@app.route("/profile")
def profile():
    if not session.get("user_id"):
        flash("Please sign in to view your profile.", "info")
        return redirect(url_for("login"))
    user = get_user_by_id(session["user_id"])
    if user is None:
        # The account behind this session no longer exists.
        session.clear()
        flash("Please sign in to view your profile.", "info")
        return redirect(url_for("login"))
    period, error = resolve_date_filter(request.args)
    expenses = get_expenses_by_user(user["id"], period["start"], period["end"])
    context = build_profile_context(user, expenses, period)
    return render_template("profile.html", **context, error=error), (
        400 if error else 200
    )


@app.route("/analytics")
def analytics():
    if not session.get("user_id"):
        flash("Please sign in to view analytics.", "info")
        return redirect(url_for("login"))
    user = get_user_by_id(session["user_id"])
    if user is None:
        # The account behind this session no longer exists.
        session.clear()
        flash("Please sign in to view analytics.", "info")
        return redirect(url_for("login"))

    range_info = resolve_analytics_range(request.args.get("range", ""))
    expenses = get_expenses_by_user(user["id"], range_info["start"], range_info["end"])
    previous_expenses = get_expenses_by_user(
        user["id"], range_info["previous_start"], range_info["previous_end"]
    )
    context = build_analytics_context(range_info, expenses, previous_expenses)
    return render_template("analytics.html", **context)


@app.route("/expenses/add", methods=["GET", "POST"])
def add_expense():
    if not session.get("user_id"):
        flash("Please sign in to add an expense.", "info")
        return redirect(url_for("login"))
    user = get_user_by_id(session["user_id"])
    if user is None:
        # The account behind this session no longer exists.
        session.clear()
        flash("Please sign in to add an expense.", "info")
        return redirect(url_for("login"))

    today = date.today()
    form = {"date": today.isoformat()}
    error = None
    if request.method == "POST":
        form = request.form
        expense, error = validate_expense_form(form, today)
        if expense is not None:
            create_expense(
                user["id"],
                expense["amount"],
                expense["category"],
                expense["date"],
                expense["description"],
            )
            flash("Expense added.", "success")
            # Show the day it was added to, so a backdated expense is in view.
            return redirect(url_for("profile", start=expense["date"]))

    return render_template(
        "add_expense.html",
        error=error,
        form=form,
        categories=CATEGORIES,
        today=today.isoformat(),
        max_amount=MAX_EXPENSE_AMOUNT,
        max_description=MAX_DESCRIPTION_LENGTH,
    ), (400 if error else 200)


@app.route("/expenses/<int:id>/edit", methods=["GET", "POST"])
def edit_expense(id):
    if not session.get("user_id"):
        flash("Please sign in to edit an expense.", "info")
        return redirect(url_for("login"))
    user = get_user_by_id(session["user_id"])
    if user is None:
        # The account behind this session no longer exists.
        session.clear()
        flash("Please sign in to edit an expense.", "info")
        return redirect(url_for("login"))

    # A missing expense and another user's expense look the same: 404.
    expense = get_expense_by_id(id, user["id"])
    if expense is None:
        abort(404)

    today = date.today()
    form = expense_to_form(expense)
    error = None
    if request.method == "POST":
        form = request.form
        new_values, error = validate_expense_form(form, today)
        if new_values is not None:
            updated = update_expense(
                id,
                user["id"],
                new_values["amount"],
                new_values["category"],
                new_values["date"],
                new_values["description"],
            )
            if not updated:
                abort(404)
            flash("Expense updated.", "success")
            # Show the day it now belongs to, so a changed date is in view.
            return redirect(url_for("profile", start=new_values["date"]))

    return render_template(
        "edit_expense.html",
        error=error,
        form=form,
        expense_id=id,
        categories=CATEGORIES,
        today=today.isoformat(),
        max_amount=MAX_EXPENSE_AMOUNT,
        max_description=MAX_DESCRIPTION_LENGTH,
    ), (400 if error else 200)


@app.route("/expenses/<int:id>/delete", methods=["GET", "POST"])
def delete_expense(id):
    if not session.get("user_id"):
        flash("Please sign in to delete an expense.", "info")
        return redirect(url_for("login"))
    user = get_user_by_id(session["user_id"])
    if user is None:
        # The account behind this session no longer exists.
        session.clear()
        flash("Please sign in to delete an expense.", "info")
        return redirect(url_for("login"))

    # A missing expense and another user's expense look the same: 404.
    expense = get_expense_by_id(id, user["id"])
    if expense is None:
        abort(404)

    # Go back to the view the user came from (e.g. last month). Without one,
    # show the day the expense was on.
    view_args = requested_view_args(request.args)
    return_url = url_for("profile", **(view_args or {"start": expense["date"]}))

    # Only a POST deletes. A GET just asks for confirmation, so a prefetch or
    # a link on another site can't remove anything.
    if request.method == "POST":
        if not remove_expense(id, user["id"]):
            abort(404)
        flash("Expense deleted.", "success")
        return redirect(return_url)

    return render_template(
        "delete_expense.html",
        expense=expense,
        expense_id=id,
        view_args=view_args,
        return_url=return_url,
    )


if __name__ == "__main__":
    app.run(debug=True, port=5001)
