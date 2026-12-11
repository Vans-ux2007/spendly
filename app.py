import os
from datetime import date

from flask import Flask, render_template, request, redirect, url_for, flash, session

from database.db import (
    get_db,
    init_db,
    seed_db,
    get_user_by_email,
    get_user_by_id,
    create_user,
    verify_user,
)

app = Flask(__name__)
# Signs the session cookie (sign-in and flash). The fallback is for local development only.
app.secret_key = os.environ.get("SECRET_KEY", "dev-only-insecure-key")

with app.app_context():
    init_db()
    seed_db()


# ------------------------------------------------------------------ #
# Sample data (Step 4 only; replaced by DB queries later)             #
# ------------------------------------------------------------------ #

SAMPLE_TRANSACTIONS = [
    {
        "date": "2026-12-10",
        "description": "Lunch with friends",
        "category": "Food",
        "amount": 240.00,
    },
    {
        "date": "2026-12-09",
        "description": "Gift wrap",
        "category": "Other",
        "amount": 100.00,
    },
    {
        "date": "2026-12-07",
        "description": "T-shirt",
        "category": "Shopping",
        "amount": 1299.00,
    },
    {
        "date": "2026-12-05",
        "description": "Movie tickets",
        "category": "Entertainment",
        "amount": 649.00,
    },
    {
        "date": "2026-12-04",
        "description": "Pharmacy",
        "category": "Health",
        "amount": 499.00,
    },
    {
        "date": "2026-12-03",
        "description": "Metro card recharge",
        "category": "Transport",
        "amount": 150.00,
    },
    {
        "date": "2026-12-02",
        "description": "Groceries",
        "category": "Food",
        "amount": 320.50,
    },
    {
        "date": "2026-12-01",
        "description": "Electricity bill",
        "category": "Bills",
        "amount": 1850.00,
    },
]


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


def build_profile_context(user, transactions=SAMPLE_TRANSACTIONS):
    """Return the template variables for profile.html.

    `user` is the signed-in users row; the transactions are still sample data.
    """
    categories = summarise_categories(transactions)
    return {
        "user": {
            "name": user["name"],
            "email": user["email"],
            # created_at is "YYYY-MM-DD HH:MM:SS"; keep just the date part.
            "member_since": (user["created_at"] or "")[:10],
            "initials": get_initials(user["name"]),
        },
        "stats": {
            "total_spent": sum(txn["amount"] for txn in transactions),
            "transaction_count": len(transactions),
            "top_category": categories[0]["name"] if categories else "—",
        },
        "transactions": transactions,
        "categories": categories,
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
    return date.fromisoformat(iso_date).strftime("%d %b %Y")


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
    return render_template("profile.html", **build_profile_context(user))


# ------------------------------------------------------------------ #
# Placeholder routes — students will implement these                  #
# ------------------------------------------------------------------ #


@app.route("/expenses/add")
def add_expense():
    return "Add expense — coming in Step 7"


@app.route("/expenses/<int:id>/edit")
def edit_expense(id):
    return "Edit expense — coming in Step 8"


@app.route("/expenses/<int:id>/delete")
def delete_expense(id):
    return "Delete expense — coming in Step 9"


if __name__ == "__main__":
    app.run(debug=True, port=5001)
