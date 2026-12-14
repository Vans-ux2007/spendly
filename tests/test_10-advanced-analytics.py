"""Tests for Step 10: advanced analytics page (GET /analytics).

Written from .claude/specs/10-advanced-analytics.md. Expected behaviour comes
from the spec, not from the implementation. Fixtures (app, client, user,
logged_in_client, add_expense) live in conftest.py.

The pure helpers (resolve_analytics_range, build_monthly_trend,
compare_totals, compare_categories) are tested with a pinned `today`.
HTTP tests cannot pin the clock, so they place expenses relative to
date.today() and to the dates resolve_analytics_range() reports.
"""

import html
import re
from datetime import date, timedelta
from html.parser import HTMLParser
from urllib.parse import urlsplit

import pytest

import database.db as db
from app import (
    build_monthly_trend,
    compare_categories,
    compare_totals,
    resolve_analytics_range,
)

ANALYTICS_URL = "/analytics"

# Messages and labels copied from the spec.
SIGN_IN_MESSAGE = "Please sign in to view analytics."
RANGE_LABELS = ["Last 3 months", "Last 6 months", "Last 12 months"]
EMPTY_TITLE = "No expenses in the last 6 months"

SCRIPT = "<script>alert(1)</script>"
ESCAPED_SCRIPT = "&lt;script&gt;alert(1)&lt;/script&gt;"


# ------------------------------------------------------------------ #
# Helpers                                                             #
# ------------------------------------------------------------------ #


def today_iso():
    return date.today().isoformat()


def short(iso_date):
    """The spec's |short_date format, e.g. '10 Dec 2026'."""
    return date.fromisoformat(iso_date).strftime("%d %b %Y")


def rupees(amount):
    """Rupee text as the page shows it. Amounts in these tests stay under 1 lakh,
    where Indian grouping and plain thousands grouping are the same."""
    return f"₹{amount:,.2f}"


def iso_before(iso_date, days):
    return (date.fromisoformat(iso_date) - timedelta(days=days)).isoformat()


def month_labels(start_iso, end_iso):
    """'Jul 2026', 'Aug 2026', ... for every month from start to end."""
    current = date.fromisoformat(start_iso).replace(day=1)
    last = date.fromisoformat(end_iso)
    labels = []
    while (current.year, current.month) <= (last.year, last.month):
        labels.append(current.strftime("%b %Y"))
        current = (current.replace(day=28) + timedelta(days=4)).replace(day=1)
    return labels


def flashes(client):
    """The flash messages waiting in the session, as (category, message) pairs."""
    with client.session_transaction() as sess:
        return [tuple(item) for item in sess.get("_flashes", [])]


def text_of(fragment):
    """Visible text of an HTML fragment, whitespace-normalised."""
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", fragment)).split())


class _Tokens(HTMLParser):
    def __init__(self, markup):
        super().__init__(convert_charrefs=True)
        self.tokens = []
        self.feed(markup)
        self.close()

    def handle_data(self, data):
        if data.strip():
            self.tokens.append(" ".join(data.split()))


class Page:
    """A fetched analytics page with small readers for its parts."""

    def __init__(self, response):
        self.response = response
        self.markup = response.get_data(as_text=True)
        self.tokens = _Tokens(self.markup).tokens
        self.text = " ".join(self.tokens)

    def value_after(self, label, offset=1):
        """The text node `offset` places after `label` (used for stat tiles)."""
        return self.tokens[self.tokens.index(label) + offset]

    def range_links(self):
        """Links in the range selector as (label, attribute string)."""
        nav = re.search(
            r'<nav\b[^>]*aria-label="Analytics range"[^>]*>(.*?)</nav>',
            self.markup,
            re.S,
        )
        assert nav, "range selector <nav aria-label='Analytics range'> not found"
        return [
            (text_of(inner), attrs)
            for attrs, inner in re.findall(r"<a\b([^>]*)>(.*?)</a>", nav.group(1), re.S)
        ]

    def active_range_labels(self):
        return [
            label
            for label, attrs in self.range_links()
            if 'aria-current="page"' in attrs
        ]

    def trend_rows(self):
        """One dict per monthly trend row: text and the <progress> attributes."""
        block = re.search(r"<ol\b[^>]*>(.*?)</ol>", self.markup, re.S)
        assert block, "monthly trend <ol> not found"
        rows = []
        for inner in re.findall(r"<li\b[^>]*>(.*?)</li>", block.group(1), re.S):
            progress = re.search(r"<progress\b([^>]*)>", inner)
            assert progress, "trend row has no <progress>"
            rows.append(
                {
                    "text": text_of(inner),
                    "progress": dict(
                        re.findall(r'([\w-]+)="([^"]*)"', progress.group(1))
                    ),
                }
            )
        return rows

    def category_rows(self):
        """One dict per category row: name, percent and the full row text."""
        block = re.search(
            r'<ul\b[^>]*class="[^"]*category-list[^"]*"[^>]*>(.*?)</ul>',
            self.markup,
            re.S,
        )
        assert block, "category list not found"
        rows = []
        for inner in re.findall(r"<li\b[^>]*>(.*?)</li>", block.group(1), re.S):
            row_text = text_of(inner)
            rows.append(
                {
                    "name": row_text.split(" ")[0],
                    "percent": int(re.search(r"(\d+)%", row_text).group(1)),
                    "text": row_text,
                }
            )
        return rows

    def largest_rows(self):
        """Body rows of the Largest expenses table, as lists of cell texts."""
        table = re.search(r"<table\b.*?</table>", self.markup, re.S)
        assert table, "Largest expenses table not found"
        body = re.search(r"<tbody\b[^>]*>(.*?)</tbody>", table.group(0), re.S)
        assert body, "table has no <tbody>"
        return [
            [text_of(cell) for cell in re.findall(r"<td\b[^>]*>(.*?)</td>", row, re.S)]
            for row in re.findall(r"<tr\b[^>]*>(.*?)</tr>", body.group(1), re.S)
        ]

    def largest_table_markup(self):
        return re.search(r"<table\b.*?</table>", self.markup, re.S).group(0)


def get_page(client, query=None):
    response = client.get(ANALYTICS_URL, query_string=query or {})
    assert response.status_code == 200
    return Page(response)


def expense(amount, category="Food", on="2026-12-10"):
    """A plain expense dict, as the helpers receive them from the database."""
    return {"amount": amount, "category": category, "date": on, "description": "x"}


def category(name, amount, percent=0):
    """A summarise_categories()-style dict."""
    return {"name": name, "amount": amount, "percent": percent}


@pytest.fixture
def second_user(app):
    user_id = db.create_user("Other User", "other@example.com", "password123")
    return {"id": user_id, "name": "Other User", "email": "other@example.com"}


@pytest.fixture
def rng():
    """The default (6m) range as it is today."""
    return resolve_analytics_range("6m")


# ------------------------------------------------------------------ #
# resolve_analytics_range (pure)                                      #
# ------------------------------------------------------------------ #

DEC_14 = date(2026, 12, 14)


@pytest.mark.parametrize(
    "key, label, start, days, previous_start, previous_end",
    [
        ("3m", "Last 3 months", "2026-10-01", 75, "2026-07-18", "2026-09-30"),
        ("6m", "Last 6 months", "2026-07-01", 167, "2026-01-15", "2026-06-30"),
        ("12m", "Last 12 months", "2026-01-01", 348, "2025-01-18", "2025-12-31"),
    ],
)
def test_resolve_range_on_14_dec_2026(
    key, label, start, days, previous_start, previous_end
):
    """Range maths: start, days and previous period match the spec's examples."""
    result = resolve_analytics_range(key, today=DEC_14)

    assert result["key"] == key
    assert result["label"] == label
    assert result["start"] == start
    assert result["end"] == "2026-12-14"
    assert result["days"] == days
    assert result["previous_start"] == previous_start
    assert result["previous_end"] == previous_end


@pytest.mark.parametrize(
    "key, start, days",
    [
        ("3m", "2025-11-01", 71),
        ("6m", "2025-08-01", 163),
        ("12m", "2025-02-01", 344),
    ],
)
def test_resolve_range_across_the_year_boundary(key, start, days):
    """Range maths: a January date starts in the previous year."""
    result = resolve_analytics_range(key, today=date(2026, 1, 10))

    assert result["start"] == start
    assert result["end"] == "2026-01-10"
    assert result["days"] == days
    assert result["previous_end"] == iso_before(start, 1)


def test_resolve_range_previous_period_for_3m_in_january():
    """Range maths: previous period of 3m on 10 Jan 2026 is 22 Aug - 31 Oct 2025."""
    result = resolve_analytics_range("3m", today=date(2026, 1, 10))

    assert result["previous_start"] == "2025-08-22"
    assert result["previous_end"] == "2025-10-31"


def test_resolve_range_counts_the_leap_day():
    """Range maths: 3m on 5 Mar 2028 covers 31 + 29 + 5 days."""
    result = resolve_analytics_range("3m", today=date(2028, 3, 5))

    assert result["start"] == "2028-01-01"
    assert result["days"] == 65


def test_resolve_range_on_the_first_of_a_month():
    """Range maths: on the 1st the current month is a single day."""
    result = resolve_analytics_range("3m", today=date(2026, 12, 1))

    assert result["start"] == "2026-10-01"
    assert result["end"] == "2026-12-01"
    assert result["days"] == 31 + 30 + 1


@pytest.mark.parametrize("key", ["3m", "6m", "12m"])
@pytest.mark.parametrize(
    "today",
    [date(2026, 12, 14), date(2026, 1, 10), date(2028, 3, 5), date(2026, 3, 31)],
)
def test_resolve_range_previous_period_is_as_long_and_adjacent(key, today):
    """Range maths: previous period has the same days and ends the day before start."""
    result = resolve_analytics_range(key, today=today)
    start = date.fromisoformat(result["start"])
    previous_start = date.fromisoformat(result["previous_start"])
    previous_end = date.fromisoformat(result["previous_end"])

    assert start.day == 1
    assert previous_end == start - timedelta(days=1)
    assert (previous_end - previous_start).days + 1 == result["days"]
    assert (today - start).days + 1 == result["days"]


@pytest.mark.parametrize("key", ["", "bogus", "' OR 1=1 --", "6M", "24m", "3", None])
def test_resolve_range_unknown_key_falls_back_to_6m(key):
    """Range maths: an unknown or empty key behaves exactly like 6m."""
    assert resolve_analytics_range(key, today=DEC_14) == resolve_analytics_range(
        "6m", today=DEC_14
    )
    assert resolve_analytics_range(key, today=DEC_14)["key"] == "6m"


def test_resolve_range_ends_today_when_today_is_not_given():
    """Range maths: without `today` the range ends on date.today()."""
    result = resolve_analytics_range("3m")

    assert result["end"] == today_iso()


# ------------------------------------------------------------------ #
# build_monthly_trend (pure)                                          #
# ------------------------------------------------------------------ #


def test_trend_has_one_entry_per_month_with_zero_fill():
    """Trend: every month from start to end appears, empty ones with amount 0."""
    expenses = [
        expense(100, on="2026-12-05"),
        expense(50.5, on="2026-12-10"),
        expense(20, on="2026-07-01"),
    ]

    trend = build_monthly_trend(expenses, "2026-07-01", "2026-12-14")

    assert [m["label"] for m in trend] == [
        "Jul 2026",
        "Aug 2026",
        "Sep 2026",
        "Oct 2026",
        "Nov 2026",
        "Dec 2026",
    ]
    assert [m["amount"] for m in trend] == pytest.approx([20, 0, 0, 0, 0, 150.5])


def test_trend_marks_only_the_last_month_as_current():
    """Trend: is_current is True for the end month and no other."""
    trend = build_monthly_trend([], "2026-07-01", "2026-12-14")

    assert [m["is_current"] for m in trend] == [False] * 5 + [True]


def test_trend_with_no_expenses_is_all_zero():
    """Trend: an empty expense list still gives zero-filled months."""
    trend = build_monthly_trend([], "2026-10-01", "2026-12-14")

    assert len(trend) == 3
    assert all(m["amount"] == 0 for m in trend)


def test_trend_across_the_year_boundary():
    """Trend: December rolls over into January with the right labels."""
    expenses = [expense(10, on="2025-12-31"), expense(5, on="2026-01-01")]

    trend = build_monthly_trend(expenses, "2025-11-01", "2026-01-10")

    assert [m["label"] for m in trend] == ["Nov 2025", "Dec 2025", "Jan 2026"]
    assert [m["amount"] for m in trend] == pytest.approx([0, 10, 5])
    assert [m["is_current"] for m in trend] == [False, False, True]


def test_trend_twelve_months_back_has_twelve_entries():
    """Trend: a 12-month range gives 12 rows."""
    trend = build_monthly_trend([], "2026-01-01", "2026-12-14")

    assert len(trend) == 12
    assert trend[0]["label"] == "Jan 2026"
    assert trend[-1]["label"] == "Dec 2026"


def test_trend_single_month_is_current():
    """Trend: when start and end share a month there is one current entry."""
    trend = build_monthly_trend(
        [expense(75, on="2026-12-02")], "2026-12-01", "2026-12-14"
    )

    assert len(trend) == 1
    assert trend[0]["label"] == "Dec 2026"
    assert trend[0]["is_current"] is True
    assert trend[0]["amount"] == pytest.approx(75)


def test_trend_sums_expenses_within_a_month():
    """Trend: several expenses in one month are added together."""
    expenses = [expense(1.1, on="2026-11-01"), expense(2.2, on="2026-11-30")]

    trend = build_monthly_trend(expenses, "2026-10-01", "2026-12-14")

    assert trend[1]["label"] == "Nov 2026"
    assert trend[1]["amount"] == pytest.approx(3.3)


# ------------------------------------------------------------------ #
# compare_totals (pure)                                               #
# ------------------------------------------------------------------ #


def test_compare_totals_up():
    """Comparison: 5107.50 vs 2000 is up 3107.50, 155%."""
    result = compare_totals(5107.50, 2000, 75)

    assert result["direction"] == "up"
    assert result["amount"] == pytest.approx(3107.50)
    assert result["percent"] == 155


def test_compare_totals_down():
    """Comparison: 1600 vs 2000 is down 400, 20%."""
    result = compare_totals(1600, 2000, 75)

    assert result["direction"] == "down"
    assert result["amount"] == pytest.approx(400)
    assert result["percent"] == 20


def test_compare_totals_percent_is_rounded_to_a_whole_number():
    """Comparison: percent is round(abs(change) * 100 / previous)."""
    assert compare_totals(1030, 3000, 10)["percent"] == 66  # 65.67
    assert compare_totals(1001, 1000, 10)["percent"] == 0  # 0.1
    assert compare_totals(1250, 1000, 10)["percent"] == 25


def test_compare_totals_drop_to_zero_is_down_100_percent():
    """Comparison: spending nothing now against 500 before is down 100%."""
    result = compare_totals(0, 500, 30)

    assert result["direction"] == "down"
    assert result["amount"] == pytest.approx(500)
    assert result["percent"] == 100


def test_compare_totals_same():
    """Comparison: equal totals are 'same' with no change amount."""
    result = compare_totals(500, 500, 30)

    assert result["direction"] == "same"
    assert result["amount"] == 0


@pytest.mark.parametrize("current, previous", [(0.1 + 0.2, 0.3), (0.3, 0.1 + 0.2)])
def test_compare_totals_float_noise_is_not_a_change(current, previous):
    """Comparison: floating-point noise reads as 'same', never 'up'/'down' by 0."""
    result = compare_totals(current, previous, 30)

    assert result["direction"] == "same"
    assert result["amount"] == 0


def test_compare_totals_no_previous_spending_has_no_percent():
    """Comparison: previous total 0 gives direction 'none' and percent None."""
    result = compare_totals(100, 0, 75)

    assert result["direction"] == "none"
    assert result["percent"] is None


def test_compare_totals_both_zero_does_not_divide_by_zero():
    """Comparison: 0 vs 0 returns normally with no percent."""
    result = compare_totals(0, 0, 75)

    assert result["direction"] == "none"
    assert result["percent"] is None


# ------------------------------------------------------------------ #
# compare_categories (pure)                                           #
# ------------------------------------------------------------------ #


def test_compare_categories_labels_new_up_down_and_same():
    """Categories: each current category gets new / up / down / same."""
    current = [
        category("Food", 600, 50),
        category("Bills", 400, 33),
        category("Shopping", 100, 8),
        category("Health", 100, 8),
    ]
    previous = [
        category("Food", 400, 40),
        category("Bills", 400, 40),
        category("Shopping", 300, 30),
        category("Transport", 50, 5),
    ]

    result = compare_categories(current, previous)
    changes = {row["name"]: row["change"] for row in result}

    assert changes == {
        "Food": "up",
        "Bills": "same",
        "Shopping": "down",
        "Health": "new",
    }


def test_compare_categories_keeps_order_and_drops_vanished_categories():
    """Categories: result follows the current list; previous-only ones are omitted."""
    current = [category("Food", 600), category("Bills", 400)]
    previous = [category("Transport", 50), category("Food", 400)]

    result = compare_categories(current, previous)

    assert [row["name"] for row in result] == ["Food", "Bills"]
    assert [row["amount"] for row in result] == [600, 400]


def test_compare_categories_change_amount_is_the_absolute_difference():
    """Categories: the change amount is positive for both up and down."""
    current = [category("Food", 600), category("Shopping", 100), category("Health", 80)]
    previous = [category("Food", 400), category("Shopping", 300)]

    rows = {r["name"]: r for r in compare_categories(current, previous)}

    assert rows["Food"]["change_amount"] == pytest.approx(200)
    assert rows["Shopping"]["change_amount"] == pytest.approx(200)
    assert rows["Health"]["change"] == "new"


def test_compare_categories_float_noise_is_same():
    """Categories: 0.1 + 0.2 against 0.3 is 'same'."""
    result = compare_categories([category("Food", 0.1 + 0.2)], [category("Food", 0.3)])

    assert result[0]["change"] == "same"


def test_compare_categories_with_nothing_previous_marks_all_new():
    """Categories: with no previous period every category is new."""
    result = compare_categories([category("Food", 10), category("Bills", 5)], [])

    assert [row["change"] for row in result] == ["new", "new"]


def test_compare_categories_with_nothing_current_is_empty():
    """Categories: no current categories gives an empty list."""
    assert compare_categories([], [category("Food", 10)]) == []


# ------------------------------------------------------------------ #
# Auth guard                                                          #
# ------------------------------------------------------------------ #


@pytest.mark.parametrize("query", ["", "?range=3m", "?range=bogus"])
def test_signed_out_is_redirected_to_login_with_flash(client, query):
    """Routes: signed-out GET redirects to /login with the info flash."""
    response = client.get(ANALYTICS_URL + query)

    assert response.status_code == 302
    assert urlsplit(response.headers["Location"]).path == "/login"
    assert ("info", SIGN_IN_MESSAGE) in flashes(client)


def test_signed_out_redirect_shows_the_message_on_the_login_page(client):
    """Routes: following the redirect shows the sign-in message."""
    response = client.get(ANALYTICS_URL, follow_redirects=True)

    assert response.status_code == 200
    assert SIGN_IN_MESSAGE in html.unescape(response.get_data(as_text=True))


def test_session_for_a_deleted_user_redirects_and_clears_the_session(
    logged_in_client, user
):
    """Routes: a session whose user no longer exists is signed out."""
    conn = db.get_db()
    try:
        conn.execute("DELETE FROM users WHERE id = ?", (user["id"],))
        conn.commit()
    finally:
        conn.close()

    response = logged_in_client.get(ANALYTICS_URL)

    assert response.status_code == 302
    assert urlsplit(response.headers["Location"]).path == "/login"
    with logged_in_client.session_transaction() as sess:
        assert "user_id" not in sess
        assert "user_name" not in sess
    assert ("info", SIGN_IN_MESSAGE) in flashes(logged_in_client)


def test_analytics_is_read_only_post_is_not_allowed(logged_in_client):
    """Routes: the page accepts GET only."""
    response = logged_in_client.post(ANALYTICS_URL, data={"range": "3m"})

    assert response.status_code == 405


# ------------------------------------------------------------------ #
# Page shell, range selector                                          #
# ------------------------------------------------------------------ #


def test_signed_in_page_renders_with_title_heading_and_no_placeholder(
    logged_in_client, user, add_expense
):
    """Template: real page, not the 'Coming soon' placeholder."""
    add_expense(user["id"], 100.0, "Food", today_iso(), "Lunch")

    page = get_page(logged_in_client)

    assert "Analytics · Spendly" in page.markup
    assert page.markup.count("<h1") == 1
    assert "Analytics" in text_of(
        re.search(r"<h1\b.*?</h1>", page.markup, re.S).group(0)
    )
    assert "coming soon" not in page.markup.lower()


def test_empty_user_page_also_has_no_placeholder(logged_in_client):
    """Template: the empty state is not the 'Coming soon' placeholder either."""
    page = get_page(logged_in_client)

    assert "coming soon" not in page.markup.lower()


def test_nav_analytics_link_is_marked_as_current(logged_in_client):
    """Template: the nav link to /analytics has aria-current on this page."""
    page = get_page(logged_in_client)

    nav_links = [
        attrs
        for attrs, _ in re.findall(r"<a\b([^>]*)>(.*?)</a>", page.markup, re.S)
        if re.search(r'href="/analytics"', attrs)
    ]
    assert any('aria-current="page"' in attrs for attrs in nav_links)


def test_range_selector_lists_three_ranges_in_order(logged_in_client):
    """Selector: Last 3, 6 and 12 months, linking to ?range=3m|6m|12m."""
    page = get_page(logged_in_client)
    links = page.range_links()

    assert [label for label, _ in links] == RANGE_LABELS
    for (_, attrs), key in zip(links, ["3m", "6m", "12m"]):
        href = re.search(r'href="([^"]*)"', attrs).group(1)
        assert urlsplit(html.unescape(href)).path == ANALYTICS_URL
        assert f"range={key}" in href


def test_default_range_selects_last_6_months(logged_in_client):
    """Selector: no query string highlights 'Last 6 months' and only that link."""
    page = get_page(logged_in_client)

    assert page.active_range_labels() == ["Last 6 months"]
    active_class = [
        label
        for label, attrs in page.range_links()
        if "period-filter-link--active" in attrs
    ]
    assert active_class == ["Last 6 months"]


@pytest.mark.parametrize(
    "query, expected",
    [
        ({"range": "3m"}, "Last 3 months"),
        ({"range": "6m"}, "Last 6 months"),
        ({"range": "12m"}, "Last 12 months"),
        ({"range": ""}, "Last 6 months"),
        ({"range": "bogus"}, "Last 6 months"),
        ({"range": "' OR 1=1 --"}, "Last 6 months"),
        ({"range": "3m; DROP TABLE expenses"}, "Last 6 months"),
        ({"range": "12M"}, "Last 6 months"),
        ({"other": "3m"}, "Last 6 months"),
    ],
)
def test_range_param_picks_the_active_link_and_never_errors(
    logged_in_client, user, add_expense, query, expected
):
    """Selector: known keys select their link; anything else is 6m, status 200."""
    add_expense(user["id"], 100.0, "Food", today_iso(), "Lunch")

    page = get_page(logged_in_client, query)

    assert page.active_range_labels() == [expected]


def test_injection_attempt_leaves_the_data_intact(logged_in_client, user, add_expense):
    """Security: a hostile range value changes nothing in the database."""
    add_expense(user["id"], 100.0, "Food", today_iso(), "Lunch")

    get_page(logged_in_client, {"range": "'; DROP TABLE expenses; --"})

    conn = db.get_db()
    try:
        count = conn.execute("SELECT COUNT(*) FROM expenses").fetchone()[0]
    finally:
        conn.close()
    assert count == 1


def test_caption_shows_the_range_and_the_previous_period(
    logged_in_client, user, add_expense
):
    """Template: caption names both periods with zero-padded short dates."""
    add_expense(user["id"], 100.0, "Food", today_iso(), "Lunch")
    info = resolve_analytics_range("3m")

    page = get_page(logged_in_client, {"range": "3m"})

    assert f"{short(info['start'])} to {short(info['end'])}" in page.text
    assert (
        f"{short(info['previous_start'])} to {short(info['previous_end'])}" in page.text
    )


# ------------------------------------------------------------------ #
# Empty state                                                         #
# ------------------------------------------------------------------ #


def test_user_without_expenses_sees_the_empty_state(logged_in_client):
    """Empty state: message and a link to the add-expense page."""
    page = get_page(logged_in_client)

    assert EMPTY_TITLE in page.text
    assert 'href="/expenses/add"' in page.markup


def test_empty_state_has_no_tiles_or_panels(logged_in_client):
    """Empty state: no stat tiles, comparison, trend, categories or table."""
    page = get_page(logged_in_client)

    for label in [
        "Total spent",
        "Average per day",
        "Transactions",
        "Largest expense",
        "Largest expenses",
        "Monthly trend",
        "Spending by category",
    ]:
        assert label not in page.tokens
    assert "Compared with the previous" not in page.text
    assert "<table" not in page.markup
    assert "<progress" not in page.markup


def test_empty_state_keeps_the_range_selector(logged_in_client):
    """Empty state: the selector still works and the active link is right."""
    page = get_page(logged_in_client, {"range": "12m"})

    assert [label for label, _ in page.range_links()] == RANGE_LABELS
    assert page.active_range_labels() == ["Last 12 months"]


def test_only_previous_period_spending_is_still_the_empty_state(
    logged_in_client, user, add_expense, rng
):
    """Empty state: spending only before the range does not count as in-range."""
    add_expense(user["id"], 500.0, "Food", rng["previous_end"], "Old")

    page = get_page(logged_in_client)

    assert EMPTY_TITLE in page.text
    assert "Total spent" not in page.tokens
    assert "Compared with the previous" not in page.text


# ------------------------------------------------------------------ #
# Summary tiles                                                       #
# ------------------------------------------------------------------ #


def test_summary_tiles_show_total_count_average_and_largest(
    logged_in_client, user, add_expense, rng
):
    """Tiles: total, transactions, average per day (total / days) and largest."""
    add_expense(user["id"], 250.0, "Food", today_iso(), "Lunch")
    add_expense(user["id"], 1850.0, "Bills", today_iso(), "Electricity bill")
    add_expense(user["id"], 100.5, "Other", rng["start"], "Misc")
    total = 250.0 + 1850.0 + 100.5

    page = get_page(logged_in_client)

    assert page.value_after("Total spent") == rupees(total)
    assert page.value_after("Transactions") == "3"
    assert page.value_after("Average per day") == rupees(total / rng["days"])
    assert page.value_after("Largest expense") == rupees(1850.0)
    assert page.value_after("Largest expense", 2) == "Electricity bill"


@pytest.mark.parametrize("key", ["3m", "6m", "12m"])
def test_average_per_day_uses_the_days_of_the_selected_range(
    logged_in_client, user, add_expense, key
):
    """Tiles: the same total is divided by each range's own day count."""
    add_expense(user["id"], 1000.0, "Food", today_iso(), "Lunch")
    info = resolve_analytics_range(key)

    page = get_page(logged_in_client, {"range": key})

    assert page.value_after("Total spent") == rupees(1000.0)
    assert page.value_after("Average per day") == rupees(1000.0 / info["days"])


def test_expenses_outside_the_range_are_not_counted(
    logged_in_client, user, add_expense
):
    """Tiles: the day before the 3m start counts for 6m but not for 3m."""
    info = resolve_analytics_range("3m")
    day_before = iso_before(info["start"], 1)
    add_expense(user["id"], 300.0, "Food", today_iso(), "In range")
    add_expense(user["id"], 700.0, "Bills", day_before, "Just before")

    three = get_page(logged_in_client, {"range": "3m"})
    six = get_page(logged_in_client, {"range": "6m"})

    assert three.value_after("Total spent") == rupees(300.0)
    assert three.value_after("Transactions") == "1"
    assert six.value_after("Total spent") == rupees(1000.0)
    assert six.value_after("Transactions") == "2"


def test_range_start_and_end_days_are_inclusive(
    logged_in_client, user, add_expense, rng
):
    """Tiles: expenses on the first day of the range and on today are counted."""
    add_expense(user["id"], 40.0, "Food", rng["start"], "First day")
    add_expense(user["id"], 60.0, "Food", rng["end"], "Today")

    page = get_page(logged_in_client)

    assert page.value_after("Transactions") == "2"
    assert page.value_after("Total spent") == rupees(100.0)


def test_largest_expense_tile_falls_back_to_the_category(
    logged_in_client, user, add_expense
):
    """Tiles: with no description the tile shows the category beneath the amount."""
    add_expense(user["id"], 900.0, "Bills", today_iso(), None)
    add_expense(user["id"], 10.0, "Food", today_iso(), "Snack")

    page = get_page(logged_in_client)

    assert page.value_after("Largest expense") == rupees(900.0)
    assert page.value_after("Largest expense", 2) == "Bills"


# ------------------------------------------------------------------ #
# Comparison with the previous period                                 #
# ------------------------------------------------------------------ #


def test_no_previous_spending_says_nothing_to_compare_and_shows_no_percent(
    logged_in_client, user, add_expense, rng
):
    """Comparison: previous total 0 gives the 'to compare' message, no percent."""
    add_expense(user["id"], 100.0, "Food", today_iso(), "Lunch")

    page = get_page(logged_in_client)

    assert f"No spending in the previous {rng['days']} days to compare" in page.text
    assert f"Compared with the previous {rng['days']} days" in page.text
    assert not re.search(r"\(\d+%\)", page.text)
    assert not re.search(r"\b(Up|Down) ₹", page.text)


def test_up_from_the_previous_period(logged_in_client, user, add_expense):
    """Comparison: 5107.50 now vs 2000 before reads 'Up ₹3,107.50 (155%)'."""
    info = resolve_analytics_range("3m")
    add_expense(user["id"], 5107.50, "Bills", today_iso(), "Now")
    add_expense(user["id"], 2000.0, "Bills", info["previous_end"], "Before")

    page = get_page(logged_in_client, {"range": "3m"})

    assert f"Up ₹3,107.50 (155%) from the previous {info['days']} days" in page.text
    assert page.value_after("Total spent") == rupees(5107.50)
    assert "No spending in the previous" not in page.text


def test_down_from_the_previous_period(logged_in_client, user, add_expense):
    """Comparison: 1600 now vs 2000 before reads 'Down ₹400.00 (20%)'."""
    info = resolve_analytics_range("3m")
    add_expense(user["id"], 1600.0, "Bills", today_iso(), "Now")
    add_expense(user["id"], 2000.0, "Bills", info["previous_end"], "Before")

    page = get_page(logged_in_client, {"range": "3m"})

    assert f"Down ₹400.00 (20%) from the previous {info['days']} days" in page.text


def test_same_total_reads_no_change(logged_in_client, user, add_expense):
    """Comparison: equal totals read 'No change', never 'Up ₹0.00'."""
    info = resolve_analytics_range("3m")
    add_expense(user["id"], 500.0, "Food", today_iso(), "Now")
    add_expense(user["id"], 500.0, "Food", info["previous_end"], "Before")

    page = get_page(logged_in_client, {"range": "3m"})

    assert f"No change from the previous {info['days']} days" in page.text
    assert "₹0.00 (0%)" not in page.text


def test_previous_period_edges_are_inclusive_and_nothing_older_counts(
    logged_in_client, user, add_expense
):
    """Comparison: previous_start and previous_end count; the day before does not."""
    info = resolve_analytics_range("3m")
    add_expense(user["id"], 300.0, "Food", info["start"], "Range start")
    add_expense(user["id"], 100.0, "Food", info["previous_end"], "Previous end")
    add_expense(user["id"], 100.0, "Food", info["previous_start"], "Previous start")
    add_expense(
        user["id"], 9999.0, "Food", iso_before(info["previous_start"], 1), "Too old"
    )

    page = get_page(logged_in_client, {"range": "3m"})

    assert f"Up ₹100.00 (50%) from the previous {info['days']} days" in page.text
    assert "9,999" not in page.text


def test_comparison_shows_both_totals(logged_in_client, user, add_expense):
    """Comparison: the panel lists this period's and the previous period's total."""
    info = resolve_analytics_range("3m")
    add_expense(user["id"], 1234.0, "Food", today_iso(), "Now")
    add_expense(user["id"], 321.0, "Food", info["previous_end"], "Before")

    page = get_page(logged_in_client, {"range": "3m"})

    assert rupees(1234.0) in page.text
    assert rupees(321.0) in page.text


def test_comparison_direction_is_stated_in_words(logged_in_client, user, add_expense):
    """Accessibility: 'Up' and 'Down' appear as words, not only as colour."""
    info = resolve_analytics_range("3m")
    add_expense(user["id"], 100.0, "Food", today_iso(), "Now")
    add_expense(user["id"], 50.0, "Food", info["previous_end"], "Before")
    up = get_page(logged_in_client, {"range": "3m"})

    other = db.get_db()
    try:
        other.execute("UPDATE expenses SET amount = 500 WHERE description = 'Before'")
        other.commit()
    finally:
        other.close()
    down = get_page(logged_in_client, {"range": "3m"})

    assert "Up ₹50.00 (100%)" in up.text
    assert "Down ₹400.00 (80%)" in down.text


# ------------------------------------------------------------------ #
# Monthly trend                                                       #
# ------------------------------------------------------------------ #


@pytest.mark.parametrize("key, months", [("3m", 3), ("6m", 6), ("12m", 12)])
def test_trend_has_one_row_per_month(logged_in_client, user, add_expense, key, months):
    """Trend: the list has one row per calendar month, labelled like 'Dec 2026'."""
    add_expense(user["id"], 100.0, "Food", today_iso(), "Lunch")
    info = resolve_analytics_range(key)

    rows = get_page(logged_in_client, {"range": key}).trend_rows()

    assert len(rows) == months
    labels = month_labels(info["start"], info["end"])
    for row, label in zip(rows, labels):
        assert label in row["text"]


def test_trend_shows_zero_months_and_marks_only_the_current_month(
    logged_in_client, user, add_expense, rng
):
    """Trend: empty months show ₹0.00; only the last row says 'so far'."""
    add_expense(user["id"], 100.0, "Food", rng["start"], "First day")
    add_expense(user["id"], 200.0, "Food", rng["end"], "Today")

    rows = get_page(logged_in_client).trend_rows()

    assert rupees(100.0) in rows[0]["text"]
    for row in rows[1:-1]:
        assert "₹0.00" in row["text"]
    assert rupees(200.0) in rows[-1]["text"]
    assert [("so far" in row["text"]) for row in rows] == [False] * 5 + [True]


def test_trend_bars_are_scaled_to_the_biggest_month(
    logged_in_client, user, add_expense, rng
):
    """Trend: <progress> max is the largest month, which is full; empty ones are 0."""
    add_expense(user["id"], 100.0, "Food", rng["start"], "First day")
    add_expense(user["id"], 400.0, "Food", rng["end"], "Today")

    rows = get_page(logged_in_client).trend_rows()
    values = [float(row["progress"]["value"]) for row in rows]
    maxima = {float(row["progress"]["max"]) for row in rows}

    assert maxima == {400.0}
    assert values == [100.0, 0, 0, 0, 0, 400.0]


def test_trend_sums_expenses_in_the_same_month(
    logged_in_client, user, add_expense, rng
):
    """Trend: two expenses in the current month show as one total."""
    add_expense(user["id"], 120.25, "Food", rng["end"], "A")
    add_expense(user["id"], 79.75, "Bills", rng["end"], "B")

    rows = get_page(logged_in_client).trend_rows()

    assert rupees(200.0) in rows[-1]["text"]


# ------------------------------------------------------------------ #
# Category breakdown                                                  #
# ------------------------------------------------------------------ #


def test_category_rows_are_sorted_by_amount_with_totals(
    logged_in_client, user, add_expense
):
    """Categories: one row per category, largest first, with its amount."""
    add_expense(user["id"], 100.0, "Transport", today_iso(), "Bus")
    add_expense(user["id"], 900.0, "Bills", today_iso(), "Rent")
    add_expense(user["id"], 300.0, "Food", today_iso(), "Dinner")
    add_expense(user["id"], 200.0, "Food", today_iso(), "Lunch")

    rows = get_page(logged_in_client).category_rows()

    assert [r["name"] for r in rows] == ["Bills", "Food", "Transport"]
    assert rupees(900.0) in rows[0]["text"]
    assert rupees(500.0) in rows[1]["text"]
    assert rupees(100.0) in rows[2]["text"]


def test_category_percentages_add_up_to_100(logged_in_client, user, add_expense):
    """Categories: three equal shares (33/33/33) are adjusted to total 100."""
    for name in ["Food", "Bills", "Health"]:
        add_expense(user["id"], 100.0, name, today_iso(), name)

    rows = get_page(logged_in_client).category_rows()

    assert len(rows) == 3
    assert sum(r["percent"] for r in rows) == 100


def test_category_percentages_for_a_spread_of_categories_add_up_to_100(
    logged_in_client, user, add_expense
):
    """Categories: the spec's demo-style spread still adds up to 100."""
    amounts = {
        "Bills": 1850.0,
        "Shopping": 1299.0,
        "Entertainment": 649.0,
        "Food": 560.5,
        "Health": 499.0,
        "Transport": 150.0,
        "Other": 100.0,
    }
    for name, amount in amounts.items():
        add_expense(user["id"], amount, name, today_iso(), name)

    rows = get_page(logged_in_client).category_rows()

    assert [r["name"] for r in rows] == list(amounts)
    assert [r["percent"] for r in rows] == [36, 25, 13, 11, 10, 3, 2]
    assert sum(r["percent"] for r in rows) == 100


def test_categories_are_new_when_nothing_was_spent_before(
    logged_in_client, user, add_expense
):
    """Categories: with an empty previous period every row says 'New this period'."""
    add_expense(user["id"], 100.0, "Food", today_iso(), "Lunch")
    add_expense(user["id"], 200.0, "Bills", today_iso(), "Rent")

    rows = get_page(logged_in_client).category_rows()

    assert len(rows) == 2
    assert all("New this period" in r["text"] for r in rows)


def test_category_change_up_down_same_and_new(logged_in_client, user, add_expense):
    """Categories: each row states its change against the previous period."""
    info = resolve_analytics_range("3m")
    prev = info["previous_end"]
    add_expense(user["id"], 300.0, "Food", today_iso(), "Now food")  # up 200
    add_expense(user["id"], 100.0, "Food", prev, "Before food")
    add_expense(user["id"], 100.0, "Shopping", today_iso(), "Now shopping")  # down 250
    add_expense(user["id"], 350.0, "Shopping", prev, "Before shopping")
    add_expense(user["id"], 70.0, "Bills", today_iso(), "Now bills")  # same
    add_expense(user["id"], 70.0, "Bills", prev, "Before bills")
    add_expense(user["id"], 40.0, "Health", today_iso(), "Now health")  # new

    rows = {
        r["name"]: r["text"]
        for r in get_page(logged_in_client, {"range": "3m"}).category_rows()
    }

    assert "Up ₹200.00" in rows["Food"]
    assert "Down ₹250.00" in rows["Shopping"]
    assert "No change" in rows["Bills"]
    assert "New this period" in rows["Health"]


def test_category_rows_use_the_category_bar_classes(
    logged_in_client, user, add_expense
):
    """Template: bars reuse the profile page's category-bar--<name> classes."""
    add_expense(user["id"], 100.0, "Entertainment", today_iso(), "Film")

    page = get_page(logged_in_client)

    assert "category-bar--entertainment" in page.markup
    assert "category-row" in page.markup


# ------------------------------------------------------------------ #
# Largest expenses                                                    #
# ------------------------------------------------------------------ #


def test_largest_expenses_lists_the_top_five_largest_first(
    logged_in_client, user, add_expense
):
    """Largest: only 5 rows, sorted by amount descending, smaller ones left out."""
    for amount in [10.0, 70.0, 30.0, 60.0, 20.0, 50.0, 40.0]:
        add_expense(user["id"], amount, "Food", today_iso(), f"Item {int(amount)}")

    rows = get_page(logged_in_client).largest_rows()

    assert [row[3] for row in rows] == [rupees(a) for a in [70, 60, 50, 40, 30]]
    assert [row[1] for row in rows] == [f"Item {a}" for a in [70, 60, 50, 40, 30]]


def test_largest_expenses_with_fewer_than_five_shows_them_all(
    logged_in_client, user, add_expense
):
    """Largest: two expenses give two rows."""
    add_expense(user["id"], 10.0, "Food", today_iso(), "Small")
    add_expense(user["id"], 20.0, "Food", today_iso(), "Bigger")

    rows = get_page(logged_in_client).largest_rows()

    assert [row[1] for row in rows] == ["Bigger", "Small"]


def test_largest_expenses_row_shows_date_description_badge_and_amount(
    logged_in_client, user, add_expense, rng
):
    """Largest: date in short form, description, category badge and amount."""
    add_expense(user["id"], 1850.0, "Bills", rng["start"], "Electricity bill")

    page = get_page(logged_in_client)
    row = page.largest_rows()[0]

    assert row[0] == short(rng["start"])
    assert row[1] == "Electricity bill"
    assert row[2] == "Bills"
    assert row[3] == rupees(1850.0)
    assert re.search(r'class="[^"]*\bbadge\b[^"]*\bbadge-bills\b[^"]*"', page.markup)


def test_largest_expenses_shows_no_description_placeholder(
    logged_in_client, user, add_expense
):
    """Largest: an expense without a description reads 'No description'."""
    add_expense(user["id"], 80.0, "Other", today_iso(), None)

    row = get_page(logged_in_client).largest_rows()[0]

    assert row[1] == "No description"


def test_largest_expenses_has_no_edit_or_delete_links(
    logged_in_client, user, add_expense
):
    """Largest: the page is read-only, so no per-expense edit/delete links."""
    expense_id = add_expense(user["id"], 80.0, "Other", today_iso(), "Thing")

    page = get_page(logged_in_client)

    assert f"/expenses/{expense_id}/edit" not in page.markup
    assert f"/expenses/{expense_id}/delete" not in page.markup
    assert not re.search(r"/expenses/\d+/(edit|delete)", page.markup)


def test_page_has_no_forms(logged_in_client, user, add_expense):
    """Template: the analytics page adds no forms."""
    add_expense(user["id"], 80.0, "Other", today_iso(), "Thing")

    page = get_page(logged_in_client)

    assert "<form" not in page.markup


# ------------------------------------------------------------------ #
# Security and isolation                                              #
# ------------------------------------------------------------------ #


def test_other_users_expenses_never_appear(
    logged_in_client, user, second_user, add_expense, rng
):
    """Isolation: another user's current and previous spending is invisible."""
    add_expense(user["id"], 100.0, "Food", today_iso(), "Mine")
    add_expense(second_user["id"], 77777.0, "Shopping", today_iso(), "Secret shoes")
    add_expense(second_user["id"], 55555.0, "Bills", rng["previous_end"], "Secret rent")

    page = get_page(logged_in_client)

    assert page.value_after("Total spent") == rupees(100.0)
    assert page.value_after("Transactions") == "1"
    assert "Secret shoes" not in page.markup
    assert "Secret rent" not in page.markup
    assert "77,777" not in page.markup
    assert "55,555" not in page.markup
    assert f"No spending in the previous {rng['days']} days to compare" in page.text


def test_user_with_only_another_users_data_sees_the_empty_state(
    logged_in_client, second_user, add_expense
):
    """Isolation: a user with no expenses of their own gets the empty state."""
    add_expense(second_user["id"], 500.0, "Food", today_iso(), "Not mine")

    page = get_page(logged_in_client)

    assert EMPTY_TITLE in page.text
    assert "Not mine" not in page.markup


def test_user_id_in_the_query_string_is_ignored(
    logged_in_client, second_user, add_expense
):
    """Isolation: the data comes from the session, not from query parameters."""
    add_expense(second_user["id"], 500.0, "Food", today_iso(), "Not mine")

    page = get_page(
        logged_in_client, {"user_id": str(second_user["id"]), "user": "other"}
    )

    assert EMPTY_TITLE in page.text
    assert "Not mine" not in page.markup


def test_script_description_is_escaped(logged_in_client, user, add_expense):
    """Security: a <script> description is plain text in the tile and the table."""
    add_expense(user["id"], 500.0, "Food", today_iso(), SCRIPT)

    page = get_page(logged_in_client)

    assert SCRIPT not in page.markup
    assert page.markup.count(ESCAPED_SCRIPT) >= 2  # largest tile and table row
    assert page.largest_rows()[0][1] == SCRIPT
    assert page.value_after("Largest expense", 2) == SCRIPT


def test_amounts_use_rupees_never_dollars(logged_in_client, user, add_expense):
    """Currency: money is shown with ₹ and the page has no $ sign."""
    add_expense(user["id"], 1234.5, "Food", today_iso(), "Lunch")

    page = get_page(logged_in_client)

    assert rupees(1234.5) in page.text
    assert "$" not in page.text
    assert "$" not in page.markup


def test_amounts_use_indian_digit_grouping(logged_in_client, user, add_expense):
    """Currency: a lakh-scale total is grouped the Indian way (₹1,23,456.00)."""
    add_expense(user["id"], 123456.0, "Bills", today_iso(), "Big")

    page = get_page(logged_in_client)

    assert page.value_after("Total spent") == "₹1,23,456.00"


def test_analytics_view_does_not_change_the_data(logged_in_client, user, add_expense):
    """Read-only: viewing the page, in any range, writes nothing."""
    add_expense(user["id"], 100.0, "Food", today_iso(), "Lunch")

    for key in ["3m", "6m", "12m", "bogus"]:
        get_page(logged_in_client, {"range": key})

    conn = db.get_db()
    try:
        rows = conn.execute("SELECT amount, description FROM expenses").fetchall()
    finally:
        conn.close()
    assert [(r["amount"], r["description"]) for r in rows] == [(100.0, "Lunch")]
