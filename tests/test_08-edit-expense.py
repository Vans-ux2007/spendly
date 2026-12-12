"""Tests for Step 8: edit expense (GET/POST /expenses/<id>/edit).

Written from .claude/specs/08-edit-expense.md (and 07-add-expense.md for the
shared validation rules). Expected behaviour comes from the specs, not from the
implementation. Fixtures (app, client, user, logged_in_client, add_expense) live
in conftest.py.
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

ADD_URL = "/expenses/add"
PROFILE_URL = "/profile"
CATEGORIES = db.CATEGORIES

# Messages copied from the specs (07 "Form behaviour", 08 "Routes" and "Form behaviour").
AMOUNT_FORMAT_ERROR = "Enter an amount such as 250 or 250.50."
AMOUNT_RANGE_ERROR = "Amount must be more than ₹0 and at most ₹1,00,00,000."
CATEGORY_ERROR = "Choose a category from the list."
DATE_FORMAT_ERROR = "Enter the date as YYYY-MM-DD."
FUTURE_DATE_ERROR = "Date can't be in the future."
DESCRIPTION_ERROR = "Description must be 200 characters or fewer."
SIGN_IN_MESSAGE = "Please sign in to edit an expense."
SUCCESS_MESSAGE = "Expense updated."

ORIGINAL_CREATED_AT = "2020-01-02 03:04:05"


# ------------------------------------------------------------------ #
# Helpers                                                             #
# ------------------------------------------------------------------ #


def today_iso():
    return date.today().isoformat()


def days_ago_iso(days):
    return (date.today() - timedelta(days=days)).isoformat()


def tomorrow_iso():
    return (date.today() + timedelta(days=1)).isoformat()


def edit_url(expense_id):
    return f"/expenses/{expense_id}/edit"


Element = namedtuple("Element", "tag attrs text")
VOID_TAGS = {"input", "br", "img", "link", "meta", "hr"}
CAPTURED_TAGS = {"a", "label", "option", "title", "button", "h1"}


class Page(HTMLParser):
    """Tiny HTML reader so tests can check inputs, links and text.

    It un-escapes entities, so "&#39;" is read back as an apostrophe.
    """

    def __init__(self, markup):
        super().__init__(convert_charrefs=True)
        self.inputs = []  # attribute dicts of every <input>
        self.forms = []  # {"attrs": ..., "alerts_before": n}
        self.selects = []  # {"attrs": ..., "options": [...]}
        self.elements = []  # finished captured elements and role=* elements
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

    def anchors_matching(self, pattern):
        return [
            e
            for e in self.elements
            if e.tag == "a"
            and re.fullmatch(pattern, urlsplit(e.attrs.get("href", "")).path)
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

    def success_texts(self):
        return [
            e.text
            for e in self.with_role("status")
            if "auth-success" in e.attrs.get("class", "").split()
        ]

    def form_for(self, action):
        forms = [f for f in self.forms if f["attrs"].get("action") == action]
        assert len(forms) == 1, f"expected exactly one form posting to {action}"
        return forms[0]

    def value_after(self, label):
        """The text node right after `label` (used for the profile stat tiles)."""
        return self.tokens[self.tokens.index(label) + 1]


def read(response):
    return Page(response.get_data(as_text=True))


def valid_form(**overrides):
    """A valid edit form body. A value of None removes the field; callables are called.

    The defaults change the amount, category and description but keep the
    stored date, so the redirect goes back to the expense's own day.
    """
    data = {
        "amount": "300",
        "category": "Transport",
        "date": lambda: days_ago_iso(2),
        "description": "Bus ride",
    }
    data.update(overrides)
    resolved = {k: (v() if callable(v) else v) for k, v in data.items()}
    return {k: v for k, v in resolved.items() if v is not None}


def submit(client, expense_id, follow_redirects=False, extra=None, **overrides):
    data = valid_form(**overrides)
    data.update(extra or {})
    return client.post(
        edit_url(expense_id), data=data, follow_redirects=follow_redirects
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


def fetch_expense(expense_id):
    rows = [row for row in fetch_expenses() if row["id"] == expense_id]
    assert len(rows) == 1, f"expense {expense_id} not found"
    return rows[0]


def set_created_at(expense_id, value=ORIGINAL_CREATED_AT):
    conn = db.get_db()
    try:
        conn.execute(
            "UPDATE expenses SET created_at = ? WHERE id = ?", (value, expense_id)
        )
        conn.commit()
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
def expense(user, add_expense):
    """The signed-in user's expense that the tests edit.

    Amount 250.0, Food, two days ago, "Lunch", with a fixed old created_at so a
    test can see whether it was touched.
    """
    expense_id = add_expense(user["id"], 250.0, "Food", days_ago_iso(2), "Lunch")
    set_created_at(expense_id)
    return {
        "id": expense_id,
        "amount": 250.0,
        "category": "Food",
        "date": days_ago_iso(2),
        "description": "Lunch",
    }


@pytest.fixture
def second_user(app):
    user_id = db.create_user("Other User", "other@example.com", "password123")
    return {"id": user_id, "name": "Other User", "email": "other@example.com"}


@pytest.fixture
def other_expense(second_user, add_expense):
    """An expense owned by the second user."""
    expense_id = add_expense(
        second_user["id"], 999.0, "Shopping", days_ago_iso(1), "Secret shoes"
    )
    set_created_at(expense_id)
    return {"id": expense_id, "user_id": second_user["id"]}


# ------------------------------------------------------------------ #
# GET: the pre-filled form                                            #
# ------------------------------------------------------------------ #


def test_get_form_renders_page_with_title_heading_and_post_form(
    logged_in_client, expense
):
    """Templates: title, heading, subtitle, and a POST form to the edit URL."""
    response = logged_in_client.get(edit_url(expense["id"]))
    page = read(response)

    assert response.status_code == 200
    assert [e.text for e in page.elements if e.tag == "title"] == [
        "Edit expense · Spendly"
    ]
    assert [e.text for e in page.elements if e.tag == "h1"] == ["Edit expense"]
    assert "Update what you spent and when" in page.tokens
    form = page.form_for(edit_url(expense["id"]))
    assert form["attrs"]["method"].upper() == "POST"
    assert page.error_texts() == []


def test_get_form_is_prefilled_with_the_saved_values(logged_in_client, expense):
    """Pre-fill: amount with two decimals, selected category, ISO date, description."""
    page = read(logged_in_client.get(edit_url(expense["id"])))

    assert page.input("amount")["value"] == "250.00"
    assert page.input("date")["value"] == expense["date"]
    assert page.input("description")["value"] == "Lunch"
    assert selected_values(page.select("category")) == ["Food"]


@pytest.mark.parametrize(
    "stored, shown",
    [
        (250.0, "250.00"),
        (250.5, "250.50"),
        (0.01, "0.01"),
        (7.0, "7.00"),
        (10000000.0, "10000000.00"),
    ],
)
def test_get_form_amount_is_shown_with_two_decimals(
    logged_in_client, user, add_expense, stored, shown
):
    """Pre-fill: a stored amount is shown with exactly two decimals."""
    expense_id = add_expense(user["id"], stored, "Bills", today_iso(), "x")

    page = read(logged_in_client.get(edit_url(expense_id)))

    assert page.input("amount")["value"] == shown


@pytest.mark.parametrize("category", CATEGORIES)
def test_get_form_preselects_each_stored_category(
    logged_in_client, user, add_expense, category
):
    """Pre-fill: the stored category is the selected option."""
    expense_id = add_expense(user["id"], 10.0, category, today_iso(), "x")

    page = read(logged_in_client.get(edit_url(expense_id)))

    assert selected_values(page.select("category")) == [category]


def test_get_form_null_description_is_an_empty_field(
    logged_in_client, user, add_expense
):
    """Pre-fill: a NULL description shows as an empty field (not 'None')."""
    expense_id = add_expense(user["id"], 10.0, "Food", today_iso(), None)

    response = logged_in_client.get(edit_url(expense_id))
    page = read(response)

    assert (page.input("description").get("value") or "") == ""
    assert "None" not in page.input("description").get("value", "")


def test_get_form_category_dropdown_lists_every_category(logged_in_client, expense):
    """Fields: an empty 'Choose a category' option, then all 7 categories in order."""
    options = read(logged_in_client.get(edit_url(expense["id"]))).select("category")[
        "options"
    ]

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
def test_get_form_input_attributes(logged_in_client, expense, name, expected_attrs):
    """Templates: each input carries the browser-side limits (same as the add form)."""
    attrs = read(logged_in_client.get(edit_url(expense["id"]))).input(name)

    for key, expected in expected_attrs.items():
        expected = today_iso() if expected == "TODAY" else expected
        assert attrs.get(key) == expected, key


def test_get_form_required_flags_and_autofocus(logged_in_client, expense):
    """Templates: amount and category required, date not; autofocus on the amount."""
    page = read(logged_in_client.get(edit_url(expense["id"])))

    assert "required" in page.input("amount")
    assert "autofocus" in page.input("amount")
    assert "required" in page.select("category")["attrs"]
    assert "required" not in page.input("date")


def test_get_form_every_field_has_a_label(logged_in_client, expense):
    """Accessibility: a <label for=...> per field, with the same text as the add form."""
    page = read(logged_in_client.get(edit_url(expense["id"])))
    labels = {e.attrs.get("for"): e.text for e in page.elements if e.tag == "label"}

    assert labels["amount"] == "Amount (₹)"
    assert labels["date"] == "Date (defaults to today)"
    assert labels["description"] == "Description (optional)"
    assert "category" in labels
    assert page.select("category")["attrs"]["id"] == "category"


def test_get_form_has_save_button_and_cancel_link(logged_in_client, expense):
    """Templates: a 'Save changes' submit button and a Cancel link to the profile page."""
    page = read(logged_in_client.get(edit_url(expense["id"])))

    button_texts = [e.text for e in page.elements if e.tag == "button"]
    submit_inputs = [i.get("value") for i in page.inputs if i.get("type") == "submit"]
    assert "Save changes" in button_texts + submit_inputs
    assert [a.text for a in page.anchors(PROFILE_URL)].count("Cancel") == 1


def test_cancel_link_returns_to_profile_without_saving(logged_in_client, expense):
    """Done: 'Cancel' returns to the profile page and the expense is unchanged."""
    before = fetch_expense(expense["id"])
    page = read(logged_in_client.get(edit_url(expense["id"])))
    cancel = [a for a in page.anchors(PROFILE_URL) if a.text == "Cancel"]
    assert len(cancel) == 1

    response = logged_in_client.get(cancel[0].attrs["href"])

    assert response.status_code == 200
    assert fetch_expense(expense["id"]) == before


def test_edit_page_has_no_delete_link(logged_in_client, expense):
    """Step 9 is out of scope: the edit page offers no delete link."""
    page = read(logged_in_client.get(edit_url(expense["id"])))

    assert page.anchors_matching(r"/expenses/\d+/delete") == []
    assert "Delete" not in page.tokens


# ------------------------------------------------------------------ #
# Auth guards                                                         #
# ------------------------------------------------------------------ #


@pytest.mark.parametrize("method", ["get", "post"])
def test_signed_out_is_redirected_to_login_with_flash(client, expense, method):
    """Routes: signed out GET and POST redirect to login with an info flash."""
    data = valid_form() if method == "post" else None
    response = client.open(edit_url(expense["id"]), method=method.upper(), data=data)

    assert response.status_code == 302
    assert_location(response, "/login")
    assert ("info", SIGN_IN_MESSAGE) in flashes(client)


@pytest.mark.parametrize("method", ["get", "post"])
def test_signed_out_gets_redirect_not_404_for_a_missing_id(client, method):
    """Routes: the guards run before the lookup, so a missing id still redirects."""
    data = valid_form() if method == "post" else None
    response = client.open(edit_url(99999), method=method.upper(), data=data)

    assert response.status_code == 302
    assert_location(response, "/login")
    assert ("info", SIGN_IN_MESSAGE) in flashes(client)


def test_signed_out_post_changes_nothing(client, expense):
    """Routes: a signed-out POST changes nothing."""
    before = fetch_expense(expense["id"])

    client.post(edit_url(expense["id"]), data=valid_form())

    assert fetch_expense(expense["id"]) == before


def test_signed_out_login_page_shows_the_message(client, expense):
    """Done: the redirect lands on /login showing the sign-in message."""
    response = client.get(edit_url(expense["id"]), follow_redirects=True)

    assert response.status_code == 200
    assert SIGN_IN_MESSAGE in html.unescape(response.get_data(as_text=True))


def _delete_user_row_only(user_id):
    """Remove the users row but keep its expenses (foreign keys off for this call)."""
    conn = db.get_db()
    try:
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
        conn.commit()
    finally:
        conn.close()


@pytest.mark.parametrize("method", ["get", "post"])
def test_session_for_deleted_account_is_cleared_and_redirected(
    logged_in_client, user, expense, method
):
    """Routes: if the session's user no longer exists, clear it, flash, redirect."""
    _delete_user_row_only(user["id"])
    before = fetch_expense(expense["id"])

    data = valid_form() if method == "post" else None
    response = logged_in_client.open(
        edit_url(expense["id"]), method=method.upper(), data=data
    )

    assert response.status_code == 302
    assert_location(response, "/login")
    assert ("info", SIGN_IN_MESSAGE) in flashes(logged_in_client)
    with logged_in_client.session_transaction() as sess:
        assert "user_id" not in sess
    assert fetch_expense(expense["id"]) == before


# ------------------------------------------------------------------ #
# Ownership and 404                                                   #
# ------------------------------------------------------------------ #


def test_get_missing_id_is_404(logged_in_client):
    """Done: /expenses/99999/edit returns 404 for GET."""
    assert logged_in_client.get(edit_url(99999)).status_code == 404


def test_post_missing_id_is_404_and_creates_nothing(logged_in_client):
    """Done: /expenses/99999/edit returns 404 for POST and nothing is created."""
    response = submit(logged_in_client, 99999)

    assert response.status_code == 404
    assert fetch_expenses() == []


def test_get_other_users_expense_is_404(logged_in_client, other_expense):
    """Ownership: another user's expense gives 404 on GET (not 403, not the form)."""
    response = logged_in_client.get(edit_url(other_expense["id"]))

    assert response.status_code == 404
    assert "Secret shoes" not in response.get_data(as_text=True)


def test_post_other_users_expense_is_404_and_leaves_it_unchanged(
    logged_in_client, other_expense
):
    """Ownership: a POST to another user's expense gives 404 and changes nothing."""
    before = fetch_expense(other_expense["id"])

    response = submit(logged_in_client, other_expense["id"])

    assert response.status_code == 404
    assert fetch_expense(other_expense["id"]) == before


def test_foreign_and_missing_ids_look_identical(logged_in_client, other_expense):
    """Ownership: the two 404 cases don't reveal which ids exist."""
    foreign = logged_in_client.get(edit_url(other_expense["id"]))
    missing = logged_in_client.get(edit_url(other_expense["id"] + 1000))

    assert foreign.status_code == missing.status_code == 404
    assert foreign.get_data() == missing.get_data()


def test_post_with_foreign_user_id_field_cannot_take_over_an_expense(
    logged_in_client, user, other_expense
):
    """Ownership: a user_id form field can't be used to edit someone else's row."""
    before = fetch_expense(other_expense["id"])

    response = submit(
        logged_in_client,
        other_expense["id"],
        extra={"user_id": str(user["id"])},
    )

    assert response.status_code == 404
    assert fetch_expense(other_expense["id"]) == before


def test_other_user_can_edit_their_own_expense_but_not_mine(
    app, logged_in_client, expense, other_expense, second_user
):
    """Isolation: each user edits only their own row."""
    other = app.test_client()
    with other.session_transaction() as sess:
        sess["user_id"] = second_user["id"]
        sess["user_name"] = second_user["name"]
    mine_before = fetch_expense(expense["id"])

    assert submit(other, expense["id"]).status_code == 404
    assert fetch_expense(expense["id"]) == mine_before

    response = submit(other, other_expense["id"], description="Theirs now")
    assert response.status_code == 302
    assert fetch_expense(other_expense["id"])["description"] == "Theirs now"


# ------------------------------------------------------------------ #
# POST: success                                                       #
# ------------------------------------------------------------------ #


def test_success_redirects_to_profile_for_the_expense_date(logged_in_client, expense):
    """On success: 302 to url_for('profile', start=<expense date>)."""
    response = submit(logged_in_client, expense["id"])

    assert response.status_code == 302
    assert_location(response, PROFILE_URL, start=expense["date"])


def test_success_updates_the_four_editable_columns(logged_in_client, expense):
    """On success: amount, category, date and description are updated in the row."""
    new_date = days_ago_iso(5)

    submit(
        logged_in_client,
        expense["id"],
        amount="300",
        category="Transport",
        date=new_date,
        description="Bus ride",
    )

    row = fetch_expense(expense["id"])
    assert row["amount"] == pytest.approx(300.0)
    assert row["category"] == "Transport"
    assert row["date"] == new_date
    assert row["description"] == "Bus ride"


def test_success_keeps_id_owner_and_created_at(logged_in_client, user, expense):
    """What can change: id, user_id and created_at never change."""
    submit(logged_in_client, expense["id"], date=days_ago_iso(9))

    rows = fetch_expenses()
    assert len(rows) == 1
    assert rows[0]["id"] == expense["id"]
    assert rows[0]["user_id"] == user["id"]
    assert rows[0]["created_at"] == ORIGINAL_CREATED_AT


def test_success_does_not_create_a_second_row(logged_in_client, expense):
    """On success: the one row is updated, not duplicated."""
    submit(logged_in_client, expense["id"])

    assert len(fetch_expenses()) == 1


def test_success_leaves_other_rows_untouched(
    logged_in_client, user, expense, other_expense, add_expense
):
    """DB side effects: neither my other expenses nor another user's are changed."""
    sibling_id = add_expense(user["id"], 40.0, "Bills", days_ago_iso(2), "Sibling")
    sibling_before = fetch_expense(sibling_id)
    other_before = fetch_expense(other_expense["id"])

    submit(logged_in_client, expense["id"])

    assert fetch_expense(sibling_id) == sibling_before
    assert fetch_expense(other_expense["id"]) == other_before


def test_success_flashes_expense_updated_as_success(logged_in_client, expense):
    """On success: flash 'Expense updated.' with category success."""
    submit(logged_in_client, expense["id"])

    assert ("success", SUCCESS_MESSAGE) in flashes(logged_in_client)


def test_profile_after_edit_lists_new_values_and_shows_message_once(
    logged_in_client, expense
):
    """Done: message shown once; the table lists the new ₹300.00, category and description."""
    first = read(submit(logged_in_client, expense["id"], follow_redirects=True))

    assert first.success_texts() == [SUCCESS_MESSAGE]
    assert "Bus ride" in first.tokens
    assert "Transport" in first.tokens
    assert "₹300.00" in first.tokens
    assert "Lunch" not in first.tokens

    # Refreshing the profile page repeats neither the message nor the change.
    before = fetch_expenses()
    refresh = logged_in_client.get(PROFILE_URL, query_string={"start": expense["date"]})
    assert SUCCESS_MESSAGE not in html.unescape(refresh.get_data(as_text=True))
    assert fetch_expenses() == before


def test_profile_totals_count_and_breakdown_reflect_the_edit(
    logged_in_client, user, expense, add_expense
):
    """Done: total, transaction count and category breakdown reflect the edit."""
    add_expense(user["id"], 100.0, "Food", expense["date"], "Snack")

    page = read(
        submit(
            logged_in_client,
            expense["id"],
            amount="300",
            category="Transport",
            follow_redirects=True,
        )
    )

    assert page.value_after("Total spent") == "₹400.00"
    assert page.value_after("Transactions") == "2"
    assert page.value_after("Top category") == "Transport"
    assert "Food" in page.tokens  # the untouched Snack row


def test_changing_the_date_redirects_to_the_new_day_and_leaves_the_old_one(
    logged_in_client, expense
):
    """Done: a changed date redirects to the new day, where the expense is listed."""
    new_date = days_ago_iso(6)

    response = submit(
        logged_in_client, expense["id"], date=new_date, description="Moved"
    )

    assert response.status_code == 302
    assert_location(response, PROFILE_URL, start=new_date)
    new_day = read(logged_in_client.get(response.headers["Location"]))
    assert "Moved" in new_day.tokens
    assert new_day.value_after("Transactions") == "1"
    old_day = read(
        logged_in_client.get(PROFILE_URL, query_string={"start": expense["date"]})
    )
    assert "Moved" not in old_day.tokens
    assert old_day.value_after("Transactions") == "0"


@pytest.mark.parametrize("blank", ["", "   ", None], ids=["empty", "spaces", "omitted"])
def test_blank_description_is_stored_as_null_and_shown_as_dash(
    logged_in_client, expense, blank
):
    """Done: clearing the description saves successfully; the table shows a dash."""
    response = submit(
        logged_in_client, expense["id"], description=blank, follow_redirects=True
    )

    assert fetch_expense(expense["id"])["description"] is None
    assert "—" in read(response).tokens


@pytest.mark.parametrize(
    "blank_date", ["", "   ", None], ids=["empty", "spaces", "omitted"]
)
def test_blank_date_means_today(logged_in_client, expense, blank_date):
    """A blank date on submit means today, as in Step 7."""
    response = submit(logged_in_client, expense["id"], date=blank_date)

    assert response.status_code == 302
    assert_location(response, PROFILE_URL, start=today_iso())
    assert fetch_expense(expense["id"])["date"] == today_iso()


def test_saving_without_changing_anything_succeeds(logged_in_client, expense):
    """Done: submitting the pre-filled values unchanged succeeds and keeps the row."""
    before = fetch_expense(expense["id"])
    page = read(logged_in_client.get(edit_url(expense["id"])))
    data = {
        "amount": page.input("amount")["value"],
        "category": selected_values(page.select("category"))[0],
        "date": page.input("date")["value"],
        "description": page.input("description")["value"],
    }

    response = logged_in_client.post(edit_url(expense["id"]), data=data)

    assert response.status_code == 302
    assert_location(response, PROFILE_URL, start=expense["date"])
    assert ("success", SUCCESS_MESSAGE) in flashes(logged_in_client)
    assert fetch_expense(expense["id"]) == before


def test_saving_a_null_description_expense_unchanged_succeeds(
    logged_in_client, user, add_expense
):
    """Saving an expense that has no description, with the field left empty, succeeds."""
    expense_id = add_expense(user["id"], 12.0, "Other", days_ago_iso(1), None)
    before = fetch_expense(expense_id)

    response = logged_in_client.post(
        edit_url(expense_id),
        data={
            "amount": "12.00",
            "category": "Other",
            "date": days_ago_iso(1),
            "description": "",
        },
    )

    assert response.status_code == 302
    assert fetch_expense(expense_id) == before


def test_values_are_stripped_before_saving(logged_in_client, expense):
    """Form behaviour: all values are stripped of surrounding whitespace."""
    response = submit(
        logged_in_client,
        expense["id"],
        amount="  300  ",
        category=" Transport ",
        date=lambda: f"  {days_ago_iso(1)}  ",
        description="  Bus ride  ",
    )

    assert response.status_code == 302
    row = fetch_expense(expense["id"])
    assert row["amount"] == pytest.approx(300.0)
    assert row["category"] == "Transport"
    assert row["date"] == days_ago_iso(1)
    assert row["description"] == "Bus ride"


def test_edit_then_get_shows_the_new_values(logged_in_client, expense):
    """Round trip: after saving, the edit form is pre-filled with the new values."""
    submit(logged_in_client, expense["id"], amount="300.5", category="Health")

    page = read(logged_in_client.get(edit_url(expense["id"])))

    assert page.input("amount")["value"] == "300.50"
    assert selected_values(page.select("category")) == ["Health"]
    assert page.input("description")["value"] == "Bus ride"


# ------------------------------------------------------------------ #
# POST: accepted limits                                               #
# ------------------------------------------------------------------ #


@pytest.mark.parametrize(
    "amount",
    ["0.01", "1", "99.99", "250.5", "9999999.99", "10000000", "10000000.00"],
)
def test_valid_amounts_including_both_limits_are_accepted(
    logged_in_client, expense, amount
):
    """Limits: 0.01 and 1 crore are accepted when editing."""
    response = submit(logged_in_client, expense["id"], amount=amount)

    assert response.status_code == 302
    assert fetch_expense(expense["id"])["amount"] == pytest.approx(float(amount))


def test_amount_limit_is_shown_back_with_two_decimals(logged_in_client, expense):
    """Limits: a saved 1 crore amount shows as 10000000.00 on the next edit form."""
    submit(logged_in_client, expense["id"], amount="10000000")

    page = read(logged_in_client.get(edit_url(expense["id"])))

    assert page.input("amount")["value"] == "10000000.00"


@pytest.mark.parametrize("category", CATEGORIES)
def test_every_listed_category_is_accepted(logged_in_client, expense, category):
    """Category rule: any item of CATEGORIES is accepted."""
    response = submit(logged_in_client, expense["id"], category=category)

    assert response.status_code == 302
    assert fetch_expense(expense["id"])["category"] == category


def test_todays_date_is_accepted(logged_in_client, expense):
    """Date rule: today is the latest allowed date."""
    response = submit(logged_in_client, expense["id"], date=today_iso)

    assert response.status_code == 302
    assert fetch_expense(expense["id"])["date"] == today_iso()


def test_leap_day_is_a_real_date(logged_in_client, expense):
    """Date rule: 2024-02-29 is a real date, so it is accepted."""
    response = submit(logged_in_client, expense["id"], date="2024-02-29")

    assert response.status_code == 302
    assert fetch_expense(expense["id"])["date"] == "2024-02-29"


@pytest.mark.parametrize("char", ["a", "₹"], ids=["ascii", "multibyte"])
def test_200_character_description_is_accepted(logged_in_client, expense, char):
    """Description rule: 200 characters (not bytes) is the limit and is accepted."""
    description = char * 200

    response = submit(logged_in_client, expense["id"], description=description)

    assert response.status_code == 302
    assert fetch_expense(expense["id"])["description"] == description


def test_description_limit_applies_after_stripping(logged_in_client, expense):
    """Values are stripped before validation, so 200 characters plus padding is accepted."""
    response = submit(
        logged_in_client, expense["id"], description="  " + "a" * 200 + "  "
    )

    assert response.status_code == 302
    assert fetch_expense(expense["id"])["description"] == "a" * 200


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


# Every invalid value from the Definition of done, plus a few extra spellings.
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
            "inf",
            "1,000",
            "10.555",
            "+5",
        ],
        AMOUNT_FORMAT_ERROR,
    )
    + _cases("amount", ["0", "0.00", "10000000.01"], AMOUNT_RANGE_ERROR)
    + _cases("category", [None, "", "food", "Travel"], CATEGORY_ERROR)
    + _cases("date", ["abc", "2026-02-30", "20261201"], DATE_FORMAT_ERROR)
    + _cases("date", [tomorrow_iso], FUTURE_DATE_ERROR)
    + [
        pytest.param(
            {"description": "x" * 201}, DESCRIPTION_ERROR, id="description=201 chars"
        ),
    ]
)


@pytest.mark.parametrize("overrides, message", INVALID_CASES)
def test_invalid_input_gives_400_exact_message_and_changes_nothing(
    logged_in_client, expense, overrides, message
):
    """Every validation error: 400, exact add-form message above the form, row unchanged, no flash."""
    before = fetch_expense(expense["id"])

    response = submit(logged_in_client, expense["id"], **overrides)
    page = read(response)

    assert response.status_code == 400
    assert page.error_texts() == [message]
    assert page.form_for(edit_url(expense["id"]))["alerts_before"] == 1
    assert fetch_expense(expense["id"]) == before
    assert len(fetch_expenses()) == 1
    assert ("success", SUCCESS_MESSAGE) not in flashes(logged_in_client)


@pytest.mark.parametrize("overrides, message", INVALID_CASES)
def test_invalid_input_keeps_the_submitted_values(
    logged_in_client, expense, overrides, message
):
    """On error: every submitted value is kept, except a category not in the list."""
    base = {
        "amount": "123.45",
        "category": "Health",
        "date": days_ago_iso(1),
        "description": "Keep me",
    }
    base.update(overrides)
    submitted = {k: (v() if callable(v) else v) for k, v in base.items()}

    response = logged_in_client.post(
        edit_url(expense["id"]),
        data={k: v for k, v in submitted.items() if v is not None},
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
            {"amount": "0", "category": "Nope", "date": "abc"},
            AMOUNT_RANGE_ERROR,
            id="amount-range-before-category",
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
    ],
)
def test_validation_order_matches_the_add_form(
    logged_in_client, expense, overrides, message
):
    """Same validator as the add form: the first failure wins, in the same order."""
    before = fetch_expense(expense["id"])

    response = submit(logged_in_client, expense["id"], **overrides)

    assert response.status_code == 400
    assert read(response).error_texts() == [message]
    assert fetch_expense(expense["id"]) == before


def test_error_page_form_still_posts_to_the_edit_url(logged_in_client, expense):
    """On error: the re-rendered form is still the edit form for the same expense."""
    response = submit(logged_in_client, expense["id"], amount="abc")
    page = read(response)

    assert response.status_code == 400
    assert [e.text for e in page.elements if e.tag == "h1"] == ["Edit expense"]
    page.form_for(edit_url(expense["id"]))  # raises if missing


def test_fixing_the_error_and_resubmitting_saves(logged_in_client, expense):
    """After a 400, a corrected submission succeeds and updates the row."""
    assert submit(logged_in_client, expense["id"], amount="abc").status_code == 400

    response = submit(logged_in_client, expense["id"], amount="300")

    assert response.status_code == 302
    assert fetch_expense(expense["id"])["amount"] == pytest.approx(300.0)


# ------------------------------------------------------------------ #
# Ignored form fields                                                 #
# ------------------------------------------------------------------ #


def test_extra_user_id_and_id_fields_are_ignored(
    logged_in_client, user, expense, other_expense, second_user
):
    """Done: extra user_id and id fields don't change which row or owner is edited."""
    other_before = fetch_expense(other_expense["id"])

    response = submit(
        logged_in_client,
        expense["id"],
        extra={"user_id": str(second_user["id"]), "id": str(other_expense["id"])},
    )

    assert response.status_code == 302
    row = fetch_expense(expense["id"])
    assert row["id"] == expense["id"]
    assert row["user_id"] == user["id"]
    assert row["amount"] == pytest.approx(300.0)
    assert fetch_expense(other_expense["id"]) == other_before


def test_created_at_field_in_form_is_ignored(logged_in_client, expense):
    """What can change: a submitted created_at never overwrites the stored one."""
    submit(logged_in_client, expense["id"], extra={"created_at": "1999-01-01 00:00:00"})

    assert fetch_expense(expense["id"])["created_at"] == ORIGINAL_CREATED_AT


# ------------------------------------------------------------------ #
# Security: escaping and SQL-looking text                             #
# ------------------------------------------------------------------ #

SCRIPT = "<script>alert(1)</script>"


def test_html_in_description_is_escaped_on_profile_and_edit_form(
    logged_in_client, expense
):
    """Done: <script>alert(1)</script> appears as plain text on the profile page and the edit form."""
    response = submit(
        logged_in_client, expense["id"], description=SCRIPT, follow_redirects=True
    )
    body = response.get_data(as_text=True)

    assert SCRIPT not in body
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in body
    assert SCRIPT in read(response).tokens
    assert fetch_expense(expense["id"])["description"] == SCRIPT

    edit_response = logged_in_client.get(edit_url(expense["id"]))
    assert SCRIPT not in edit_response.get_data(as_text=True)
    assert read(edit_response).input("description")["value"] == SCRIPT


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
    logged_in_client, expense, description
):
    """Escaping: kept values on a 400 re-render can't break out of the input."""
    response = submit(
        logged_in_client, expense["id"], amount="abc", description=description
    )
    page = read(response)

    assert response.status_code == 400
    assert "<script>alert(1)</script>" not in response.get_data(as_text=True)
    assert page.input("description")["value"] == description
    assert "onfocus" not in page.input("description")


@pytest.mark.parametrize(
    "description",
    ['"><script>alert(1)</script>', '" onfocus="alert(1)'],
    ids=["quote-then-script", "double-quote-attr"],
)
def test_stored_html_description_cannot_break_out_of_the_prefilled_input(
    logged_in_client, user, add_expense, description
):
    """Escaping: a stored description with markup is only ever text in the pre-filled field."""
    expense_id = add_expense(user["id"], 5.0, "Food", today_iso(), description)

    response = logged_in_client.get(edit_url(expense_id))
    page = read(response)

    assert "<script>alert(1)</script>" not in response.get_data(as_text=True)
    assert page.input("description")["value"] == description
    assert "onfocus" not in page.input("description")


def test_sql_looking_description_is_saved_as_ordinary_text(logged_in_client, expense):
    """Done: '); DROP TABLE expenses; -- is stored verbatim and the table survives."""
    text = "'); DROP TABLE expenses; --"

    response = submit(
        logged_in_client, expense["id"], description=text, follow_redirects=True
    )

    assert fetch_expense(expense["id"])["description"] == text  # table still exists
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
    logged_in_client, expense, overrides, message
):
    """SQL-looking text in a validated field is a normal validation error."""
    before = fetch_expense(expense["id"])

    response = submit(logged_in_client, expense["id"], **overrides)

    assert response.status_code == 400
    assert read(response).error_texts() == [message]
    assert fetch_expense(expense["id"]) == before


def test_app_py_contains_no_sql():
    """Rules: no DB logic in the route. `grep -nE "SELECT|INSERT|UPDATE" app.py` finds nothing."""
    source = (Path(__file__).resolve().parent.parent / "app.py").read_text(
        encoding="utf-8"
    )
    matches = [
        f"{number}: {line}"
        for number, line in enumerate(source.splitlines(), start=1)
        if re.search(r"SELECT|INSERT|UPDATE", line)
    ]

    assert matches == []


# ------------------------------------------------------------------ #
# Profile page: Edit links                                            #
# ------------------------------------------------------------------ #

EDIT_LINK_PATTERN = r"/expenses/\d+/edit"


def test_profile_has_an_edit_link_on_every_row_pointing_at_that_row(
    logged_in_client, user, add_expense
):
    """Done: every row has an 'Edit' link that opens /expenses/<that row's id>/edit."""
    ids = [
        add_expense(user["id"], 10.0 + n, "Food", today_iso(), f"Item {n}")
        for n in range(3)
    ]

    links = read(logged_in_client.get(PROFILE_URL)).anchors_matching(EDIT_LINK_PATTERN)

    assert sorted(a.attrs["href"] for a in links) == sorted(edit_url(i) for i in ids)
    assert [a.text for a in links] == ["Edit"] * 3


def test_profile_edit_link_count_matches_the_visible_rows(
    logged_in_client, user, add_expense
):
    """Done: with more than 10 transactions, the 10 shown rows each get one Edit link."""
    for n in range(12):
        add_expense(user["id"], 5.0, "Food", today_iso(), f"Item {n}")

    links = read(logged_in_client.get(PROFILE_URL)).anchors_matching(EDIT_LINK_PATTERN)

    assert len(links) == 10


def test_profile_edit_links_have_a_distinguishing_aria_label(
    logged_in_client, user, add_expense
):
    """Accessibility: 'Edit expense: <description or category>' on each link."""
    with_description = add_expense(user["id"], 10.0, "Food", today_iso(), "Lunch")
    without_description = add_expense(user["id"], 20.0, "Bills", today_iso(), None)

    links = read(logged_in_client.get(PROFILE_URL)).anchors_matching(EDIT_LINK_PATTERN)
    labels = {a.attrs["href"]: a.attrs.get("aria-label") for a in links}

    assert labels[edit_url(with_description)] == "Edit expense: Lunch"
    assert labels[edit_url(without_description)] == "Edit expense: Bills"


def test_profile_has_an_actions_column_header_with_an_accessible_label(
    logged_in_client, user, add_expense
):
    """Templates: the table gets an 'Actions' column header with accessible text."""
    add_expense(user["id"], 10.0, "Food", today_iso(), "Lunch")

    page = read(logged_in_client.get(PROFILE_URL))

    assert "Actions" in page.tokens


def test_profile_has_no_delete_link(logged_in_client, user, add_expense):
    """Done: there is no Delete link on the profile page (that is Step 9)."""
    add_expense(user["id"], 10.0, "Food", today_iso(), "Lunch")

    page = read(logged_in_client.get(PROFILE_URL))

    assert page.anchors_matching(r"/expenses/\d+/delete") == []
    assert [e for e in page.elements if e.tag == "a" and "Delete" in e.text] == []


def test_profile_edit_link_opens_the_prefilled_form(
    logged_in_client, user, add_expense
):
    """Done: following a row's Edit link shows that expense's form."""
    expense_id = add_expense(user["id"], 77.0, "Health", today_iso(), "Pharmacy")
    link = read(logged_in_client.get(PROFILE_URL)).anchors_matching(EDIT_LINK_PATTERN)[
        0
    ]

    response = logged_in_client.get(link.attrs["href"])
    page = read(response)

    assert response.status_code == 200
    assert page.form_for(edit_url(expense_id))
    assert page.input("amount")["value"] == "77.00"
    assert page.input("description")["value"] == "Pharmacy"


def test_profile_without_transactions_has_no_edit_links(logged_in_client):
    """Empty state: no rows, so no Edit links."""
    page = read(logged_in_client.get(PROFILE_URL))

    assert page.anchors_matching(EDIT_LINK_PATTERN) == []


# ------------------------------------------------------------------ #
# Add page and Step 9 stub are unaffected                             #
# ------------------------------------------------------------------ #


def test_add_page_still_renders_as_before(logged_in_client):
    """Done: /expenses/add still shows the add form (shared partial) as in Step 7."""
    response = logged_in_client.get(ADD_URL)
    page = read(response)

    assert response.status_code == 200
    assert [e.text for e in page.elements if e.tag == "title"] == [
        "Add expense · Spendly"
    ]
    assert [e.text for e in page.elements if e.tag == "h1"] == ["Add an expense"]
    form = page.form_for(ADD_URL)
    assert form["attrs"]["method"].upper() == "POST"
    assert page.input("date")["value"] == today_iso()
    assert (page.input("amount").get("value") or "") == ""
    assert (page.input("description").get("value") or "") == ""
    assert [v for v in selected_values(page.select("category")) if v] == []
    assert "autofocus" in page.input("amount")
    assert "required" in page.input("amount")
    options = page.select("category")["options"]
    assert [o["value"] for o in options[1:]] == CATEGORIES
    button_texts = [e.text for e in page.elements if e.tag == "button"]
    assert "Add expense" in button_texts
    assert "Save changes" not in button_texts
    assert [a.text for a in page.anchors(PROFILE_URL)].count("Cancel") == 1
    assert page.error_texts() == []


def test_add_page_post_still_saves_a_new_expense(logged_in_client, user):
    """Done: adding an expense still works and creates a new row."""
    response = logged_in_client.post(
        ADD_URL,
        data={
            "amount": "250.50",
            "category": "Food",
            "date": today_iso(),
            "description": "Lunch",
        },
    )

    assert response.status_code == 302
    assert_location(response, PROFILE_URL, start=today_iso())
    assert [r["user_id"] for r in fetch_expenses()] == [user["id"]]


def test_add_page_validation_error_still_gives_400_with_the_message(logged_in_client):
    """Done: the add form still re-renders with 400 and its error."""
    response = logged_in_client.post(
        ADD_URL, data={"amount": "abc", "category": "Food"}
    )

    assert response.status_code == 400
    assert read(response).error_texts() == [AMOUNT_FORMAT_ERROR]
    assert fetch_expenses() == []


def test_delete_route_is_still_the_step_9_stub(client, expense):
    """Done: /expenses/<id>/delete is still the Step 9 stub and deletes nothing."""
    response = client.get(f"/expenses/{expense['id']}/delete")

    assert response.status_code == 200
    assert "coming in Step 9" in response.get_data(as_text=True)
    assert len(fetch_expenses()) == 1


def test_edit_route_is_no_longer_the_step_8_stub(logged_in_client, expense):
    """Done: the edit page is a real form, not the placeholder string."""
    body = logged_in_client.get(edit_url(expense["id"])).get_data(as_text=True)

    assert "coming in Step 8" not in body


# ------------------------------------------------------------------ #
# Helpers named in the spec                                           #
# ------------------------------------------------------------------ #


def test_get_expense_by_id_returns_a_dict_with_the_five_fields(user, expense):
    """db.get_expense_by_id(): dict with id, amount, category, date, description."""
    result = db.get_expense_by_id(expense["id"], user["id"])

    assert result == {
        "id": expense["id"],
        "amount": 250.0,
        "category": "Food",
        "date": expense["date"],
        "description": "Lunch",
    }


def test_get_expense_by_id_returns_none_description_for_null(user, add_expense):
    """db.get_expense_by_id(): a NULL description comes back as None."""
    expense_id = add_expense(user["id"], 5.0, "Food", today_iso(), None)

    assert db.get_expense_by_id(expense_id, user["id"])["description"] is None


def test_get_expense_by_id_filters_on_user(user, second_user, expense):
    """db.get_expense_by_id(): another user's expense is never returned."""
    assert db.get_expense_by_id(expense["id"], second_user["id"]) is None


def test_get_expense_by_id_returns_none_for_missing_id(user):
    """db.get_expense_by_id(): no such row gives None."""
    assert db.get_expense_by_id(99999, user["id"]) is None


def test_get_expense_by_id_picks_the_right_row(user, expense, add_expense):
    """db.get_expense_by_id(): returns the row with the requested id among several."""
    other_id = add_expense(user["id"], 5.0, "Bills", today_iso(), "Other row")

    assert db.get_expense_by_id(expense["id"], user["id"])["description"] == "Lunch"
    assert db.get_expense_by_id(other_id, user["id"])["description"] == "Other row"


def test_update_expense_changes_the_four_columns_and_returns_true(user, expense):
    """db.update_expense(): updates the editable columns and returns True."""
    result = db.update_expense(
        expense["id"], user["id"], 99.5, "Bills", "2026-01-02", "Water"
    )

    row = fetch_expense(expense["id"])
    assert result is True
    assert row["amount"] == pytest.approx(99.5)
    assert row["category"] == "Bills"
    assert row["date"] == "2026-01-02"
    assert row["description"] == "Water"


def test_update_expense_description_defaults_to_null(user, expense):
    """db.update_expense(): leaving out the description stores NULL."""
    result = db.update_expense(expense["id"], user["id"], 10, "Food", "2026-01-02")

    assert result is True
    assert fetch_expense(expense["id"])["description"] is None


def test_update_expense_keeps_id_owner_and_created_at(user, expense):
    """db.update_expense(): id, user_id and created_at are not touched."""
    db.update_expense(expense["id"], user["id"], 1, "Other", "2026-01-02", "x")

    row = fetch_expense(expense["id"])
    assert row["id"] == expense["id"]
    assert row["user_id"] == user["id"]
    assert row["created_at"] == ORIGINAL_CREATED_AT


def test_update_expense_returns_false_for_another_users_expense(
    user, second_user, expense
):
    """db.update_expense(): the user_id filter means nothing matches, so False and no change."""
    before = fetch_expense(expense["id"])

    result = db.update_expense(
        expense["id"], second_user["id"], 1, "Other", "2026-01-02", "hijacked"
    )

    assert result is False
    assert fetch_expense(expense["id"]) == before


def test_update_expense_returns_false_for_missing_id(user, expense):
    """db.update_expense(): an id that doesn't exist gives False and changes no row."""
    before = fetch_expenses()

    result = db.update_expense(99999, user["id"], 1, "Other", "2026-01-02", "x")

    assert result is False
    assert fetch_expenses() == before


def test_update_expense_touches_only_the_one_row(user, expense, add_expense):
    """db.update_expense(): the WHERE clause limits the change to the given id."""
    sibling_id = add_expense(user["id"], 40.0, "Bills", today_iso(), "Sibling")
    sibling_before = fetch_expense(sibling_id)

    db.update_expense(expense["id"], user["id"], 1, "Other", "2026-01-02", "x")

    assert fetch_expense(sibling_id) == sibling_before


def test_update_expense_with_unchanged_values_still_returns_true(user, expense):
    """db.update_expense(): re-saving identical values still counts as a matched row."""
    result = db.update_expense(
        expense["id"],
        user["id"],
        expense["amount"],
        expense["category"],
        expense["date"],
        expense["description"],
    )

    assert result is True


def test_update_expense_stores_sql_looking_text_verbatim(user, expense):
    """db.update_expense(): parameterised, so SQL-looking text is plain data."""
    text = "'); DROP TABLE expenses; --"

    db.update_expense(expense["id"], user["id"], 1, "Other", "2026-01-02", text)

    assert fetch_expense(expense["id"])["description"] == text
