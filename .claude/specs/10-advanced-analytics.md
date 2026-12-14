# Spec: Advanced Analytics Page

## Overview
Step 10 turns the "Coming soon" placeholder at `/analytics` into a real analytics page. The profile page (Steps 4–6) answers "what did I spend in this window?". This page answers the longer-term questions: "how is my spending trending month by month?", "am I spending more or less than before?", "which categories are growing?" and "what were my biggest expenses?".

The page is read-only. It adds no forms and writes no data. It reads the signed-in user's expenses through the existing `get_expenses_by_user()` helper and works the numbers out in Python, the same way the profile page does.

This step does five things:
- Adds a **range selector** (Last 3, 6 or 12 months) driven by `?range=3m|6m|12m`, so every view has a shareable URL and needs no JavaScript.
- Shows **summary tiles**: total spent, average per day, number of transactions and the largest single expense.
- Shows a **comparison with the previous period**: the same number of days immediately before the selected range, with the change in rupees and in percent.
- Shows a **monthly trend**: one bar per calendar month in the range, zero-filled so a month with no spending still appears.
- Shows a **category breakdown with change**: each category's amount, share of the total and change against the previous period, plus a **Largest expenses** list (top 5).

The nav link to `/analytics` and its sign-in guard already exist (`base.html`, `app.py`). This step replaces the page body behind them.

### Range behaviour
- `?range=` accepts `3m`, `6m` or `12m`. Missing, empty or unknown values fall back to the default `6m`. There is no error and the status is always 200, because this is a choice from a fixed list, not typed-in data.
- A range is **calendar-month aligned and ends today**:
  - **Start:** the first day of the month that is `N - 1` months before the current month. Example: on 14 Dec 2026, `3m` starts on 1 Oct 2026, `6m` on 1 Jul 2026 and `12m` on 1 Jan 2026.
  - **End:** today, inclusive. The current month is therefore partial ("so far").
  - **Days:** the number of days from start to end, both inclusive. On 14 Dec 2026 this is 75 for `3m`, 167 for `6m` and 348 for `12m`.
- The **previous period** has the same number of days and ends the day before the range starts. Example: on 14 Dec 2026, the previous period for `3m` is 18 Jul – 30 Sep 2026. Using the same length keeps the comparison fair even though the current month is partial.
- The months in the trend run from the start month to the current month. Every month appears, including months with no expenses.

### Comparison behaviour
- Previous total is more than 0: show the change in rupees and a whole-number percent, with a word as well as an arrow, e.g. "Up ₹3,107.50 (155%) from the previous 75 days" or "Down ₹400.00 (20%) …". The percent is `round(abs(change) * 100 / previous_total)`.
- Same total: "No change from the previous 75 days".
- Previous total is 0 and current total is more than 0: "No spending in the previous 75 days to compare". Show no percent, never divide by zero.
- Both are 0: show the page's empty state (see below). Show no comparison.
- Direction must not rely on colour alone: the words "Up" and "Down" always appear.

## Depends on
- **Step 1 (Database setup):** the `expenses` table, with `date` stored as ISO `YYYY-MM-DD` text, and `get_db()`.
- **Step 3 (Login and logout):** `session["user_id"]` identifies the signed-in user.
- **Step 4 (Profile page):** `summarise_categories()`, the `inr` and `short_date` template filters, and the stat tile, panel, category bar and empty-state styles.
- **Step 5 (Backend routes for profile page):** `get_expenses_by_user(user_id, start_date, end_date)`.
- **Steps 7–9 (Add, edit, delete expense):** so the data being analysed can be corrected and the empty state can link to `add_expense`.
- The `/analytics` route, the `analytics.html` placeholder and the "Analytics" nav link, which already exist from the earlier "Analytics page added" commit.

## Routes
No new routes. The existing route changes:

- `GET /analytics` (existing, logged-in only):
  - Keep the sign-in guard and the "user no longer exists" guard unchanged (flash "Please sign in to view analytics." and redirect to `login`).
  - Read `?range=` and resolve it with one helper call (see "Files to change").
  - Fetch the user's expenses for the range and for the previous period with `get_expenses_by_user()`, called twice.
  - Build the template context with one helper call and render `analytics.html`. The route only fetches data and renders: no calculations inline.
  - Always status 200.

## Database changes
No database changes. There are no new tables, columns or constraints, and no new helpers in `database/db.py`. `get_expenses_by_user()` already filters by an inclusive `start_date`/`end_date` with a parameterised `BETWEEN ? AND ?`, and it is called twice per request. All totals, groupings and comparisons are calculated in `app.py` from the returned rows, as `summarise_categories()` already does for the profile page.

## Templates
- **Create:** none.
- **Modify:** `templates/analytics.html`. Replace the "Coming soon" card with the page below. It keeps extending `base.html`, and keeps the title "Analytics · Spendly".
  - **Header:** `<h1>` "Analytics" with a one-line subtitle, plus a range selector: a `<nav class="period-filter" aria-label="Analytics range">` with three links to `url_for('analytics', range=...)`. The active link has the existing `period-filter-link--active` class and `aria-current="page"`.
  - **Caption:** one line under the header, e.g. "01 Jul 2026 to 14 Dec 2026 · compared with 15 Jan 2026 to 30 Jun 2026", formatted with the `short_date` filter (which zero-pads the day).
  - **Empty state:** when there are no expenses in the selected range, show only the header, the selector and an empty-state panel: "No expenses in the last 6 months" with a link to `url_for('add_expense')`. Do not render the tiles or the panels below.
  - **Summary tiles:** reuse `stat-tile` markup: Total spent (primary tile), Average per day, Transactions, Largest expense. Largest expense shows the amount, with the description or category beneath it.
  - **Comparison panel:** "Compared with the previous N days", showing the previous total and the change sentence from "Comparison behaviour".
  - **Monthly trend panel:** an ordered list with one row per month: the label ("Dec 2026", plus "so far" for the current month), the amount and a bar. Use `<progress>` (as the category breakdown does), with `max` set to the largest month's total so the biggest bar is full. A month with no spending shows `₹0.00` and an empty bar.
  - **Category panel:** the same markup and classes as the profile page's "Spending by category" (`category-list`, `category-row`, `category-bar--<name>`), with an extra line per category for its change against the previous period ("Up ₹X", "Down ₹X", "No change" or "New this period").
  - **Largest expenses panel:** a table of the top 5 expenses in the range: date (`short_date`), description (or "No description"), category badge (`badge badge-<category>`) and amount (`inr`). Read-only: no Edit or Delete links.
  - Escape all user text with Jinja. Never use `|safe`.
- No change to `base.html`: the nav link and its active state already exist.

## Files to change
- `app.py`:
  - Add an `ANALYTICS_RANGES` dict (`3m`, `6m`, `12m`, with a label and a month count) and `DEFAULT_ANALYTICS_RANGE = "6m"`, in a new "Analytics helpers" section after the profile helpers.
  - Add `resolve_analytics_range(key, today=None)`. It returns a dict with `key`, `label`, `start`, `end`, `days`, `previous_start` and `previous_end` (ISO strings, plus the day count). Unknown keys become the default. It takes `today` so tests can pin the date.
  - Add `build_monthly_trend(expenses, start, end)`. It returns one dict per calendar month from the start month to the end month, each with `label`, `amount` and `is_current`. Every month is present, with amount `0` when there is no spending.
  - Add `compare_totals(current_total, previous_total, days)`. It returns a dict with `direction` (`up`, `down`, `same` or `none`), `amount` and `percent` (`None` when the previous total is 0), covering every case in "Comparison behaviour".
  - Add `compare_categories(current_categories, previous_categories)`. It takes two `summarise_categories()` results and returns each current category with its change against the previous one (`up`, `down`, `same` or `new`).
  - Add `build_analytics_context(range_info, expenses, previous_expenses)`. It returns the template variables: `range_info` (not `range`, which would shadow Jinja's built-in), `ranges` (for the selector), `trend_max` (the largest month's total, at least 1, for the bar `max`), `stats` (total, average per day, count, largest expense), `comparison`, `trend`, `categories` and `largest`.
  - `/analytics`: resolve the range, fetch both sets of expenses, build the context, render. Import nothing new from `database/db.py`.
  - Money is calculated in the same units the app already uses (`float` rupees from `REAL` columns). Round only when displaying, through the `inr` filter. Compare totals after rounding to 2 decimals, so floating-point noise doesn't make an unchanged total read "Up ₹0.00".
- `templates/analytics.html`: as described under Templates.
- `static/css/style.css`:
  - Replace the "Analytics (coming soon)" section (the `.analytics-section`, `.analytics-card`, `.analytics-badge`, `.analytics-title`, `.analytics-text` and `.analytics-back` rules, and their lines in the 600px media query) with a new "Analytics" section.
  - Reuse the existing profile classes wherever possible (`stat-tile`, `profile-panel`, `panel-title`, `category-*`, `badge-*`, `period-filter*`, the empty state). Add only what is missing: a page wrapper, the trend list, the comparison sentence and the per-category change line.
  - Use only existing `:root` tokens. No hardcoded hex values. The trend bar uses `--accent`.
  - At 375px wide, stack the panels in one column and let the tiles wrap, with no horizontal scrolling of the page. The Largest expenses table scrolls inside its own wrapper if it must.
- `.claude/CLAUDE.md`:
  - Add `analytics.html` to the architecture tree.
  - Add a `GET /analytics` row to the route table: "Implemented", with a one-line description of the `?range=3m|6m|12m` behaviour and "login required".
  - Update the `app.py` line in the tree if it needs to mention the analytics helpers.

## Files to create
- `tests/test_10-advanced-analytics.py`, written after the implementation with `/test-feature 10-advanced-analytics`.

## New dependencies
No new dependencies. Date maths uses only the standard library (`datetime`, `calendar`). Charts are plain HTML and CSS, with no charting library.

## Rules for implementation
- No SQLAlchemy or ORMs. Use raw `sqlite3` through `get_db()`.
- Parameterised queries only. This step adds no SQL: the range reaches the database only as `?` parameters through `get_expenses_by_user()`, as `.isoformat()` strings computed in Python, never as text from the query string.
- Passwords hashed with werkzeug. This step doesn't touch authentication.
- Use CSS variables. Never hardcode hex values.
- All templates extend `base.html`.
- **No DB logic in the route.** Don't add SQL to `app.py`. Reuse `get_expenses_by_user()` unchanged.
- **Every query stays scoped to the signed-in user**, via `user["id"]` from the loaded row, never from the query string.
- **Only a known range key reaches the date maths.** Resolve `?range=` against `ANALYTICS_RANGES` and fall back to the default. Never parse the raw value.
- **Route functions stay thin:** fetch data, build the context, render. The calculations live in helper functions, like `build_profile_context()`.
- **Never divide by zero.** Handle a zero previous total, a zero-day average and an empty list explicitly.
- **Read-only.** No forms, no `POST`, no data changes. Leave `static/js/main.js` unchanged: there is no JavaScript in this step.
- **Accessibility:**
  - The selector uses `aria-current="page"` on the active link.
  - Every bar is a `<progress>` with its amount shown as text beside it.
  - Up/down is stated in words, never by colour or arrow alone.
  - The page has one `<h1>`, and each panel has an `<h2>` that its `aria-labelledby` points to.
- Show money in rupees (`₹`) with Indian digit grouping, via the `inr` filter, never `$`.
- Don't add custom date ranges, export, budgets, forecasts, charts from a library, or per-category filtering. Don't change the profile page.

## Definition of done
Figures below assume the demo account (`demo@spendly.com` / `demo123`) seeded on 14 Dec 2026, so all 8 sample expenses fall in December and total ₹5,107.50.

- [ ] `python app.py` starts on port 5001 with no errors.
- [ ] `grep -nE "SELECT|INSERT|UPDATE|DELETE" app.py` returns nothing.
- [ ] Signed out, `/analytics` and `/analytics?range=3m` redirect to `/login` with "Please sign in to view analytics."
- [ ] Signed in, the "Analytics" nav link opens `/analytics` and is marked as the current page. The "Coming soon" text is gone.
- [ ] `/analytics` with no query string selects "Last 6 months" and shows: Total spent `₹5,107.50`, Transactions `8`, Average per day `₹30.58` (167 days), Largest expense `₹1,850.00` (Electricity bill).
- [ ] `/analytics?range=3m` shows Average per day `₹68.10` (75 days) and `?range=12m` shows `₹14.68` (348 days), with the same total.
- [ ] `?range=` (empty), `?range=bogus` and `?range=' OR 1=1 --` all behave like `6m`, return status 200, and never give a 500.
- [ ] The selected range link is highlighted and has `aria-current="page"`. The other two links are not.
- [ ] For the `6m` range, the trend shows 6 rows, Jul to Dec 2026. Jul to Nov show `₹0.00` with empty bars, and Dec shows `₹5,107.50`, a full bar and the words "so far".
- [ ] For the `6m` range, the category panel lists Bills `₹1,850.00` 36%, Shopping `₹1,299.00` 25%, Entertainment `₹649.00` 13%, Food `₹560.50` 11%, Health `₹499.00` 10%, Transport `₹150.00` 3% and Other `₹100.00` 2%, adding up to 100%.
- [ ] With no expenses in the previous period, the comparison panel says "No spending in the previous 167 days to compare", with no percent, and each category reads "New this period".
- [ ] After adding a `₹2,000.00` expense dated 10 Sep 2026 (the previous 75 days for `3m` are 18 Jul – 30 Sep), `?range=3m` says "Up ₹3,107.50 (155%) from the previous 75 days". Deleting that expense returns it to the "No spending … to compare" message.
- [ ] After lowering the current total below the previous one (for example by deleting current expenses), the comparison says "Down" with the amount and percent, in words.
- [ ] A user with no expenses in the range sees the empty state "No expenses in the last 6 months" with a link to `/expenses/add`, and no tiles or panels. The range selector still works.
- [ ] The Largest expenses table shows the 5 biggest expenses in the range, largest first, with date, description (or "No description"), category badge and amount, and has no Edit or Delete links.
- [ ] Signed in as another user (from `/seed-user` + `/seed-expense`), the page shows only that user's numbers. No demo rows ever appear.
- [ ] A description of `<script>alert(1)</script>` appears as plain text in the Largest expenses table and the largest-expense tile.
- [ ] Adding, editing or deleting an expense changes the analytics figures on the next page load.
- [ ] At 375px wide, the selector, tiles, trend, categories and table fit without the page scrolling horizontally, and every link is at least 40px tall.
- [ ] `static/css/style.css` contains no new hex colour values outside `:root`, and no `.analytics-badge` or "coming soon" rules remain.
- [ ] The profile page and the add, edit and delete pages look and behave exactly as before.
- [ ] `pytest` passes.
