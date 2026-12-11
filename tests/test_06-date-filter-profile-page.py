"""Tests for Step 6: custom date-range filter on GET /profile.

Behaviour under test comes from .claude/specs/06-date-filter-profile-page.md
("Filter behaviour" and "Definition of done"). Custom-range tests use fixed
December 2026 dates; preset/default ("Today") tests use dates relative to
date.today(), so nothing depends on the real clock being 11 Dec 2026.
"""

import html as html_lib
import os
import re
from datetime import date, timedelta

import pytest

import database.db as db

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

FORMAT_ERROR = "Enter dates as YYYY-MM-DD."
ORDER_ERROR = "Start date must be on or before the end date."

# (date, category, amount, description) mirroring the spec's demo data.
DEMO_EXPENSES = [
    ("2026-12-01", "Bills", 1850.00, "desc-bills-01"),
    ("2026-12-03", "Food", 320.50, "desc-food-03"),
    ("2026-12-05", "Transport", 150.00, "desc-transport-05"),
    ("2026-12-08", "Health", 499.00, "desc-health-08"),
    ("2026-12-11", "Entertainment", 649.00, "desc-entertainment-11"),
    ("2026-12-11", "Shopping", 1299.00, "desc-shopping-11"),
    ("2026-12-11", "Food", 240.00, "desc-food-11"),
    ("2026-12-11", "Other", 100.00, "desc-other-11"),
]
DEMO_DESCRIPTIONS = [row[3] for row in DEMO_EXPENSES]


# ------------------------------------------------------------------ #
# Fixtures and helpers                                                #
# ------------------------------------------------------------------ #


@pytest.fixture
def demo_expenses(user, add_expense):
    """The spec's eight December 2026 expenses for `user`."""
    return [
        add_expense(user["id"], amount, category, on, description)
        for on, category, amount, description in DEMO_EXPENSES
    ]


@pytest.fixture
def today_expenses(user, add_expense):
    """Expenses relative to today: today, 3 days ago and 40 days ago."""
    today = date.today()
    add_expense(user["id"], 777.00, "Food", today.isoformat(), "row-today")
    add_expense(
        user["id"],
        333.00,
        "Bills",
        (today - timedelta(days=3)).isoformat(),
        "row-three-days-ago",
    )
    add_expense(
        user["id"],
        111.00,
        "Other",
        (today - timedelta(days=40)).isoformat(),
        "row-forty-days-ago",
    )


@pytest.fixture
def other_user(app):
    """A second registered user."""
    password = "password456"
    user_id = db.create_user("Other Person", "other@example.com", password)
    return {
        "id": user_id,
        "name": "Other Person",
        "email": "other@example.com",
        "password": password,
    }


def sign_in(client, account):
    with client.session_transaction() as sess:
        sess.clear()
        sess["user_id"] = account["id"]
        sess["user_name"] = account["name"]


def get_profile(client, **params):
    """GET /profile with the given query params; returns (response, html)."""
    response = client.get("/profile", query_string=params)
    return response, response.get_data(as_text=True)


def stat(page, label):
    """The text of the stat tile with this label (Total spent, ...)."""
    match = re.search(
        r'<p class="stat-label">\s*'
        + re.escape(label)
        + r'\s*</p>\s*<p class="stat-value">\s*(.*?)\s*</p>',
        page,
        re.S,
    )
    assert match, f"stat tile {label!r} not found"
    return html_lib.unescape(match.group(1))


def preset_links(page):
    """List of (attributes, label) for the links inside the period nav."""
    nav = re.search(r'<nav class="period-filter"[^>]*>(.*?)</nav>', page, re.S)
    assert nav, "period filter nav not found"
    return [
        (attrs, text.strip())
        for attrs, text in re.findall(r"<a\b([^>]*)>(.*?)</a>", nav.group(1), re.S)
    ]


def active_presets(page):
    return [
        text
        for attrs, text in preset_links(page)
        if "period-filter-link--active" in attrs
    ]


def aria_current_presets(page):
    return [text for attrs, text in preset_links(page) if "aria-current" in attrs]


def input_tag(page, input_id):
    match = re.search(r'<input\b[^>]*\bid="' + input_id + r'"[^>]*>', page, re.S)
    assert match, f"input #{input_id} not found"
    return match.group(0)


def input_value(page, input_id):
    tag = input_tag(page, input_id)
    match = re.search(r'\bvalue="([^"]*)"', tag)
    assert match, f"input #{input_id} has no value attribute"
    return html_lib.unescape(match.group(1))


def clear_link(page):
    return re.search(r'<a\b[^>]*href="/profile"[^>]*>\s*Clear\s*</a>', page)


def error_message(page):
    """(attributes, text) of the date-range error paragraph, or None."""
    match = re.search(r"<p\b([^>]*date-range-error[^>]*)>(.*?)</p>", page, re.S)
    if not match:
        return None
    return match.group(1), html_lib.unescape(match.group(2)).strip()


def table_row_count(page):
    return page.count('class="txn-date"')


def snapshot():
    """Every row of the expenses and users tables, for before/after checks."""
    conn = db.get_db()
    try:
        expenses = [
            tuple(r) for r in conn.execute("SELECT * FROM expenses ORDER BY id")
        ]
        users = [tuple(r) for r in conn.execute("SELECT * FROM users ORDER BY id")]
        return expenses, users
    finally:
        conn.close()


# ------------------------------------------------------------------ #
# Custom range: totals, count, top category, caption                  #
# ------------------------------------------------------------------ #


@pytest.mark.parametrize(
    "start, end, total, count, top, caption",
    [
        (
            "2026-12-01",
            "2026-12-05",
            "₹2,320.50",
            "3",
            "Bills",
            "from 01 Dec 2026 to 05 Dec 2026",
        ),
        ("2026-12-08", "2026-12-08", "₹499.00", "1", "Health", "on 08 Dec 2026"),
        (
            "2026-12-01",
            "2026-12-11",
            "₹5,107.50",
            "8",
            "Bills",
            "from 01 Dec 2026 to 11 Dec 2026",
        ),
    ],
    ids=["dec-1-to-5", "single-day-dec-8", "dec-1-to-11-all"],
)
def test_custom_range_stats_and_caption(
    logged_in_client, demo_expenses, start, end, total, count, top, caption
):
    response, page = get_profile(logged_in_client, start=start, end=end)

    assert response.status_code == 200
    assert stat(page, "Total spent") == total
    assert stat(page, "Transactions") == count
    assert stat(page, "Top category") == top
    assert f"Showing expenses {caption}" in page
    assert error_message(page) is None


def test_custom_range_table_lists_only_rows_in_range(logged_in_client, demo_expenses):
    _, page = get_profile(logged_in_client, start="2026-12-01", end="2026-12-05")

    for description in ("desc-bills-01", "desc-food-03", "desc-transport-05"):
        assert description in page
    for description in DEMO_DESCRIPTIONS[3:]:
        assert description not in page
    assert table_row_count(page) == 3


def test_custom_range_table_dates_use_short_date_format(
    logged_in_client, demo_expenses
):
    _, page = get_profile(logged_in_client, start="2026-12-01", end="2026-12-05")

    assert "01 Dec 2026" in page
    assert "03 Dec 2026" in page
    assert "05 Dec 2026" in page


def test_custom_range_category_breakdown_matches_range(logged_in_client, demo_expenses):
    _, page = get_profile(logged_in_client, start="2026-12-01", end="2026-12-05")

    breakdown = page[page.index('class="category-list"') :]
    assert "Bills" in breakdown
    assert "₹1,850.00" in breakdown
    assert "Food" in breakdown
    assert "Transport" in breakdown
    # Categories that only exist outside the range are not listed.
    assert "Health" not in breakdown
    assert "Shopping" not in breakdown


def test_custom_range_all_four_expenses_on_same_day(logged_in_client, demo_expenses):
    _, page = get_profile(logged_in_client, start="2026-12-11", end="2026-12-11")

    assert stat(page, "Total spent") == "₹2,288.00"
    assert stat(page, "Transactions") == "4"
    assert stat(page, "Top category") == "Shopping"
    assert "on 11 Dec 2026" in page


def test_custom_range_uses_indian_digit_grouping(logged_in_client, user, add_expense):
    add_expense(user["id"], 1234567.00, "Shopping", "2026-12-04", "big-purchase")

    _, page = get_profile(logged_in_client, start="2026-12-01", end="2026-12-05")

    assert stat(page, "Total spent") == "₹12,34,567.00"


# ------------------------------------------------------------------ #
# Inclusive boundaries                                                #
# ------------------------------------------------------------------ #


def test_range_includes_rows_on_start_and_end_dates(logged_in_client, demo_expenses):
    # 12-03 is exactly the start, 12-08 exactly the end.
    _, page = get_profile(logged_in_client, start="2026-12-03", end="2026-12-08")

    assert "desc-food-03" in page
    assert "desc-health-08" in page
    assert "desc-transport-05" in page
    assert stat(page, "Transactions") == "3"
    assert stat(page, "Total spent") == "₹969.50"


def test_range_excludes_days_just_outside(logged_in_client, demo_expenses):
    # 12-01 is outside the start (12-02) and 12-08 outside the end (12-07).
    _, page = get_profile(logged_in_client, start="2026-12-02", end="2026-12-07")

    assert "desc-bills-01" not in page
    assert "desc-health-08" not in page
    assert stat(page, "Transactions") == "2"
    assert stat(page, "Total spent") == "₹470.50"


def test_range_with_both_ends_on_expense_dates_is_inclusive(
    logged_in_client, demo_expenses
):
    _, page = get_profile(logged_in_client, start="2026-12-03", end="2026-12-05")

    assert "desc-food-03" in page
    assert "desc-transport-05" in page
    assert stat(page, "Transactions") == "2"


# ------------------------------------------------------------------ #
# Single date                                                         #
# ------------------------------------------------------------------ #


def test_only_start_shows_just_that_day(logged_in_client, demo_expenses):
    response, page = get_profile(logged_in_client, start="2026-12-08")

    assert response.status_code == 200
    assert stat(page, "Total spent") == "₹499.00"
    assert stat(page, "Transactions") == "1"
    assert stat(page, "Top category") == "Health"
    assert "Showing expenses on 08 Dec 2026" in page
    assert active_presets(page) == []


def test_only_end_shows_just_that_day(logged_in_client, demo_expenses):
    response, page = get_profile(logged_in_client, end="2026-12-11")

    assert response.status_code == 200
    assert stat(page, "Total spent") == "₹2,288.00"
    assert stat(page, "Transactions") == "4"
    assert stat(page, "Top category") == "Shopping"
    assert "Showing expenses on 11 Dec 2026" in page
    assert active_presets(page) == []


def test_start_with_empty_end_matches_start_only(logged_in_client, demo_expenses):
    response, page = get_profile(logged_in_client, start="2026-12-08", end="")
    _, start_only_page = get_profile(logged_in_client, start="2026-12-08")

    assert response.status_code == 200
    assert stat(page, "Total spent") == "₹499.00"
    assert stat(page, "Transactions") == "1"
    assert stat(page, "Top category") == "Health"
    assert "Showing expenses on 08 Dec 2026" in page
    assert active_presets(page) == []
    assert stat(page, "Total spent") == stat(start_only_page, "Total spent")


def test_empty_start_with_end_shows_just_end_day(logged_in_client, demo_expenses):
    response, page = get_profile(logged_in_client, start="", end="2026-12-11")

    assert response.status_code == 200
    assert stat(page, "Transactions") == "4"
    assert "Showing expenses on 11 Dec 2026" in page


@pytest.mark.parametrize("period", ["today", "week", "month"])
def test_single_date_ignores_period(logged_in_client, demo_expenses, period):
    response, page = get_profile(logged_in_client, start="2026-12-08", period=period)

    assert response.status_code == 200
    assert stat(page, "Total spent") == "₹499.00"
    assert "on 08 Dec 2026" in page
    assert active_presets(page) == []


# ------------------------------------------------------------------ #
# Empty ranges                                                        #
# ------------------------------------------------------------------ #


def test_empty_single_day_shows_empty_state_without_error(
    logged_in_client, demo_expenses
):
    response, page = get_profile(logged_in_client, start="2026-12-02", end="2026-12-02")

    assert response.status_code == 200
    assert stat(page, "Total spent") == "₹0.00"
    assert stat(page, "Transactions") == "0"
    assert stat(page, "Top category") == "—"
    assert "No expenses on 02 Dec 2026" in page
    assert "No spending to break down" in page
    assert table_row_count(page) == 0
    assert error_message(page) is None


def test_empty_range_empty_state_wording(logged_in_client, demo_expenses):
    response, page = get_profile(logged_in_client, start="2026-12-12", end="2026-12-20")

    assert response.status_code == 200
    assert "No expenses from 12 Dec 2026 to 20 Dec 2026" in page
    assert stat(page, "Transactions") == "0"


def test_future_dates_are_allowed_and_match_nothing(logged_in_client, demo_expenses):
    response, page = get_profile(logged_in_client, start="2099-01-01", end="2099-12-31")

    assert response.status_code == 200
    assert stat(page, "Transactions") == "0"
    assert error_message(page) is None


def test_far_past_to_far_future_range_matches_everything(
    logged_in_client, demo_expenses
):
    response, page = get_profile(logged_in_client, start="1990-01-01", end="2099-12-31")

    assert response.status_code == 200
    assert stat(page, "Transactions") == "8"
    assert stat(page, "Total spent") == "₹5,107.50"


def test_user_with_no_expenses_gets_empty_state_for_custom_range(logged_in_client):
    response, page = get_profile(logged_in_client, start="2026-12-01", end="2026-12-05")

    assert response.status_code == 200
    assert stat(page, "Total spent") == "₹0.00"
    assert "No expenses from 01 Dec 2026 to 05 Dec 2026" in page


# ------------------------------------------------------------------ #
# Custom range overrides period                                       #
# ------------------------------------------------------------------ #


@pytest.mark.parametrize("period", ["today", "week", "month", "bogus"])
def test_custom_range_overrides_period(
    logged_in_client, demo_expenses, today_expenses, period
):
    response, page = get_profile(
        logged_in_client, start="2026-12-01", end="2026-12-05", period=period
    )

    assert response.status_code == 200
    assert stat(page, "Total spent") == "₹2,320.50"
    assert "from 01 Dec 2026 to 05 Dec 2026" in page
    assert "row-today" not in page
    assert active_presets(page) == []


# ------------------------------------------------------------------ #
# No custom range: presets and defaults                               #
# ------------------------------------------------------------------ #


def test_no_query_string_defaults_to_today(logged_in_client, today_expenses):
    response, page = get_profile(logged_in_client)

    assert response.status_code == 200
    assert active_presets(page) == ["Today"]
    assert aria_current_presets(page) == ["Today"]
    assert "row-today" in page
    assert "row-three-days-ago" not in page
    assert stat(page, "Total spent") == "₹777.00"
    assert "Showing expenses today" in page
    assert error_message(page) is None


def test_both_empty_behaves_like_today(logged_in_client, today_expenses):
    response, page = get_profile(logged_in_client, start="", end="")

    assert response.status_code == 200
    assert active_presets(page) == ["Today"]
    assert "row-today" in page
    assert "row-three-days-ago" not in page
    assert error_message(page) is None
    assert clear_link(page) is None


def test_both_empty_still_honours_period_preset(logged_in_client, today_expenses):
    response, page = get_profile(logged_in_client, start="", end="", period="week")

    assert response.status_code == 200
    assert active_presets(page) == ["Last week"]
    assert "row-three-days-ago" in page


def test_week_preset_still_works(logged_in_client, today_expenses):
    response, page = get_profile(logged_in_client, period="week")

    assert response.status_code == 200
    assert active_presets(page) == ["Last week"]
    assert aria_current_presets(page) == ["Last week"]
    assert "row-today" in page
    assert "row-three-days-ago" in page
    assert "row-forty-days-ago" not in page
    assert "Showing expenses in the last 7 days" in page


def test_month_preset_still_works(logged_in_client, today_expenses):
    response, page = get_profile(logged_in_client, period="month")

    assert response.status_code == 200
    assert active_presets(page) == ["Last month"]
    assert "row-today" in page
    assert "row-three-days-ago" in page
    assert "row-forty-days-ago" not in page


def test_unknown_period_falls_back_to_today(logged_in_client, today_expenses):
    response, page = get_profile(logged_in_client, period="decade")

    assert response.status_code == 200
    assert active_presets(page) == ["Today"]
    assert "row-three-days-ago" not in page
    assert error_message(page) is None


# ------------------------------------------------------------------ #
# Filter UI: highlighting, Clear link, pre-filled inputs, form markup #
# ------------------------------------------------------------------ #


def test_no_preset_highlighted_during_custom_range(logged_in_client, demo_expenses):
    _, page = get_profile(logged_in_client, start="2026-12-01", end="2026-12-05")

    assert active_presets(page) == []
    assert aria_current_presets(page) == []
    assert "period-filter-link--active" not in page
    assert [text for _, text in preset_links(page)] == [
        "Today",
        "Last week",
        "Last month",
    ]


def test_clear_link_present_during_custom_range(logged_in_client, demo_expenses):
    _, page = get_profile(logged_in_client, start="2026-12-01", end="2026-12-05")

    assert clear_link(page) is not None


def test_clear_link_present_during_single_date_range(logged_in_client, demo_expenses):
    _, page = get_profile(logged_in_client, start="2026-12-08")

    assert clear_link(page) is not None


@pytest.mark.parametrize("params", [{}, {"period": "week"}, {"period": "month"}])
def test_clear_link_absent_for_presets(logged_in_client, params):
    _, page = get_profile(logged_in_client, **params)

    assert clear_link(page) is None


def test_clear_link_absent_after_validation_error(logged_in_client):
    _, page = get_profile(logged_in_client, start="abc", end="2026-12-01")

    assert clear_link(page) is None


def test_clear_link_returns_to_today_view(logged_in_client, today_expenses):
    _, custom_page = get_profile(logged_in_client, start="2026-12-01", end="2026-12-05")
    assert clear_link(custom_page) is not None

    response = logged_in_client.get("/profile")
    page = response.get_data(as_text=True)

    assert response.status_code == 200
    assert active_presets(page) == ["Today"]


def test_preset_links_drop_start_and_end(logged_in_client, demo_expenses):
    _, page = get_profile(logged_in_client, start="2026-12-01", end="2026-12-05")

    hrefs = [
        re.search(r'href="([^"]*)"', attrs).group(1) for attrs, _ in preset_links(page)
    ]
    assert len(hrefs) == 3
    for href, key in zip(hrefs, ["today", "week", "month"]):
        assert html_lib.unescape(href) == f"/profile?period={key}"
        assert "start" not in href
        assert "end" not in href


def test_inputs_prefilled_with_custom_range(logged_in_client, demo_expenses):
    _, page = get_profile(logged_in_client, start="2026-12-01", end="2026-12-05")

    assert input_value(page, "range-start") == "2026-12-01"
    assert input_value(page, "range-end") == "2026-12-05"


def test_inputs_prefilled_with_the_single_date_in_both_fields(
    logged_in_client, demo_expenses
):
    _, page = get_profile(logged_in_client, start="2026-12-08")

    assert input_value(page, "range-start") == "2026-12-08"
    assert input_value(page, "range-end") == "2026-12-08"


def test_inputs_prefilled_with_today_for_default_view(logged_in_client):
    _, page = get_profile(logged_in_client)
    today = date.today().isoformat()

    assert input_value(page, "range-start") == today
    assert input_value(page, "range-end") == today


def test_inputs_prefilled_with_week_range(logged_in_client):
    _, page = get_profile(logged_in_client, period="week")
    today = date.today()

    assert input_value(page, "range-start") == (today - timedelta(days=6)).isoformat()
    assert input_value(page, "range-end") == today.isoformat()


def test_date_form_markup(logged_in_client):
    _, page = get_profile(logged_in_client)

    form = re.search(r'<form\b[^>]*class="date-range"[^>]*>(.*?)</form>', page, re.S)
    assert form, "date-range form not found"
    form_tag = re.search(r'<form\b[^>]*class="date-range"[^>]*>', page, re.S).group(0)
    assert 'method="get"' in form_tag.lower()
    assert 'action="/profile"' in form_tag
    assert 'aria-label="Custom date range"' in form_tag

    body = form.group(1)
    assert re.search(r'<label\b[^>]*for="range-start"[^>]*>\s*From\s*</label>', body)
    assert re.search(r'<label\b[^>]*for="range-end"[^>]*>\s*To\s*</label>', body)
    assert re.search(r'type="submit"[^>]*>\s*Apply\s*</button>', body, re.S)


def test_date_inputs_attributes(logged_in_client):
    _, page = get_profile(logged_in_client)

    for input_id, name in (("range-start", "start"), ("range-end", "end")):
        tag = input_tag(page, input_id)
        assert 'type="date"' in tag
        assert f'name="{name}"' in tag
        assert "form-input" in tag
        assert "required" not in tag


def test_filters_sit_between_user_card_and_stats(logged_in_client):
    _, page = get_profile(logged_in_client)

    assert 'class="profile-filters"' in page
    assert (
        page.index('class="profile-filters"')
        < page.index('class="period-filter"')
        < page.index('class="date-range"')
        < page.index('class="profile-stats"')
    )


# ------------------------------------------------------------------ #
# Validation errors                                                   #
# ------------------------------------------------------------------ #

FORMAT_ERROR_QUERIES = [
    pytest.param({"start": "2026-02-30", "end": "2026-03-01"}, id="impossible-feb-30"),
    pytest.param({"start": "abc", "end": "2026-12-01"}, id="letters"),
    pytest.param({"start": "20261201", "end": "20261205"}, id="compact-digits"),
    pytest.param({"start": "' OR 1=1 --", "end": "2026-12-01"}, id="sql-injection"),
    pytest.param(
        {"start": "2026-12-01", "end": "'; DROP TABLE expenses; --"},
        id="sql-injection-in-end",
    ),
    pytest.param(
        {"start": "٢٠٢٦-١٢-٠١", "end": "2026-12-05"}, id="arabic-indic-digits"
    ),
    pytest.param(
        {"start": "２０２６-１２-０１", "end": "2026-12-05"}, id="fullwidth-digits"
    ),
    pytest.param({"start": "2026-13-01", "end": "2026-12-05"}, id="month-13"),
    pytest.param({"start": "2026-12-32", "end": "2026-12-05"}, id="day-32"),
    pytest.param({"start": "2026-1-1", "end": "2026-12-05"}, id="not-zero-padded"),
    pytest.param({"start": "2026/12/01", "end": "2026/12/05"}, id="slashes"),
    pytest.param({"start": "2026-12-01T00:00", "end": "2026-12-05"}, id="datetime"),
    pytest.param({"start": "2026-12-011", "end": "2026-12-05"}, id="too-long"),
    pytest.param({"start": "2026-12-01", "end": "2026-12-0x"}, id="bad-end"),
    pytest.param({"start": "abc"}, id="only-start-invalid"),
    pytest.param({"end": "not-a-date"}, id="only-end-invalid"),
    pytest.param({"start": "abc", "end": ""}, id="start-invalid-end-empty"),
    pytest.param(
        {"start": "2026-02-30", "end": "2026-02-30"}, id="same-impossible-date"
    ),
    pytest.param(
        {"start": "<script>alert(1)</script>", "end": "2026-12-01"}, id="html"
    ),
]


@pytest.mark.parametrize("params", FORMAT_ERROR_QUERIES)
def test_invalid_format_returns_400_with_format_message(
    logged_in_client, demo_expenses, params
):
    response, page = get_profile(logged_in_client, **params)

    assert response.status_code == 400
    error = error_message(page)
    assert error is not None
    attrs, text = error
    assert text == FORMAT_ERROR
    assert 'role="alert"' in attrs


def test_start_after_end_returns_400_with_order_message(
    logged_in_client, demo_expenses
):
    response, page = get_profile(logged_in_client, start="2026-12-05", end="2026-12-01")

    assert response.status_code == 400
    error = error_message(page)
    assert error is not None
    attrs, text = error
    assert text == ORDER_ERROR
    assert 'role="alert"' in attrs


def test_format_error_wins_over_order_error(logged_in_client, demo_expenses):
    # The later start would be after the end, but the end is malformed:
    # the format check runs first.
    response, page = get_profile(logged_in_client, start="2026-12-10", end="2026-1-1")

    assert response.status_code == 400
    assert error_message(page)[1] == FORMAT_ERROR


@pytest.mark.parametrize(
    "params",
    FORMAT_ERROR_QUERIES
    + [
        pytest.param(
            {"start": "2026-12-05", "end": "2026-12-01"}, id="start-after-end"
        ),
    ],
)
def test_validation_error_falls_back_to_today(
    logged_in_client, demo_expenses, today_expenses, params
):
    response, page = get_profile(logged_in_client, **params)

    assert response.status_code == 400
    assert active_presets(page) == ["Today"]
    assert aria_current_presets(page) == ["Today"]
    assert "row-today" in page
    assert "row-three-days-ago" not in page
    assert stat(page, "Total spent") == "₹777.00"
    assert stat(page, "Transactions") == "1"
    for description in DEMO_DESCRIPTIONS:
        assert description not in page


@pytest.mark.parametrize("period", ["week", "month"])
def test_validation_error_ignores_period_and_uses_default_today(
    logged_in_client, today_expenses, period
):
    response, page = get_profile(
        logged_in_client, start="abc", end="2026-12-01", period=period
    )

    assert response.status_code == 400
    assert active_presets(page) == ["Today"]
    assert "row-three-days-ago" not in page


def test_error_message_appears_above_the_form(logged_in_client):
    response, page = get_profile(logged_in_client, start="abc", end="2026-12-01")

    assert response.status_code == 400
    assert page.index("date-range-error") < page.index('class="date-range"')
    assert FORMAT_ERROR in page


def test_error_state_inputs_prefilled_with_today(logged_in_client):
    _, page = get_profile(logged_in_client, start="abc", end="2026-12-01")
    today = date.today().isoformat()

    assert input_value(page, "range-start") == today
    assert input_value(page, "range-end") == today


def test_no_error_element_on_valid_requests(logged_in_client, demo_expenses):
    for params in (
        {},
        {"period": "week"},
        {"start": "2026-12-01", "end": "2026-12-05"},
        {"start": "2026-12-08"},
        {"start": "", "end": ""},
    ):
        response, page = get_profile(logged_in_client, **params)
        assert response.status_code == 200
        assert error_message(page) is None
        assert 'role="alert"' not in page


def test_invalid_input_is_not_reflected_unescaped(logged_in_client):
    _, page = get_profile(
        logged_in_client, start="<script>alert(1)</script>", end="2026-12-01"
    )

    assert "<script>alert(1)</script>" not in page


def test_sql_injection_attempt_is_harmless(logged_in_client, demo_expenses):
    before = snapshot()

    for params in (
        {"start": "' OR 1=1 --", "end": "2026-12-01"},
        {"start": "2026-12-01", "end": "2026-12-05' OR '1'='1"},
        {"start": "2026-12-01'; DROP TABLE expenses; --"},
    ):
        response, page = get_profile(logged_in_client, **params)
        assert response.status_code == 400
        assert "OR 1=1" not in page

    assert snapshot() == before
    # The table still works afterwards.
    response, page = get_profile(logged_in_client, start="2026-12-01", end="2026-12-05")
    assert response.status_code == 200
    assert stat(page, "Transactions") == "3"


# ------------------------------------------------------------------ #
# DB side effects: the filter is read-only                            #
# ------------------------------------------------------------------ #


def test_filtering_never_writes_to_the_database(
    logged_in_client, demo_expenses, other_user, add_expense
):
    add_expense(other_user["id"], 50.0, "Food", "2026-12-03", "other-row")
    before = snapshot()

    queries = [
        {},
        {"period": "week"},
        {"start": "2026-12-01", "end": "2026-12-05"},
        {"start": "2026-12-08"},
        {"end": "2026-12-11"},
        {"start": "", "end": ""},
        {"start": "2026-12-05", "end": "2026-12-01"},
        {"start": "abc", "end": "2026-12-01"},
        {"start": "2026-12-02", "end": "2026-12-02"},
    ]
    for params in queries:
        get_profile(logged_in_client, **params)

    assert snapshot() == before


# ------------------------------------------------------------------ #
# Ownership: only the signed-in user's rows                           #
# ------------------------------------------------------------------ #


def test_other_users_rows_never_appear_in_custom_range(
    logged_in_client, demo_expenses, other_user, add_expense
):
    add_expense(other_user["id"], 999.99, "Other", "2026-12-03", "other-user-secret")

    _, page = get_profile(logged_in_client, start="2026-12-01", end="2026-12-05")

    assert "other-user-secret" not in page
    assert "₹999.99" not in page
    assert stat(page, "Total spent") == "₹2,320.50"
    assert stat(page, "Transactions") == "3"


def test_other_user_sees_only_their_own_rows(
    client, demo_expenses, other_user, add_expense
):
    add_expense(other_user["id"], 999.99, "Other", "2026-12-03", "other-user-secret")
    add_expense(other_user["id"], 20.00, "Food", "2026-12-04", "other-user-snack")
    sign_in(client, other_user)

    response, page = get_profile(client, start="2026-12-01", end="2026-12-05")

    assert response.status_code == 200
    assert stat(page, "Total spent") == "₹1,019.99"
    assert stat(page, "Transactions") == "2"
    assert "other-user-secret" in page
    assert "other-user-snack" in page
    for description in DEMO_DESCRIPTIONS:
        assert description not in page


def test_other_user_with_no_expenses_sees_empty_state_not_demo_rows(
    client, demo_expenses, other_user
):
    sign_in(client, other_user)

    response, page = get_profile(client, start="2026-12-01", end="2026-12-11")

    assert response.status_code == 200
    assert stat(page, "Total spent") == "₹0.00"
    assert stat(page, "Transactions") == "0"
    assert "No expenses from 01 Dec 2026 to 11 Dec 2026" in page
    for description in DEMO_DESCRIPTIONS:
        assert description not in page


def test_user_id_query_parameter_is_ignored(
    logged_in_client, demo_expenses, other_user, add_expense
):
    add_expense(other_user["id"], 999.99, "Other", "2026-12-03", "other-user-secret")

    _, page = get_profile(
        logged_in_client,
        start="2026-12-01",
        end="2026-12-05",
        user_id=other_user["id"],
    )

    assert "other-user-secret" not in page
    assert stat(page, "Total spent") == "₹2,320.50"


# ------------------------------------------------------------------ #
# More than 10 expenses in range                                      #
# ------------------------------------------------------------------ #


@pytest.fixture
def twelve_november_expenses(user, add_expense):
    """12 expenses on 1..12 Nov 2026. The two oldest are big Health rows."""
    for day in range(1, 13):
        if day <= 2:
            category, amount = "Health", 5000.00
        else:
            category, amount = "Food", 100.00
        add_expense(
            user["id"], amount, category, f"2026-11-{day:02d}", f"row-{day:02d}"
        )


def test_table_shows_newest_ten_but_totals_include_all(
    logged_in_client, twelve_november_expenses
):
    response, page = get_profile(logged_in_client, start="2026-11-01", end="2026-11-30")

    assert response.status_code == 200
    assert table_row_count(page) == 10
    for day in range(3, 13):
        assert f"row-{day:02d}" in page
    assert "row-01" not in page
    assert "row-02" not in page

    assert stat(page, "Transactions") == "12"
    assert stat(page, "Total spent") == "₹11,000.00"
    assert stat(page, "Top category") == "Health"


def test_category_breakdown_includes_rows_hidden_from_table(
    logged_in_client, twelve_november_expenses
):
    _, page = get_profile(logged_in_client, start="2026-11-01", end="2026-11-30")

    breakdown = page[page.index('class="category-list"') :]
    assert "Health" in breakdown
    assert "₹10,000.00" in breakdown
    assert "Food" in breakdown
    assert "₹1,000.00" in breakdown


def test_exactly_ten_rows_in_range_all_shown(logged_in_client, user, add_expense):
    for day in range(1, 11):
        add_expense(user["id"], 10.0, "Food", f"2026-10-{day:02d}", f"oct-{day:02d}")

    _, page = get_profile(logged_in_client, start="2026-10-01", end="2026-10-31")

    assert table_row_count(page) == 10
    assert stat(page, "Transactions") == "10"


# ------------------------------------------------------------------ #
# Auth guard                                                          #
# ------------------------------------------------------------------ #


def test_signed_out_custom_range_redirects_to_login(client, demo_expenses):
    response = client.get(
        "/profile", query_string={"start": "2026-12-01", "end": "2026-12-05"}
    )

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")


def test_signed_out_redirect_flashes_sign_in_message(client, demo_expenses):
    response = client.get(
        "/profile",
        query_string={"start": "2026-12-01", "end": "2026-12-05"},
        follow_redirects=True,
    )
    page = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "Please sign in to view your profile." in page
    assert "desc-bills-01" not in page


def test_signed_out_invalid_range_still_redirects_not_400(client):
    response = client.get(
        "/profile", query_string={"start": "abc", "end": "2026-12-01"}
    )

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")


def test_session_for_deleted_user_redirects_to_login(client, demo_expenses):
    with client.session_transaction() as sess:
        sess["user_id"] = 99999
        sess["user_name"] = "Ghost"

    response = client.get(
        "/profile", query_string={"start": "2026-12-01", "end": "2026-12-05"}
    )

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")


# ------------------------------------------------------------------ #
# Out-of-scope routes stay stubs; no SQL in app.py                    #
# ------------------------------------------------------------------ #


@pytest.mark.parametrize(
    "path, step",
    [
        ("/expenses/add", "Step 7"),
        ("/expenses/1/edit", "Step 8"),
        ("/expenses/1/delete", "Step 9"),
    ],
)
def test_expense_routes_are_still_stubs(client, path, step):
    response = client.get(path)

    assert response.status_code == 200
    assert f"coming in {step}" in response.get_data(as_text=True)


def test_app_py_contains_no_sql_select():
    with open(os.path.join(PROJECT_ROOT, "app.py"), encoding="utf-8") as handle:
        source = handle.read()

    assert "SELECT" not in source
