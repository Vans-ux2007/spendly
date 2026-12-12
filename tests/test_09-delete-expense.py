"""Tests for Step 9: delete expense (GET/POST /expenses/<id>/delete).

Written from .claude/specs/09-delete-expense.md. Expected behaviour comes from
the spec, not from the implementation. Fixtures (app, client, user,
logged_in_client, add_expense) live in conftest.py.

GET shows a confirmation page and never deletes. POST deletes, flashes
"Expense deleted." and redirects to /profile?start=<the expense's date>.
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

PROFILE_URL = "/profile"

# Messages copied from the spec ("Behaviour", "Routes" and "Templates").
SIGN_IN_MESSAGE = "Please sign in to delete an expense."
SUCCESS_MESSAGE = "Expense deleted."
QUESTION = "Delete this expense?"
WARNING = "This can't be undone."
SUBTITLE = "Check this is the one you want to remove"

SCRIPT = "<script>alert(1)</script>"
DELETE_LINK_PATTERN = r"/expenses/\d+/delete"


# ------------------------------------------------------------------ #
# Helpers                                                             #
# ------------------------------------------------------------------ #


def today_iso():
    return date.today().isoformat()


def days_ago_iso(days):
    return (date.today() - timedelta(days=days)).isoformat()


def short(iso_date):
    """The spec's |short_date format, e.g. '10 Dec 2026'."""
    return date.fromisoformat(iso_date).strftime("%d %b %Y")


def delete_url(expense_id):
    return f"/expenses/{expense_id}/delete"


def href_path(anchor):
    """The anchor's path, without the query string that carries the profile view."""
    return urlsplit(anchor.attrs["href"]).path


Element = namedtuple("Element", "tag attrs text")
VOID_TAGS = {"input", "br", "img", "link", "meta", "hr"}
CAPTURED_TAGS = {"a", "label", "title", "button", "h1"}


class Page(HTMLParser):
    """Tiny HTML reader so tests can check forms, links and text.

    It un-escapes entities, so "&#39;" is read back as an apostrophe.
    """

    def __init__(self, markup):
        super().__init__(convert_charrefs=True)
        self.inputs = []  # attribute dicts of every <input>
        self.forms = []  # attribute dicts of every <form>
        self.elements = []  # finished captured elements and role=* elements
        self.tokens = []  # every non-empty text node, in page order
        self._open = []
        self.feed(markup)
        self.close()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "input":
            self.inputs.append(attrs)
        elif tag == "form":
            self.forms.append(attrs)
        if tag in VOID_TAGS:
            return
        if tag in CAPTURED_TAGS or "role" in attrs:
            self._open.append({"tag": tag, "attrs": attrs, "text": []})

    def handle_endtag(self, tag):
        for index in range(len(self._open) - 1, -1, -1):
            if self._open[index]["tag"] == tag:
                entry = self._open.pop(index)
                text = " ".join("".join(entry["text"]).split())
                self.elements.append(Element(tag, entry["attrs"], text))
                break

    def handle_data(self, data):
        if data.strip():
            self.tokens.append(" ".join(data.split()))
        for entry in self._open:
            entry["text"].append(data)

    # --- queries ---

    @property
    def text(self):
        """All visible text on the page as one whitespace-normalised string."""
        return " ".join(self.tokens)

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

    def success_texts(self):
        return [
            e.text
            for e in self.with_role("status")
            if "auth-success" in e.attrs.get("class", "").split()
        ]

    def forms_posting_to(self, action):
        return [f for f in self.forms if f.get("action") == action]

    def buttons(self):
        return [e.text for e in self.elements if e.tag == "button"]

    def value_after(self, label):
        """The text node right after `label` (used for the profile stat tiles)."""
        return self.tokens[self.tokens.index(label) + 1]


def read(response):
    return Page(response.get_data(as_text=True))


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


def fetch_ids(user_id=None):
    return [row["id"] for row in fetch_expenses(user_id)]


def fetch_expense(expense_id):
    rows = [row for row in fetch_expenses() if row["id"] == expense_id]
    assert len(rows) == 1, f"expense {expense_id} not found"
    return rows[0]


def flashes(client):
    """The flash messages waiting in the session, as (category, message) pairs."""
    with client.session_transaction() as sess:
        return [tuple(item) for item in sess.get("_flashes", [])]


def assert_location(response, path, **query):
    location = urlsplit(response.headers["Location"])
    assert location.path == path
    assert parse_qs(location.query) == {k: [v] for k, v in query.items()}


def _delete_user_row_only(user_id):
    """Remove the users row but keep its expenses (foreign keys off for this call)."""
    conn = db.get_db()
    try:
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
        conn.commit()
    finally:
        conn.close()


@pytest.fixture
def expense(user, add_expense):
    """The signed-in user's expense that the tests delete.

    Amount 250.0, Food, two days ago, "Lunch".
    """
    expense_id = add_expense(user["id"], 250.0, "Food", days_ago_iso(2), "Lunch")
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
    return {"id": expense_id, "user_id": second_user["id"]}


def post_delete(client, expense_id, follow_redirects=False, data=None):
    return client.post(
        delete_url(expense_id), data=data or {}, follow_redirects=follow_redirects
    )


# ------------------------------------------------------------------ #
# Auth guards                                                         #
# ------------------------------------------------------------------ #


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_signed_out_is_redirected_to_login_with_flash(client, expense, method):
    """Routes: signed-out GET and POST redirect to login with the info flash."""
    response = client.open(delete_url(expense["id"]), method=method)

    assert response.status_code == 302
    assert_location(response, "/login")
    assert ("info", SIGN_IN_MESSAGE) in flashes(client)


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_signed_out_gets_redirect_not_404_for_a_missing_id(client, method):
    """Routes: guards run before the lookup, so a missing id still redirects."""
    response = client.open(delete_url(99999), method=method)

    assert response.status_code == 302
    assert_location(response, "/login")
    assert ("info", SIGN_IN_MESSAGE) in flashes(client)


def test_signed_out_post_deletes_nothing(client, expense, other_expense):
    """Done: a signed-out POST deletes nothing, even for an id that exists."""
    before = fetch_expenses()

    post_delete(client, expense["id"])
    post_delete(client, other_expense["id"])

    assert fetch_expenses() == before


def test_signed_out_get_deletes_nothing(client, expense):
    """Done: a signed-out GET deletes nothing."""
    before = fetch_expenses()

    client.get(delete_url(expense["id"]))

    assert fetch_expenses() == before


def test_signed_out_login_page_shows_the_message(client, expense):
    """Done: the redirect lands on /login showing the sign-in message."""
    response = client.get(delete_url(expense["id"]), follow_redirects=True)

    assert response.status_code == 200
    assert SIGN_IN_MESSAGE in html.unescape(response.get_data(as_text=True))


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_session_for_deleted_account_is_cleared_and_redirected(
    logged_in_client, user, expense, method
):
    """Routes: if the session's user no longer exists, clear it, flash, redirect."""
    _delete_user_row_only(user["id"])
    before = fetch_expenses()

    response = logged_in_client.open(delete_url(expense["id"]), method=method)

    assert response.status_code == 302
    assert_location(response, "/login")
    assert ("info", SIGN_IN_MESSAGE) in flashes(logged_in_client)
    with logged_in_client.session_transaction() as sess:
        assert "user_id" not in sess
    assert fetch_expenses() == before


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_session_for_deleted_account_gets_redirect_not_404_for_missing_id(
    logged_in_client, user, method
):
    """Routes: the missing-user guard also runs before the expense lookup."""
    _delete_user_row_only(user["id"])

    response = logged_in_client.open(delete_url(99999), method=method)

    assert response.status_code == 302
    assert_location(response, "/login")


# ------------------------------------------------------------------ #
# GET: the confirmation page                                          #
# ------------------------------------------------------------------ #


def test_get_renders_title_heading_and_subtitle(logged_in_client, expense):
    """Templates: title, heading 'Delete expense' and the subtitle."""
    response = logged_in_client.get(delete_url(expense["id"]))
    page = read(response)

    assert response.status_code == 200
    assert [e.text for e in page.elements if e.tag == "title"] == [
        "Delete expense · Spendly"
    ]
    assert [e.text for e in page.elements if e.tag == "h1"] == ["Delete expense"]
    assert SUBTITLE in page.text


def test_get_shows_amount_category_date_and_description(logged_in_client, expense):
    """Behaviour: the page shows the expense's ₹ amount, category, date and description."""
    page = read(logged_in_client.get(delete_url(expense["id"])))

    assert "₹250.00" in page.text
    assert "Food" in page.text
    assert short(expense["date"]) in page.text
    assert "Lunch" in page.text
    assert "No description" not in page.text
    assert "$" not in page.text


def test_get_shows_amount_with_indian_grouping(logged_in_client, user, add_expense):
    """Behaviour: the amount uses the |inr filter (rupees, Indian digit grouping)."""
    expense_id = add_expense(user["id"], 125000.5, "Bills", today_iso(), "Rent")

    page = read(logged_in_client.get(delete_url(expense_id)))

    assert "₹1,25,000.50" in page.text


def test_get_null_description_shows_no_description(logged_in_client, user, add_expense):
    """Done: an expense with no description shows 'No description' (not 'None')."""
    expense_id = add_expense(user["id"], 12.0, "Other", today_iso(), None)

    page = read(logged_in_client.get(delete_url(expense_id)))

    assert "No description" in page.text
    assert "None" not in page.text


def test_get_shows_the_question_and_the_warning_in_words(logged_in_client, expense):
    """Behaviour/accessibility: 'Delete this expense?' and 'This can't be undone.' as text."""
    page = read(logged_in_client.get(delete_url(expense["id"])))

    assert QUESTION in page.text
    assert WARNING in page.text


def test_get_has_one_post_form_to_the_same_url_with_a_delete_button(
    logged_in_client, expense
):
    """Templates: one POST form to the same URL with a 'Delete expense' button."""
    page = read(logged_in_client.get(delete_url(expense["id"])))

    forms = page.forms_posting_to(delete_url(expense["id"]))
    assert len(forms) == 1
    assert forms[0]["method"].upper() == "POST"
    assert page.buttons().count("Delete expense") == 1


def test_get_form_contains_no_id_or_user_id_fields(logged_in_client, expense):
    """Rules: the id comes from the URL and the owner from the session, not hidden fields."""
    page = read(logged_in_client.get(delete_url(expense["id"])))

    names = {i.get("name") for i in page.inputs}
    assert "id" not in names
    assert "user_id" not in names


def test_get_cancel_link_goes_to_profile_for_the_expense_date(
    logged_in_client, expense
):
    """Templates: Cancel links to /profile?start=<the expense's date>."""
    page = read(logged_in_client.get(delete_url(expense["id"])))

    cancel = [a for a in page.anchors(PROFILE_URL) if a.text == "Cancel"]
    assert len(cancel) == 1
    query = parse_qs(urlsplit(cancel[0].attrs["href"]).query)
    assert query == {"start": [expense["date"]]}


def test_cancel_link_returns_to_profile_and_the_expense_is_still_there(
    logged_in_client, expense
):
    """Done: following Cancel shows the profile with the expense still listed."""
    page = read(logged_in_client.get(delete_url(expense["id"])))
    cancel = [a for a in page.anchors(PROFILE_URL) if a.text == "Cancel"][0]

    response = logged_in_client.get(cancel.attrs["href"])
    profile = read(response)

    assert response.status_code == 200
    assert "Lunch" in profile.tokens
    assert fetch_ids() == [expense["id"]]


def test_get_deletes_nothing(logged_in_client, expense, other_expense):
    """Rules: a GET must never delete."""
    before = fetch_expenses()

    response = logged_in_client.get(delete_url(expense["id"]))

    assert response.status_code == 200
    assert fetch_expenses() == before
    assert ("success", SUCCESS_MESSAGE) not in flashes(logged_in_client)


def test_get_repeated_still_deletes_nothing(logged_in_client, expense):
    """Rules: reloading or prefetching the confirmation page many times is harmless."""
    before = fetch_expenses()

    for _ in range(3):
        assert logged_in_client.get(delete_url(expense["id"])).status_code == 200

    assert fetch_expenses() == before


def test_head_request_deletes_nothing(logged_in_client, expense):
    """Rules: HEAD (e.g. a link prefetcher) never deletes."""
    before = fetch_expenses()

    response = logged_in_client.head(delete_url(expense["id"]))

    assert response.status_code == 200
    assert fetch_expenses() == before


def test_expense_is_still_listed_on_profile_after_get(logged_in_client, expense):
    """Done: after opening the confirmation page the expense is still listed."""
    logged_in_client.get(delete_url(expense["id"]))

    profile = read(
        logged_in_client.get(PROFILE_URL, query_string={"start": expense["date"]})
    )

    assert "Lunch" in profile.tokens
    assert profile.value_after("Transactions") == "1"


def test_route_is_no_longer_the_step_9_stub(logged_in_client, expense):
    """Done: the route is a real page, not the 'coming in Step 9' placeholder."""
    body = logged_in_client.get(delete_url(expense["id"])).get_data(as_text=True)

    assert "coming in Step 9" not in body


def test_other_http_methods_are_not_allowed(logged_in_client, expense):
    """Routes: only GET and POST are supported (no DELETE/PUT shortcuts)."""
    before = fetch_expenses()

    assert logged_in_client.delete(delete_url(expense["id"])).status_code == 405
    assert logged_in_client.put(delete_url(expense["id"])).status_code == 405
    assert fetch_expenses() == before


# ------------------------------------------------------------------ #
# POST: success                                                       #
# ------------------------------------------------------------------ #


def test_post_deletes_the_row_and_redirects_to_profile_for_its_date(
    logged_in_client, expense
):
    """On success: 302 to url_for('profile', start=<expense date>) and the row is gone."""
    response = post_delete(logged_in_client, expense["id"])

    assert response.status_code == 302
    assert_location(response, PROFILE_URL, start=expense["date"])
    assert fetch_expenses() == []


def test_post_flashes_expense_deleted_as_success(logged_in_client, expense):
    """On success: flash 'Expense deleted.' with category success."""
    post_delete(logged_in_client, expense["id"])

    assert ("success", SUCCESS_MESSAGE) in flashes(logged_in_client)


def test_post_deletes_only_that_row(
    logged_in_client, user, expense, other_expense, add_expense
):
    """Only the one row: my other expenses and another user's are untouched."""
    sibling_id = add_expense(user["id"], 40.0, "Bills", days_ago_iso(5), "Sibling")
    sibling_before = fetch_expense(sibling_id)
    other_before = fetch_expense(other_expense["id"])

    post_delete(logged_in_client, expense["id"])

    assert sorted(fetch_ids()) == sorted([sibling_id, other_expense["id"]])
    assert fetch_expense(sibling_id) == sibling_before
    assert fetch_expense(other_expense["id"]) == other_before


def test_post_deletes_only_the_chosen_row_when_date_and_amount_match(
    logged_in_client, user, expense, add_expense
):
    """Done: a row with the same date and amount (different description) survives."""
    twin_id = add_expense(
        user["id"], expense["amount"], expense["category"], expense["date"], "Twin"
    )
    twin_before = fetch_expense(twin_id)

    post_delete(logged_in_client, expense["id"])

    assert fetch_ids() == [twin_id]
    assert fetch_expense(twin_id) == twin_before


def test_post_deletes_only_the_chosen_row_when_rows_are_identical(
    logged_in_client, user, add_expense
):
    """Only the one row: even a fully identical duplicate (same date, amount, text) stays."""
    first = add_expense(user["id"], 50.0, "Food", today_iso(), "Dup")
    second = add_expense(user["id"], 50.0, "Food", today_iso(), "Dup")

    post_delete(logged_in_client, second)

    assert fetch_ids() == [first]


def test_user_account_remains_after_delete(logged_in_client, user, expense):
    """Only the one row: the user account is never touched."""
    post_delete(logged_in_client, expense["id"])

    remaining = db.get_user_by_id(user["id"])
    assert remaining is not None
    assert remaining["email"] == user["email"]
    # ...and the session still works.
    assert logged_in_client.get(PROFILE_URL).status_code == 200


def test_profile_after_delete_shows_message_once_and_row_is_gone(
    logged_in_client, user, expense, add_expense
):
    """Done: 'Expense deleted.' shown once; the deleted expense is no longer listed."""
    add_expense(user["id"], 40.0, "Bills", expense["date"], "Water bill")

    first = read(post_delete(logged_in_client, expense["id"], follow_redirects=True))

    assert first.success_texts() == [SUCCESS_MESSAGE]
    assert "Lunch" not in first.tokens
    assert "Water bill" in first.tokens

    # Refreshing the profile page does not repeat the message.
    refresh = logged_in_client.get(PROFILE_URL, query_string={"start": expense["date"]})
    assert SUCCESS_MESSAGE not in html.unescape(refresh.get_data(as_text=True))
    assert fetch_ids(user["id"]) != []


def test_profile_totals_count_and_categories_are_updated(
    logged_in_client, user, expense, add_expense
):
    """Done: total, transaction count and category breakdown exclude the deleted expense."""
    add_expense(user["id"], 100.0, "Transport", expense["date"], "Bus")
    add_expense(user["id"], 50.0, "Transport", expense["date"], "Metro")

    before = read(
        logged_in_client.get(PROFILE_URL, query_string={"start": expense["date"]})
    )
    assert before.value_after("Total spent") == "₹400.00"
    assert before.value_after("Transactions") == "3"
    assert before.value_after("Top category") == "Food"

    after = read(post_delete(logged_in_client, expense["id"], follow_redirects=True))

    assert after.value_after("Total spent") == "₹150.00"
    assert after.value_after("Transactions") == "2"
    assert after.value_after("Top category") == "Transport"
    assert "Food" not in after.tokens
    assert "Lunch" not in after.tokens


def test_top_category_updates_when_the_leading_category_is_deleted(
    logged_in_client, user, add_expense
):
    """Done: the category breakdown no longer includes a deleted expense's category."""
    big = add_expense(user["id"], 500.0, "Shopping", today_iso(), "Shoes")
    add_expense(user["id"], 20.0, "Food", today_iso(), "Tea")

    page = read(post_delete(logged_in_client, big, follow_redirects=True))

    assert page.value_after("Top category") == "Food"
    assert "Shopping" not in page.tokens
    assert page.value_after("Total spent") == "₹20.00"


def test_deleting_the_only_expense_of_a_day_shows_the_empty_state(
    logged_in_client, expense
):
    """Done: deleting the only expense of that day leaves the profile's empty state."""
    page = read(post_delete(logged_in_client, expense["id"], follow_redirects=True))

    assert page.success_texts() == [SUCCESS_MESSAGE]
    assert page.value_after("Transactions") == "0"
    assert page.value_after("Total spent") == "₹0.00"
    assert page.value_after("Top category") == "—"
    assert page.anchors_matching(DELETE_LINK_PATTERN) == []
    assert "Lunch" not in page.tokens


def test_post_with_expenses_on_other_days_leaves_them_listed(
    logged_in_client, user, expense, add_expense
):
    """Only the one row: an expense on a different day is still there afterwards."""
    other_day = add_expense(user["id"], 70.0, "Health", days_ago_iso(8), "Checkup")

    post_delete(logged_in_client, expense["id"])

    assert fetch_ids() == [other_day]
    profile = read(
        logged_in_client.get(PROFILE_URL, query_string={"start": days_ago_iso(8)})
    )
    assert "Checkup" in profile.tokens


def test_post_from_the_confirmation_form_works_end_to_end(logged_in_client, expense):
    """Done: GET the page, submit its form as a browser would, the row is deleted."""
    page = read(logged_in_client.get(delete_url(expense["id"])))
    form = page.forms_posting_to(delete_url(expense["id"]))[0]
    assert fetch_ids() == [expense["id"]]

    response = logged_in_client.post(form["action"], follow_redirects=True)

    assert response.status_code == 200
    assert fetch_expenses() == []


def test_each_user_deletes_only_their_own_expense(
    app, logged_in_client, expense, other_expense, second_user
):
    """Isolation: user B can delete B's row; A's row is a 404 for B and stays."""
    other = app.test_client()
    with other.session_transaction() as sess:
        sess["user_id"] = second_user["id"]
        sess["user_name"] = second_user["name"]

    assert post_delete(other, expense["id"]).status_code == 404
    assert fetch_ids() == sorted([expense["id"], other_expense["id"]])

    response = post_delete(other, other_expense["id"])
    assert response.status_code == 302
    assert fetch_ids() == [expense["id"]]


# ------------------------------------------------------------------ #
# 404: missing, foreign and already-deleted ids                       #
# ------------------------------------------------------------------ #


def test_get_missing_id_is_404(logged_in_client):
    """Done: /expenses/99999/delete returns 404 for GET."""
    assert logged_in_client.get(delete_url(99999)).status_code == 404


def test_post_missing_id_is_404_and_deletes_nothing(logged_in_client, expense):
    """Done: /expenses/99999/delete returns 404 for POST and nothing is removed."""
    before = fetch_expenses()

    response = post_delete(logged_in_client, 99999)

    assert response.status_code == 404
    assert fetch_expenses() == before


def test_get_other_users_expense_is_404_and_leaks_nothing(
    logged_in_client, other_expense
):
    """Ownership: another user's expense gives 404 on GET, not 403 and not the page."""
    response = logged_in_client.get(delete_url(other_expense["id"]))
    body = response.get_data(as_text=True)

    assert response.status_code == 404
    assert "Secret shoes" not in body
    assert "999" not in body
    assert QUESTION not in body


def test_post_other_users_expense_is_404_and_it_stays(logged_in_client, other_expense):
    """Ownership: a POST to another user's expense gives 404 and keeps B's row."""
    before = fetch_expense(other_expense["id"])

    response = post_delete(logged_in_client, other_expense["id"])

    assert response.status_code == 404
    assert fetch_expense(other_expense["id"]) == before


def test_404_does_not_flash_a_success_message(logged_in_client, other_expense):
    """Ownership: a rejected delete never says 'Expense deleted.'"""
    post_delete(logged_in_client, other_expense["id"])
    post_delete(logged_in_client, 99999)

    assert ("success", SUCCESS_MESSAGE) not in flashes(logged_in_client)


def test_foreign_and_missing_ids_look_identical(logged_in_client, other_expense):
    """Ownership: the two 404 cases don't reveal which ids exist (GET and POST)."""
    missing_id = other_expense["id"] + 1000

    foreign_get = logged_in_client.get(delete_url(other_expense["id"]))
    missing_get = logged_in_client.get(delete_url(missing_id))
    foreign_post = post_delete(logged_in_client, other_expense["id"])
    missing_post = post_delete(logged_in_client, missing_id)

    assert foreign_get.status_code == missing_get.status_code == 404
    assert foreign_get.get_data() == missing_get.get_data()
    assert foreign_post.status_code == missing_post.status_code == 404
    assert foreign_post.get_data() == missing_post.get_data()


def test_second_post_for_the_same_id_is_404_and_changes_nothing(
    logged_in_client, user, expense, add_expense
):
    """Already deleted: a repeated POST (double click, back button) is 404, no change."""
    keeper = add_expense(user["id"], 40.0, "Bills", expense["date"], "Keeper")

    assert post_delete(logged_in_client, expense["id"]).status_code == 302
    before = fetch_expenses()

    second = post_delete(logged_in_client, expense["id"])

    assert second.status_code == 404
    assert fetch_expenses() == before
    assert fetch_ids() == [keeper]


def test_get_after_delete_is_404(logged_in_client, expense):
    """Already deleted: the confirmation page for a removed expense is 404."""
    post_delete(logged_in_client, expense["id"])

    assert logged_in_client.get(delete_url(expense["id"])).status_code == 404


def test_non_integer_id_is_404(logged_in_client, expense):
    """Routes: <int:id> means a non-numeric id never matches and nothing is deleted."""
    before = fetch_expenses()

    assert logged_in_client.get("/expenses/abc/delete").status_code == 404
    assert logged_in_client.post("/expenses/abc/delete").status_code == 404
    assert fetch_expenses() == before


# ------------------------------------------------------------------ #
# Ignored form fields                                                 #
# ------------------------------------------------------------------ #


def test_extra_user_id_and_id_fields_are_ignored(
    logged_in_client, user, expense, other_expense, second_user
):
    """Done: extra user_id and id fields still delete only the expense in the URL."""
    other_before = fetch_expense(other_expense["id"])

    response = post_delete(
        logged_in_client,
        expense["id"],
        data={"user_id": str(second_user["id"]), "id": str(other_expense["id"])},
    )

    assert response.status_code == 302
    assert_location(response, PROFILE_URL, start=expense["date"])
    assert fetch_ids() == [other_expense["id"]]
    assert fetch_expense(other_expense["id"]) == other_before


def test_user_id_field_cannot_be_used_to_delete_someone_elses_expense(
    logged_in_client, user, other_expense
):
    """Ownership: posting my own user_id for B's expense still gives 404 and keeps it."""
    before = fetch_expense(other_expense["id"])

    response = post_delete(
        logged_in_client,
        other_expense["id"],
        data={"user_id": str(user["id"]), "id": str(other_expense["id"])},
    )

    assert response.status_code == 404
    assert fetch_expense(other_expense["id"]) == before


def test_arbitrary_form_fields_have_no_effect(logged_in_client, expense):
    """Request body is ignored: other fields (amount, category, date) change nothing else."""
    response = post_delete(
        logged_in_client,
        expense["id"],
        data={"amount": "1", "category": "Bills", "date": "2000-01-01"},
    )

    assert response.status_code == 302
    assert_location(response, PROFILE_URL, start=expense["date"])
    assert fetch_expenses() == []


# ------------------------------------------------------------------ #
# Security: escaping                                                  #
# ------------------------------------------------------------------ #


def test_script_description_is_escaped_on_the_confirmation_page(
    logged_in_client, user, add_expense
):
    """Done: <script>alert(1)</script> appears as plain text on the confirmation page."""
    expense_id = add_expense(user["id"], 5.0, "Food", today_iso(), SCRIPT)

    response = logged_in_client.get(delete_url(expense_id))
    body = response.get_data(as_text=True)

    assert SCRIPT not in body
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in body
    assert SCRIPT in read(response).tokens


def test_script_description_is_escaped_on_the_profile_page(
    logged_in_client, user, add_expense
):
    """Done: <script>alert(1)</script> appears as plain text on the profile page."""
    add_expense(user["id"], 5.0, "Food", today_iso(), SCRIPT)

    response = logged_in_client.get(PROFILE_URL)
    body = response.get_data(as_text=True)

    assert SCRIPT not in body
    assert SCRIPT in read(response).tokens


def test_sql_looking_description_is_plain_text_and_delete_still_works(
    logged_in_client, user, add_expense
):
    """Security: SQL-looking text in the row is only data; the table survives a delete."""
    text = "'); DROP TABLE expenses; --"
    victim = add_expense(user["id"], 5.0, "Food", today_iso(), text)
    keeper = add_expense(user["id"], 6.0, "Food", today_iso(), "Keeper")

    page = read(logged_in_client.get(delete_url(victim)))
    assert text in page.tokens

    post_delete(logged_in_client, victim)

    assert fetch_ids() == [keeper]  # table still exists


# ------------------------------------------------------------------ #
# Profile page: Delete links                                          #
# ------------------------------------------------------------------ #


def test_profile_has_a_delete_link_on_every_row_pointing_at_that_row(
    logged_in_client, user, add_expense
):
    """Every row has an icon-only link to /expenses/<that row's id>/delete."""
    ids = [
        add_expense(user["id"], 10.0 + n, "Food", today_iso(), f"Item {n}")
        for n in range(3)
    ]

    links = read(logged_in_client.get(PROFILE_URL)).anchors_matching(
        DELETE_LINK_PATTERN
    )

    assert sorted(href_path(a) for a in links) == sorted(delete_url(i) for i in ids)
    # A trash icon with no visible text: the name comes from aria-label.
    assert [a.text for a in links] == [""] * 3
    assert all(a.attrs.get("aria-label") for a in links)


def test_profile_delete_link_count_matches_the_visible_rows(
    logged_in_client, user, add_expense
):
    """Done: with more than 10 transactions, the 10 shown rows each get one Delete link."""
    ids = [
        add_expense(user["id"], 5.0, "Food", today_iso(), f"Item {n}")
        for n in range(12)
    ]

    links = read(logged_in_client.get(PROFILE_URL)).anchors_matching(
        DELETE_LINK_PATTERN
    )
    hrefs = [href_path(a) for a in links]

    assert len(hrefs) == 10
    assert len(set(hrefs)) == 10
    assert set(hrefs) <= {delete_url(i) for i in ids}


def test_profile_delete_link_sits_beside_the_edit_link(
    logged_in_client, user, add_expense
):
    """Done: each row has exactly one Delete and one Edit link."""
    expense_id = add_expense(user["id"], 10.0, "Food", today_iso(), "Lunch")

    page = read(logged_in_client.get(PROFILE_URL))

    assert [href_path(a) for a in page.anchors_matching(DELETE_LINK_PATTERN)] == [
        delete_url(expense_id)
    ]
    assert [a.attrs["href"] for a in page.anchors_matching(r"/expenses/\d+/edit")] == [
        f"/expenses/{expense_id}/edit"
    ]


def test_profile_delete_links_have_a_distinguishing_aria_label(
    logged_in_client, user, add_expense
):
    """Accessibility: 'Delete expense: <description or category>' on each link."""
    with_description = add_expense(user["id"], 10.0, "Food", today_iso(), "Lunch")
    without_description = add_expense(user["id"], 20.0, "Bills", today_iso(), None)

    links = read(logged_in_client.get(PROFILE_URL)).anchors_matching(
        DELETE_LINK_PATTERN
    )
    labels = {href_path(a): a.attrs.get("aria-label") for a in links}

    assert labels[delete_url(with_description)] == "Delete expense: Lunch"
    assert labels[delete_url(without_description)] == "Delete expense: Bills"
    assert len(set(labels.values())) == len(labels)


def test_profile_delete_link_opens_the_confirmation_page(
    logged_in_client, user, add_expense
):
    """Done: following a row's Delete link shows that expense's confirmation page."""
    expense_id = add_expense(user["id"], 77.0, "Health", today_iso(), "Pharmacy")
    link = read(logged_in_client.get(PROFILE_URL)).anchors_matching(
        DELETE_LINK_PATTERN
    )[0]

    response = logged_in_client.get(link.attrs["href"])
    page = read(response)

    assert response.status_code == 200
    assert page.forms_posting_to(f"{delete_url(expense_id)}?period=today")
    assert "₹77.00" in page.text
    assert "Pharmacy" in page.text
    assert fetch_ids() == [expense_id]  # following the link deleted nothing


def test_profile_delete_link_is_a_plain_link_not_a_deleting_form(
    logged_in_client, user, add_expense
):
    """Templates: the profile never posts to a delete URL directly (confirmation first)."""
    add_expense(user["id"], 10.0, "Food", today_iso(), "Lunch")

    page = read(logged_in_client.get(PROFILE_URL))

    assert [
        f
        for f in page.forms
        if re.fullmatch(DELETE_LINK_PATTERN, urlsplit(f.get("action", "")).path)
    ] == []


def test_profile_without_transactions_has_no_delete_links(logged_in_client):
    """Empty state: no rows, so no Delete links."""
    page = read(logged_in_client.get(PROFILE_URL))

    assert page.anchors_matching(DELETE_LINK_PATTERN) == []


def test_profile_does_not_show_delete_links_for_other_users_expenses(
    logged_in_client, expense, other_expense
):
    """Ownership: only my own expenses get Delete links on my profile."""
    page = read(logged_in_client.get(PROFILE_URL, query_string={"period": "month"}))

    hrefs = [href_path(a) for a in page.anchors_matching(DELETE_LINK_PATTERN)]
    assert delete_url(expense["id"]) in hrefs
    assert delete_url(other_expense["id"]) not in hrefs


# ------------------------------------------------------------------ #
# Returning to the profile view the user came from                    #
# ------------------------------------------------------------------ #


@pytest.mark.parametrize(
    "view",
    [
        {"period": "today"},
        {"period": "week"},
        {"period": "month"},
        {"start": days_ago_iso(20), "end": today_iso()},
        {"start": today_iso(), "end": today_iso()},
    ],
)
def test_delete_returns_to_the_view_the_user_came_from(
    logged_in_client, user, add_expense, view
):
    """Profile -> icon -> confirmation -> the same filter, other rows still listed."""
    add_expense(user["id"], 10.0, "Food", today_iso(), "Keep me")
    doomed = add_expense(user["id"], 20.0, "Bills", today_iso(), "Remove me")

    profile = read(logged_in_client.get(PROFILE_URL, query_string=view))
    link = profile.anchors(delete_url(doomed))[0]
    confirmation = read(logged_in_client.get(link.attrs["href"]))
    action = next(
        f["action"]
        for f in confirmation.forms
        if urlsplit(f.get("action", "")).path == delete_url(doomed)
    )
    response = logged_in_client.post(action)

    assert_location(response, PROFILE_URL, **view)
    after = read(logged_in_client.get(response.headers["Location"]))
    assert "Keep me" in after.tokens
    assert "Remove me" not in after.tokens


@pytest.mark.parametrize(
    "query, expected",
    [
        ("period=week", "/profile?period=week"),
        ("period=month", "/profile?period=month"),
        (
            "start=2026-12-01&end=2026-12-05",
            "/profile?start=2026-12-01&end=2026-12-05",
        ),
        # No valid view: the expense's own day, and never another site.
        ("start=abc", None),
        ("next=https://evil.example", None),
    ],
)
def test_cancel_returns_to_the_view_the_user_came_from(
    logged_in_client, expense, query, expected
):
    """Cancel keeps the filter too, ignores bad input, and deletes nothing."""
    page = read(logged_in_client.get(f"{delete_url(expense['id'])}?{query}"))

    cancel = [a for a in page.elements if a.tag == "a" and a.text == "Cancel"]
    expected = expected or f"/profile?start={expense['date']}"
    assert [a.attrs["href"] for a in cancel] == [expected]
    assert fetch_ids() == [expense["id"]]


@pytest.mark.parametrize(
    "query",
    [
        {"start": "abc"},
        {"start": "2026-02-30"},
        {"start": "2026-12-05", "end": "2026-12-01"},
        {"next": "https://evil.example"},
    ],
)
def test_delete_without_a_valid_view_returns_to_the_expense_date(
    logged_in_client, expense, query
):
    """Bad dates and unknown parameters are dropped, never passed on."""
    response = logged_in_client.post(delete_url(expense["id"]), query_string=query)

    assert_location(response, PROFILE_URL, start=expense["date"])
    assert fetch_ids() == []


# ------------------------------------------------------------------ #
# db.remove_expense()                                                 #
# ------------------------------------------------------------------ #


def test_remove_expense_returns_true_and_deletes_the_row(user, expense):
    """db helper: a matching row is deleted and True is returned."""
    result = db.remove_expense(expense["id"], user["id"])

    assert result is True
    assert fetch_expenses() == []


def test_remove_expense_returns_false_for_a_missing_id(user, expense):
    """db helper: an id that doesn't exist gives False and removes nothing."""
    before = fetch_expenses()

    result = db.remove_expense(99999, user["id"])

    assert result is False
    assert fetch_expenses() == before


def test_remove_expense_returns_false_for_another_users_expense(
    user, second_user, expense
):
    """db helper: the user_id filter means nothing matches, so False and the row stays."""
    before = fetch_expenses()

    result = db.remove_expense(expense["id"], second_user["id"])

    assert result is False
    assert fetch_expenses() == before


def test_remove_expense_touches_only_the_one_row(user, expense, add_expense):
    """db helper: the WHERE clause limits the delete to the given id."""
    sibling_id = add_expense(user["id"], 40.0, "Bills", expense["date"], "Sibling")
    sibling_before = fetch_expense(sibling_id)

    db.remove_expense(expense["id"], user["id"])

    assert fetch_ids() == [sibling_id]
    assert fetch_expense(sibling_id) == sibling_before


def test_remove_expense_twice_returns_false_the_second_time(user, expense):
    """db helper: a repeat call for an already-deleted id is False."""
    assert db.remove_expense(expense["id"], user["id"]) is True
    assert db.remove_expense(expense["id"], user["id"]) is False


def test_remove_expense_leaves_the_user_row(user, expense):
    """db helper: removing an expense never removes the user."""
    db.remove_expense(expense["id"], user["id"])

    assert db.get_user_by_id(user["id"]) is not None


def test_remove_expense_is_not_fooled_by_sql_looking_ids(user, expense):
    """db helper: parameterised, so SQL-looking input matches no row and drops nothing."""
    before = fetch_expenses()

    assert db.remove_expense("1 OR 1=1", user["id"]) is False
    assert fetch_expenses() == before


# ------------------------------------------------------------------ #
# Rules: no SQL in app.py                                             #
# ------------------------------------------------------------------ #


def test_app_py_contains_no_sql_keywords():
    """Rules: no DB logic in the route. `grep -nE "SELECT|INSERT|UPDATE|DELETE" app.py` finds nothing."""
    source = (Path(__file__).resolve().parent.parent / "app.py").read_text(
        encoding="utf-8"
    )
    matches = [
        f"{number}: {line}"
        for number, line in enumerate(source.splitlines(), start=1)
        if re.search(r"SELECT|INSERT|UPDATE|DELETE", line)
    ]

    assert matches == []
