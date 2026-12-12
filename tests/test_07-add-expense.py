"""Tests for Step 7: add expense (GET/POST /expenses/add).

Written from .claude/specs/07-add-expense.md. Expected behaviour comes from the
spec, not from the implementation. Fixtures (app, client, user, logged_in_client,
add_expense) live in conftest.py.
"""

import html
import re
from collections import namedtuple
from datetime import date, timedelta
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

import database.db as db
from app import validate_expense_form

ADD_URL = "/expenses/add"
PROFILE_URL = "/profile"
CATEGORIES = db.CATEGORIES

# Messages copied from the spec ("Form behaviour" and "Routes").
AMOUNT_FORMAT_ERROR = "Enter an amount such as 250 or 250.50."
AMOUNT_RANGE_ERROR = "Amount must be more than ₹0 and at most ₹1,00,00,000."
CATEGORY_ERROR = "Choose a category from the list."
DATE_FORMAT_ERROR = "Enter the date as YYYY-MM-DD."
FUTURE_DATE_ERROR = "Date can't be in the future."
DESCRIPTION_ERROR = "Description must be 200 characters or fewer."
SIGN_IN_MESSAGE = "Please sign in to add an expense."
SUCCESS_MESSAGE = "Expense added."


# ------------------------------------------------------------------ #
# Helpers                                                             #
# ------------------------------------------------------------------ #


def today_iso():
    return date.today().isoformat()


def days_ago_iso(days):
    return (date.today() - timedelta(days=days)).isoformat()


def tomorrow_iso():
    return (date.today() + timedelta(days=1)).isoformat()


Element = namedtuple("Element", "tag attrs text")
VOID_TAGS = {"input", "br", "img", "link", "meta", "hr"}
CAPTURED_TAGS = {"a", "label", "option", "title", "button"}


class Page(HTMLParser):
    """Tiny HTML reader so tests can check inputs, links and text.

    It un-escapes entities, so "&#39;" is read back as an apostrophe.
    """

    def __init__(self, markup):
        super().__init__(convert_charrefs=True)
        self.inputs = []  # attribute dicts of every <input>
        self.forms = []  # {"attrs": ..., "alerts_before": n}
        self.selects = []  # {"attrs": ..., "options": [...]}
        self.elements = []  # finished a/label/option/title/button/role=* elements
        self.tokens = []  # every non-empty text node, in page order
        self._open = []
        self._select = None
        self.feed(markup)
        self.close()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "input":
            self.inputs.append(attrs)
        elif tag == "form":
            alerts_before = sum(
                1 for e in self.elements if e.attrs.get("role") == "alert"
            )
            self.forms.append({"attrs": attrs, "alerts_before": alerts_before})
        elif tag == "select":
            self._select = {"attrs": attrs, "options": []}
            self.selects.append(self._select)
        if tag in VOID_TAGS:
            return
        if tag in CAPTURED_TAGS or "role" in attrs:
            self._open.append({"tag": tag, "attrs": attrs, "text": []})

    def handle_endtag(self, tag):
        for index in range(len(self._open) - 1, -1, -1):
            if self._open[index]["tag"] == tag:
                entry = self._open.pop(index)
                text = " ".join("".join(entry["text"]).split())
                element = Element(tag, entry["attrs"], text)
                self.elements.append(element)
                if tag == "option" and self._select is not None:
                    self._select["options"].append(
                        {
                            "value": element.attrs.get("value", text),
                            "text": text,
                            "selected": "selected" in element.attrs,
                        }
                    )
                break
        if tag == "select":
            self._select = None

    def handle_data(self, data):
        if data.strip():
            self.tokens.append(data.strip())
        for entry in self._open:
            entry["text"].append(data)

    # --- queries ---

    def input(self, name):
        matches = [i for i in self.inputs if i.get("name") == name]
        assert (
            len(matches) == 1
        ), f"expected one <input name={name!r}>, got {len(matches)}"
        return matches[0]

    def select(self, name):
        matches = [s for s in self.selects if s["attrs"].get("name") == name]
        assert len(matches) == 1, f"expected one <select name={name!r}>"
        return matches[0]

    def anchors(self, path):
        """Anchors whose href (ignoring any query string) is `path`."""
        return [
            e
            for e in self.elements
            if e.tag == "a" and urlsplit(e.attrs.get("href", "")).path == path
        ]

    def with_role(self, role):
        return [e for e in self.elements if e.attrs.get("role") == role]

    def error_texts(self):
        """Text of every role=alert element styled as auth-error."""
        return [
            e.text
            for e in self.with_role("alert")
            if "auth-error" in e.attrs.get("class", "").split()
        ]

    def add_form(self):
        forms = [f for f in self.forms if f["attrs"].get("action") == ADD_URL]
        assert len(forms) == 1, "expected exactly one form posting to /expenses/add"
        return forms[0]

    def value_after(self, label):
        """The text node right after `label` (used for the profile stat tiles)."""
        return self.tokens[self.tokens.index(label) + 1]


def read(response):
    return Page(response.get_data(as_text=True))


def valid_form(**overrides):
    """A valid form body. A value of None removes the field; callables are called."""
    data = {
        "amount": "250.50",
        "category": "Food",
        "date": today_iso(),
        "description": "Lunch",
    }
    data.update(overrides)
    resolved = {k: (v() if callable(v) else v) for k, v in data.items()}
    return {k: v for k, v in resolved.items() if v is not None}


def submit(client, follow_redirects=False, **overrides):
    return client.post(
        ADD_URL, data=valid_form(**overrides), follow_redirects=follow_redirects
    )


def fetch_expenses(user_id=None):
    conn = db.get_db()
    try:
        if user_id is None:
            rows = conn.execute("SELECT * FROM expenses ORDER BY id").fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM expenses WHERE user_id = ? ORDER BY id", (user_id,)
            ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def flashes(client):
    """The flash messages waiting in the session, as (category, message) pairs."""
    with client.session_transaction() as sess:
        return [tuple(item) for item in sess.get("_flashes", [])]


def assert_location(response, path, **query):
    location = urlsplit(response.headers["Location"])
    assert location.path == path
    assert parse_qs(location.query) == {k: [v] for k, v in query.items()}


def selected_values(select):
    return [o["value"] for o in select["options"] if o["selected"]]


@pytest.fixture
def second_user(app):
    user_id = db.create_user("Other User", "other@example.com", "password123")
    return {"id": user_id, "name": "Other User", "email": "other@example.com"}


@pytest.fixture
def other_client(app, second_user):
    """A separate test client signed in as the second user."""
    other = app.test_client()
    with other.session_transaction() as sess:
        sess["user_id"] = second_user["id"]
        sess["user_name"] = second_user["name"]
    return other


# ------------------------------------------------------------------ #
# GET: the empty form                                                 #
# ------------------------------------------------------------------ #


def test_get_form_renders_page_with_title_and_post_form(logged_in_client):
    """Routes: GET renders the form. Templates: title and form method/action."""
    response = logged_in_client.get(ADD_URL)
    page = read(response)

    assert response.status_code == 200
    assert [e.text for e in page.elements if e.tag == "title"] == [
        "Add expense · Spendly"
    ]
    assert page.add_form()["attrs"]["method"].upper() == "POST"
    assert page.error_texts() == []


def test_get_form_defaults(logged_in_client):
    """Fields table: date defaults to today, amount and description empty, no category chosen."""
    page = read(logged_in_client.get(ADD_URL))

    assert page.input("date")["value"] == today_iso()
    assert (page.input("amount").get("value") or "") == ""
    assert (page.input("description").get("value") or "") == ""
    assert [s for s in selected_values(page.select("category")) if s] == []


def test_get_form_category_dropdown_lists_every_category(logged_in_client):
    """Done: an empty 'Choose a category' option, then all 7 categories in order."""
    options = read(logged_in_client.get(ADD_URL)).select("category")["options"]

    assert len(CATEGORIES) == 7
    assert options[0]["value"] == ""
    assert options[0]["text"] == "Choose a category"
    assert [o["value"] for o in options[1:]] == CATEGORIES


@pytest.mark.parametrize(
    "name, expected_attrs",
    [
        pytest.param(
            "amount",
            {
                "type": "number",
                "id": "amount",
                "step": "0.01",
                "min": "0.01",
                "max": "10000000",
                "inputmode": "decimal",
            },
            id="amount",
        ),
        pytest.param("date", {"type": "date", "id": "date", "max": "TODAY"}, id="date"),
        pytest.param(
            "description",
            {"type": "text", "id": "description", "maxlength": "200"},
            id="description",
        ),
    ],
)
def test_get_form_input_attributes(logged_in_client, name, expected_attrs):
    """Templates: each input carries the browser-side limits from the spec."""
    attrs = read(logged_in_client.get(ADD_URL)).input(name)

    for key, expected in expected_attrs.items():
        expected = today_iso() if expected == "TODAY" else expected
        assert attrs.get(key) == expected, key


def test_get_form_required_flags(logged_in_client):
    """Templates: amount and category are required, date is not (it can be blank)."""
    page = read(logged_in_client.get(ADD_URL))

    assert "required" in page.input("amount")
    assert "required" in page.select("category")["attrs"]
    assert "required" not in page.input("date")


def test_get_form_every_field_has_a_label(logged_in_client):
    """Accessibility: a <label for=...> per field, with the spec's label text."""
    page = read(logged_in_client.get(ADD_URL))
    labels = {e.attrs.get("for"): e.text for e in page.elements if e.tag == "label"}

    assert labels["amount"] == "Amount (₹)"
    assert labels["date"] == "Date (defaults to today)"
    assert labels["description"] == "Description (optional)"
    assert "category" in labels
    assert page.select("category")["attrs"]["id"] == "category"


def test_get_form_has_submit_button_and_cancel_link(logged_in_client):
    """Templates: an 'Add expense' submit button and a Cancel link to the profile page."""
    page = read(logged_in_client.get(ADD_URL))

    button_texts = [e.text for e in page.elements if e.tag == "button"]
    submit_inputs = [i.get("value") for i in page.inputs if i.get("type") == "submit"]
    assert "Add expense" in button_texts + submit_inputs
    assert [a.text for a in page.anchors(PROFILE_URL)].count("Cancel") == 1


# ------------------------------------------------------------------ #
# Auth guards                                                         #
# ------------------------------------------------------------------ #


@pytest.mark.parametrize("method", ["get", "post"])
def test_signed_out_is_redirected_to_login_with_flash(client, method):
    """Routes: signed out GET and POST redirect to login with an info flash."""
    data = valid_form() if method == "post" else None
    response = client.open(ADD_URL, method=method.upper(), data=data)

    assert response.status_code == 302
    assert_location(response, "/login")
    assert ("info", SIGN_IN_MESSAGE) in flashes(client)


def test_signed_out_post_saves_nothing(client, user):
    """Routes: a signed-out POST saves nothing."""
    client.post(ADD_URL, data=valid_form())

    assert fetch_expenses() == []


def test_signed_out_login_page_shows_the_message(client):
    """Done: the redirect lands on /login showing the sign-in message."""
    response = client.get(ADD_URL, follow_redirects=True)

    assert response.status_code == 200
    assert SIGN_IN_MESSAGE in html.unescape(response.get_data(as_text=True))


@pytest.mark.parametrize("method", ["get", "post"])
def test_session_for_deleted_account_is_cleared_and_redirected(
    logged_in_client, user, method
):
    """Routes: if the session's user no longer exists, clear it, flash, redirect."""
    conn = db.get_db()
    try:
        conn.execute("DELETE FROM users WHERE id = ?", (user["id"],))
        conn.commit()
    finally:
        conn.close()

    data = valid_form() if method == "post" else None
    response = logged_in_client.open(ADD_URL, method=method.upper(), data=data)

    assert response.status_code == 302
    assert_location(response, "/login")
    assert ("info", SIGN_IN_MESSAGE) in flashes(logged_in_client)
    with logged_in_client.session_transaction() as sess:
        assert "user_id" not in sess
    assert fetch_expenses() == []


# ------------------------------------------------------------------ #
# POST: success                                                       #
# ------------------------------------------------------------------ #


def test_success_redirects_to_profile_for_the_expense_date(logged_in_client):
    """On success: 302 to url_for('profile', start=<expense date>)."""
    response = submit(logged_in_client)

    assert response.status_code == 302
    assert_location(response, PROFILE_URL, start=today_iso())


def test_success_saves_exactly_one_row_for_the_signed_in_user(logged_in_client, user):
    """On success: one row with the submitted values, owned by the signed-in user."""
    submit(logged_in_client)

    rows = fetch_expenses()
    assert len(rows) == 1
    row = rows[0]
    assert row["user_id"] == user["id"]
    assert row["amount"] == pytest.approx(250.50)
    assert row["category"] == "Food"
    assert row["date"] == today_iso()
    assert row["description"] == "Lunch"


def test_success_flashes_expense_added_as_success(logged_in_client):
    """On success: flash 'Expense added.' with category success."""
    submit(logged_in_client)

    assert ("success", SUCCESS_MESSAGE) in flashes(logged_in_client)


def test_profile_after_add_lists_expense_and_shows_message_once(logged_in_client):
    """Done: message shown once in a role=status auth-success box; expense listed as ₹250.50."""
    first = read(submit(logged_in_client, follow_redirects=True))

    statuses = [
        e
        for e in first.with_role("status")
        if "auth-success" in e.attrs.get("class", "").split()
    ]
    assert [e.text for e in statuses] == [SUCCESS_MESSAGE]
    assert "Lunch" in first.tokens
    assert "₹250.50" in first.tokens

    # Refreshing the profile page repeats neither the message nor the expense.
    refresh = logged_in_client.get(PROFILE_URL, query_string={"start": today_iso()})
    assert SUCCESS_MESSAGE not in html.unescape(refresh.get_data(as_text=True))
    assert len(fetch_expenses()) == 1


def test_profile_totals_count_and_breakdown_include_new_expense(
    logged_in_client, user, add_expense
):
    """Done: total, transaction count and category breakdown include the new expense."""
    add_expense(user["id"], 100.0, "Transport", today_iso(), "Bus")

    page = read(submit(logged_in_client, follow_redirects=True))

    assert page.value_after("Total spent") == "₹350.50"
    assert page.value_after("Transactions") == "2"
    assert page.value_after("Top category") == "Food"
    assert "Transport" in page.tokens
    # The Food amount appears in the table and again in the category breakdown.
    assert page.tokens.count("₹250.50") >= 2


@pytest.mark.parametrize("days_back", [1, 3, 45, 400])
def test_backdated_expense_is_saved_and_in_view_on_the_redirect_page(
    logged_in_client, days_back
):
    """Done: a backdated expense redirects to that day's profile page and is listed."""
    day = days_ago_iso(days_back)

    response = submit(logged_in_client, date=day, description="Backdated")
    assert response.status_code == 302
    assert_location(response, PROFILE_URL, start=day)
    assert fetch_expenses()[0]["date"] == day

    page = read(logged_in_client.get(response.headers["Location"]))
    assert "Backdated" in page.tokens
    assert "₹250.50" in page.tokens


def test_leap_day_is_a_real_date(logged_in_client):
    """Validation 4: 2024-02-29 is a real date, so it is accepted."""
    response = submit(logged_in_client, date="2024-02-29")

    assert response.status_code == 302
    assert fetch_expenses()[0]["date"] == "2024-02-29"


@pytest.mark.parametrize(
    "blank_date", ["", "   ", None], ids=["empty", "spaces", "omitted"]
)
def test_blank_date_saves_today(logged_in_client, blank_date):
    """A blank date saves the expense with today's date."""
    response = submit(logged_in_client, date=blank_date)

    assert response.status_code == 302
    assert_location(response, PROFILE_URL, start=today_iso())
    assert [row["date"] for row in fetch_expenses()] == [today_iso()]


@pytest.mark.parametrize("blank", ["", "   ", None], ids=["empty", "spaces", "omitted"])
def test_blank_description_is_stored_as_null_and_shown_as_dash(logged_in_client, blank):
    """An empty description is stored as NULL; the profile table shows it as a dash."""
    response = submit(logged_in_client, description=blank, follow_redirects=True)

    rows = fetch_expenses()
    assert len(rows) == 1
    assert rows[0]["description"] is None
    assert "—" in read(response).tokens


def test_values_are_stripped_before_saving(logged_in_client):
    """Form behaviour: all values are stripped of surrounding whitespace."""
    response = submit(
        logged_in_client,
        amount="  250.50  ",
        category=" Food ",
        date=lambda: f"  {today_iso()}  ",
        description="  Lunch  ",
    )

    assert response.status_code == 302
    row = fetch_expenses()[0]
    assert row["amount"] == pytest.approx(250.50)
    assert row["category"] == "Food"
    assert row["date"] == today_iso()
    assert row["description"] == "Lunch"


@pytest.mark.parametrize(
    "amount",
    [
        "0.01",
        "1",
        "99.99",
        "250",
        "250.5",
        "250.50",
        "9999999.99",
        "10000000",
        "10000000.00",
    ],
)
def test_valid_amounts_including_both_limits_are_accepted(logged_in_client, amount):
    """Amount rule: more than 0 up to 1 crore, 1 or 2 decimals; the limits themselves are fine."""
    response = submit(logged_in_client, amount=amount)

    assert response.status_code == 302
    assert fetch_expenses()[0]["amount"] == pytest.approx(float(amount))


@pytest.mark.parametrize("category", CATEGORIES)
def test_every_listed_category_is_accepted(logged_in_client, category):
    """Category rule: any item of CATEGORIES is accepted."""
    response = submit(logged_in_client, category=category)

    assert response.status_code == 302
    assert fetch_expenses()[0]["category"] == category


def test_todays_date_is_accepted(logged_in_client):
    """Date rule: today is the latest allowed date."""
    response = submit(logged_in_client, date=today_iso)

    assert response.status_code == 302
    assert fetch_expenses()[0]["date"] == today_iso()


@pytest.mark.parametrize("char", ["a", "₹"], ids=["ascii", "multibyte"])
def test_200_character_description_is_accepted(logged_in_client, char):
    """Description rule: 200 characters (not bytes) is the limit and is accepted."""
    description = char * 200
    response = submit(logged_in_client, description=description)

    assert response.status_code == 302
    assert fetch_expenses()[0]["description"] == description


def test_description_limit_applies_after_stripping(logged_in_client):
    """Values are stripped before validation, so 200 characters plus padding is accepted."""
    response = submit(logged_in_client, description="  " + "a" * 200 + "  ")

    assert response.status_code == 302
    assert fetch_expenses()[0]["description"] == "a" * 200


# ------------------------------------------------------------------ #
# POST: validation errors                                             #
# ------------------------------------------------------------------ #


def _cases(field, values, message):
    return [
        pytest.param(
            {field: value},
            message,
            # Callables (tomorrow_iso) get a stable id instead of a memory address.
            id=f"{field}={value.__name__ if callable(value) else str(value)[:25]!r}",
        )
        for value in values
    ]


INVALID_CASES = (
    _cases(
        "amount",
        [
            None,
            "",
            "abc",
            "-5",
            "1e5",
            "nan",
            "NaN",
            "inf",
            "Infinity",
            "1,000",
            "10.555",
            "+5",
            "0x10",
            "1_000",
            "1 000",
            "١٢٣",
        ],
        AMOUNT_FORMAT_ERROR,
    )
    + _cases(
        "amount",
        ["0", "0.0", "0.00", "10000000.01", "10000001", "99999999999999"],
        AMOUNT_RANGE_ERROR,
    )
    + _cases("category", [None, "", "food", "FOOD", "Travel"], CATEGORY_ERROR)
    + _cases(
        "date",
        [
            "abc",
            "2026-02-30",
            "2023-02-29",
            "2026-13-01",
            "20261201",
            "2026-1-5",
            "2026/12/01",
            "12-12-2026",
        ],
        DATE_FORMAT_ERROR,
    )
    + _cases("date", [tomorrow_iso, "9999-12-31"], FUTURE_DATE_ERROR)
    + [
        pytest.param(
            {"description": "x" * 201}, DESCRIPTION_ERROR, id="description=201 chars"
        ),
        pytest.param(
            {"description": "₹" * 201},
            DESCRIPTION_ERROR,
            id="description=201 multibyte",
        ),
    ]
)


@pytest.mark.parametrize("overrides, message", INVALID_CASES)
def test_invalid_input_gives_400_exact_message_and_saves_nothing(
    logged_in_client, overrides, message
):
    """Every validation error: status 400, exact message above the form, no row, no flash."""
    response = submit(logged_in_client, **overrides)
    page = read(response)

    assert response.status_code == 400
    assert page.error_texts() == [message]
    assert page.add_form()["alerts_before"] == 1  # the error sits above the form
    assert fetch_expenses() == []
    assert ("success", SUCCESS_MESSAGE) not in flashes(logged_in_client)


@pytest.mark.parametrize("overrides, message", INVALID_CASES)
def test_invalid_input_keeps_the_submitted_values(logged_in_client, overrides, message):
    """On error: every submitted value is kept, except a category not in the list."""
    base = {
        "amount": "250.50",
        "category": "Health",
        "date": days_ago_iso(1),
        "description": "Keep me",
    }
    base.update(overrides)
    submitted = {k: (v() if callable(v) else v) for k, v in base.items()}
    response = logged_in_client.post(
        ADD_URL, data={k: v for k, v in submitted.items() if v is not None}
    )
    page = read(response)

    assert response.status_code == 400
    assert (page.input("amount").get("value") or "") == (submitted["amount"] or "")
    assert (page.input("date").get("value") or "") == (submitted["date"] or "")
    assert (page.input("description").get("value") or "") == (
        submitted["description"] or ""
    )
    chosen = selected_values(page.select("category"))
    if submitted["category"] in CATEGORIES:
        assert chosen == [submitted["category"]]
    else:
        # The dropdown has no such option, so it goes back to "Choose a category".
        assert [value for value in chosen if value] == []


def test_whitespace_only_amount_is_a_format_error(logged_in_client):
    """Validation 1: after stripping, a whitespace-only amount counts as missing."""
    response = submit(logged_in_client, amount="   ")

    assert response.status_code == 400
    assert read(response).error_texts() == [AMOUNT_FORMAT_ERROR]
    assert fetch_expenses() == []


@pytest.mark.parametrize(
    "overrides, message",
    [
        pytest.param(
            {
                "amount": "abc",
                "category": "Nope",
                "date": "abc",
                "description": "x" * 201,
            },
            AMOUNT_FORMAT_ERROR,
            id="everything-wrong-amount-format-first",
        ),
        pytest.param(
            {"amount": None, "category": None},
            AMOUNT_FORMAT_ERROR,
            id="missing-amount-before-missing-category",
        ),
        pytest.param(
            {"amount": "1e5", "category": ""},
            AMOUNT_FORMAT_ERROR,
            id="amount-format-before-category",
        ),
        pytest.param(
            {
                "amount": "0",
                "category": "Nope",
                "date": "abc",
                "description": "x" * 201,
            },
            AMOUNT_RANGE_ERROR,
            id="amount-range-before-category",
        ),
        pytest.param(
            {"amount": "10000000.01", "category": ""},
            AMOUNT_RANGE_ERROR,
            id="amount-too-big-before-category",
        ),
        pytest.param(
            {"category": "Nope", "date": "abc", "description": "x" * 201},
            CATEGORY_ERROR,
            id="category-before-date",
        ),
        pytest.param(
            {"date": "abc", "description": "x" * 201},
            DATE_FORMAT_ERROR,
            id="date-format-before-description",
        ),
        pytest.param(
            {"date": tomorrow_iso, "description": "x" * 201},
            FUTURE_DATE_ERROR,
            id="future-date-before-description",
        ),
        pytest.param(
            {"description": "x" * 201}, DESCRIPTION_ERROR, id="description-last"
        ),
    ],
)
def test_validation_order_first_failure_wins(logged_in_client, overrides, message):
    """Validation order: amount format, amount range, category, date format, future, description."""
    response = submit(logged_in_client, **overrides)

    assert response.status_code == 400
    assert read(response).error_texts() == [message]
    assert fetch_expenses() == []


# ------------------------------------------------------------------ #
# Ownership and isolation                                             #
# ------------------------------------------------------------------ #


def test_user_id_in_the_form_is_ignored(logged_in_client, user, second_user):
    """Rules: the owner comes from the session; a user_id form field is ignored."""
    response = logged_in_client.post(
        ADD_URL, data={**valid_form(), "user_id": str(second_user["id"])}
    )

    assert response.status_code == 302
    assert [row["user_id"] for row in fetch_expenses()] == [user["id"]]
    assert fetch_expenses(second_user["id"]) == []


def test_other_users_profile_never_shows_the_new_expense(
    logged_in_client, other_client, second_user
):
    """Done: another user's profile page never shows the new expense."""
    submit(logged_in_client, description="Private lunch", date=today_iso())

    other_page = read(
        other_client.get(PROFILE_URL, query_string={"start": today_iso()})
    )

    assert "Private lunch" not in other_page.tokens
    assert "₹250.50" not in other_page.tokens
    assert other_page.value_after("Transactions") == "0"
    assert fetch_expenses(second_user["id"]) == []


def test_each_user_saves_to_their_own_account(
    logged_in_client, other_client, user, second_user
):
    """Isolation: two users adding expenses each own only their own row."""
    submit(logged_in_client, description="Mine")
    other_client.post(ADD_URL, data=valid_form(description="Theirs"))

    assert [r["description"] for r in fetch_expenses(user["id"])] == ["Mine"]
    assert [r["description"] for r in fetch_expenses(second_user["id"])] == ["Theirs"]


# ------------------------------------------------------------------ #
# Security: escaping and SQL-looking text                             #
# ------------------------------------------------------------------ #

SCRIPT = "<script>alert(1)</script>"


def test_html_in_description_is_escaped_on_the_profile_page(logged_in_client):
    """Done: <script>alert(1)</script> appears as plain text, not as markup."""
    response = submit(logged_in_client, description=SCRIPT, follow_redirects=True)
    body = response.get_data(as_text=True)

    assert SCRIPT not in body
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in body
    assert SCRIPT in read(response).tokens  # as readable text
    assert fetch_expenses()[0]["description"] == SCRIPT


@pytest.mark.parametrize(
    "description",
    [
        SCRIPT,
        '"><script>alert(1)</script>',
        '" onfocus="alert(1)',
        "' onfocus='alert(1)",
    ],
    ids=["script", "quote-then-script", "double-quote-attr", "single-quote-attr"],
)
def test_html_in_description_is_escaped_when_the_form_is_redisplayed(
    logged_in_client, description
):
    """Escaping: kept values on a 400 re-render can't break out of the input."""
    response = submit(logged_in_client, amount="abc", description=description)
    page = read(response)

    assert response.status_code == 400
    assert "<script>alert(1)</script>" not in response.get_data(as_text=True)
    assert page.input("description")["value"] == description
    assert "onfocus" not in page.input("description")


def test_sql_looking_description_is_saved_as_ordinary_text(logged_in_client):
    """Done: '); DROP TABLE expenses; -- is stored verbatim and the table survives."""
    text = "'); DROP TABLE expenses; --"
    response = submit(logged_in_client, description=text, follow_redirects=True)

    rows = fetch_expenses()  # would raise if the table had been dropped
    assert [row["description"] for row in rows] == [text]
    assert text in read(response).tokens


@pytest.mark.parametrize(
    "overrides, message",
    [
        ({"category": "Food'; DROP TABLE expenses; --"}, CATEGORY_ERROR),
        ({"category": "Food' OR '1'='1"}, CATEGORY_ERROR),
        ({"amount": "1; DROP TABLE expenses"}, AMOUNT_FORMAT_ERROR),
        ({"date": "2026-01-01'; DROP TABLE expenses; --"}, DATE_FORMAT_ERROR),
    ],
)
def test_sql_looking_values_in_other_fields_are_rejected_by_validation(
    logged_in_client, overrides, message
):
    """SQL-looking text in a validated field is a normal validation error."""
    response = submit(logged_in_client, **overrides)

    assert response.status_code == 400
    assert read(response).error_texts() == [message]
    assert fetch_expenses() == []


def test_app_py_contains_no_sql():
    """Rules: no DB logic in the route. `grep -nE "SELECT|INSERT" app.py` finds nothing."""
    source = (Path(__file__).resolve().parent.parent / "app.py").read_text(
        encoding="utf-8"
    )
    matches = [
        f"{number}: {line}"
        for number, line in enumerate(source.splitlines(), start=1)
        if re.search(r"SELECT|INSERT", line)
    ]

    assert matches == []


# ------------------------------------------------------------------ #
# Profile page: add-expense link                                      #
# ------------------------------------------------------------------ #


def test_profile_with_transactions_has_exactly_one_add_link(
    logged_in_client, user, add_expense
):
    """Templates: with transactions, one 'Add expense' link in the panel heading."""
    add_expense(user["id"], 80.0, "Food", today_iso(), "Tea")

    links = read(logged_in_client.get(PROFILE_URL)).anchors(ADD_URL)

    assert len(links) == 1
    assert links[0].text == "Add expense"


def test_profile_without_transactions_has_exactly_one_add_link(logged_in_client):
    """Templates: with no transactions, only the empty state's 'Add an expense' link."""
    links = read(logged_in_client.get(PROFILE_URL)).anchors(ADD_URL)

    assert len(links) == 1
    assert links[0].text == "Add an expense"


def test_profile_add_link_opens_the_form(logged_in_client):
    """Done: the add-expense link on the profile page opens the form."""
    link = read(logged_in_client.get(PROFILE_URL)).anchors(ADD_URL)[0]

    response = logged_in_client.get(link.attrs["href"])

    assert response.status_code == 200
    assert read(response).add_form() is not None


def test_cancel_link_returns_to_the_profile_page(logged_in_client):
    """Done: 'Cancel' on the form goes back to the profile page."""
    cancel = [
        a
        for a in read(logged_in_client.get(ADD_URL)).anchors(PROFILE_URL)
        if a.text == "Cancel"
    ]
    assert len(cancel) == 1

    response = logged_in_client.get(cancel[0].attrs["href"])

    assert response.status_code == 200
    assert urlsplit(cancel[0].attrs["href"]).path == PROFILE_URL


# ------------------------------------------------------------------ #
# Helpers named in the spec                                           #
# ------------------------------------------------------------------ #


def test_create_expense_inserts_a_row_and_returns_its_id(user):
    """db.create_expense(): inserts one row, returns the new id; description defaults to NULL."""
    first_id = db.create_expense(user["id"], 12.5, "Bills", "2026-01-02", "Water")
    second_id = db.create_expense(user["id"], 3, "Food", "2026-01-03")

    rows = {row["id"]: row for row in fetch_expenses()}
    assert first_id != second_id
    assert rows[first_id]["user_id"] == user["id"]
    assert rows[first_id]["amount"] == pytest.approx(12.5)
    assert rows[first_id]["category"] == "Bills"
    assert rows[first_id]["date"] == "2026-01-02"
    assert rows[first_id]["description"] == "Water"
    assert rows[second_id]["description"] is None


FIXED_TODAY = date(2026, 1, 15)


def test_validate_expense_form_success_returns_a_clean_dict():
    """validate_expense_form(): (expense dict, None) with float amount and ISO date."""
    form = {
        "amount": " 250.50 ",
        "category": "Food",
        "date": "2026-01-10",
        "description": " Lunch ",
    }

    expense, error = validate_expense_form(form, today=FIXED_TODAY)

    assert error is None
    assert expense == {
        "amount": 250.5,
        "category": "Food",
        "date": "2026-01-10",
        "description": "Lunch",
    }
    assert isinstance(expense["amount"], float)


def test_validate_expense_form_failure_returns_none_and_message():
    """validate_expense_form(): on failure (None, message)."""
    expense, error = validate_expense_form(
        {"amount": "abc", "category": "Food"}, today=FIXED_TODAY
    )

    assert expense is None
    assert error == AMOUNT_FORMAT_ERROR


@pytest.mark.parametrize(
    "raw_date, expected_date, expected_error",
    [
        ("2026-01-15", "2026-01-15", None),
        ("2026-01-14", "2026-01-14", None),
        ("", "2026-01-15", None),
        ("2026-01-16", None, FUTURE_DATE_ERROR),
    ],
    ids=["the-passed-today", "yesterday", "blank-means-passed-today", "tomorrow"],
)
def test_validate_expense_form_uses_the_today_it_is_given(
    raw_date, expected_date, expected_error
):
    """validate_expense_form(form, today): 'today' is injectable, as in resolve_date_filter()."""
    form = {"amount": "10", "category": "Food", "date": raw_date, "description": ""}

    expense, error = validate_expense_form(form, today=FIXED_TODAY)

    assert error == expected_error
    assert (expense["date"] if expense else None) == expected_date
    if expense:
        assert expense["description"] is None
