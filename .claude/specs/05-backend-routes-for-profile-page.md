# Spec: Backend Routes for Profile Page

## Overview
Step 5 connects the profile page to real data. Step 4 built `/profile` with the full design (user card, summary stats, recent-transactions table, spending by category), but everything below the user card still comes from the hardcoded `SAMPLE_TRANSACTIONS` list in `app.py`. As a result, every signed-in user sees the same 8 December expenses, even users who have none.

This step does four things:
- Adds a read helper to `database/db.py` that returns the signed-in user's own rows from the `expenses` table.
- Has the `/profile` route pass those rows into `build_profile_context()`.
- Computes the stats from all of the user's expenses and limits only the table to the most recent ones.
- Removes the sample data.
- Adds a period filter with three options: **Today** (the default), **Last week** and **Last month**. It filters the whole page: the stats, the category breakdown and the table. (Added at the user's request; it was originally planned for a later step.)

Spec 04 set this up on purpose: the template already receives plain Python data in the shape the DB helper will return, so this step swaps the data source; the only markup added is the filter bar and period-aware empty states. It comes after the profile design (Step 4) and before the add, edit and delete expense routes (Steps 7–9), which will write the rows this page reads.

### Period filter
- The periods are rolling windows ending today, with both ends inclusive:
  - `today`: today only.
  - `week`: today and the 6 days before it (7 days).
  - `month`: today and the 29 days before it (30 days).
- The period is chosen with the query string `?period=today|week|month` via plain links, so no JavaScript is needed. A missing or unknown value falls back to `today`.
- "Today" means the server's local date (`date.today()`), the same clock `seed_db()` uses.

## Depends on
- **Step 1 (Database setup):** the current user `expenses` table (`id`, `user_id`, `amount REAL`, `category`, `date TEXT YYYY-MM-DD`, `description` which may be NULL, `created_at`), `get_db()`, `CATEGORIES`, and the seeded demo expenses.
- **Step 3 (Login and logout):** `session["user_id"]` identifies the signed-in user.
- **Step 4 (Profile page):** `profile.html`, `build_profile_context()`, `summarise_categories()`, `get_user_by_id()`, and the `inr` and `short_date` filters.

## Routes
No new routes.

- `GET /profile` (existing, logged-in only): keep the current sign-in guard and the "user no longer exists" guard unchanged. Read the optional `period` query parameter, falling back to `today` when it is missing or unknown. Replace the sample data with the user's real expenses in that period, fetched with the new helper using the `id` of the already-loaded `user` row.

## Database changes
No database changes. The `users` and `expenses` tables already hold everything this page shows. There is no index on `expenses.user_id`, which is fine at this data size, so don't add one in this step.

**New helper in `database/db.py`** (a read-only query, not a schema change):

- `get_expenses_by_user(user_id, start_date, end_date)` returns a list of plain dicts with the keys `id`, `date`, `description`, `category` and `amount`, one per expense belonging to `user_id` dated from `start_date` to `end_date` (both inclusive, `YYYY-MM-DD`).
  - Order the rows by `date DESC, id DESC`. Dates are ISO text, so text order is date order, and the `id` breaks ties: several seeded rows share a date.
  - Use a single parameterised query with `WHERE user_id = ? AND date BETWEEN ? AND ?`.
  - Follow the existing `conn = get_db()` / `try` / `finally: conn.close()` pattern, and convert each row with `dict(row)` before the connection closes.
  - Return `[]` when the user has no expenses in the range.

## Templates
- **Create:** none.
- **Modify:** `templates/profile.html`:
  - Description cell: a NULL description shows `—` instead of the word `None`: `{{ t.description or '—' }}`.
  - Period filter: a `<nav class="period-filter" aria-label="Time period">` between the user card and the stats. It holds one link per period built with `url_for('profile', period=...)`. The active link gets `period-filter-link--active` and `aria-current="page"`.
  - Empty states: worded for the selected period. The table shows "No expenses today", "No expenses in the last 7 days" or "No expenses in the last 30 days", suggests picking another period, and keeps the `add_expense` link. The category panel shows "No spending to break down …".

## Files to change
- `database/db.py`: add `get_expenses_by_user(user_id, start_date, end_date)`.
- `app.py`:
  - Import `get_expenses_by_user` and `timedelta`. Remove the unused `get_db` import, since routes must not touch the DB directly.
  - Delete `SAMPLE_TRANSACTIONS` and its "Sample data (Step 4 only…)" banner comment.
  - Add `PERIODS` (key → label, `days_back`, phrase), `DEFAULT_PERIOD = "today"` and `get_period_range(period, today=None)`, which returns inclusive `(start, end)` ISO dates.
  - Change `build_profile_context(user, transactions=SAMPLE_TRANSACTIONS)` to `build_profile_context(user, expenses, period)`, with no default argument.
    - Compute `stats.total_spent`, `stats.transaction_count` and `categories` from **all** of `expenses` (all of them in the period).
    - Pass only the first `RECENT_TRANSACTIONS_LIMIT` items (a module-level constant set to `10`) as `transactions`.
    - Also return `period` (the selected key, label and phrase) and `periods` (key and label for each option, in order).
    - Update the docstring, which still says the transactions are sample data.
  - `/profile`: read and validate `period`, get the date range, call `get_expenses_by_user(user["id"], start_date, end_date)`, and pass the result to `build_profile_context()`.
- `templates/profile.html`: the NULL-description fallback, the filter bar and the period-aware empty states described above.
- `static/css/style.css`: a new "Profile period filter" section (a segmented control using `:root` tokens and 40px tap targets), plus a 600px rule that stretches it to full width.
- `.claude/CLAUDE.md`: in the route table, change the `/profile` row from "(sample transactions; real expenses in a later step)" to say that it shows the user's real expenses.


## New dependencies
No new dependencies.

## Rules for implementation
- No SQLAlchemy or ORMs. Use raw `sqlite3` through `get_db()`.
- Parameterised queries only: `WHERE user_id = ?`, never f-strings or string concatenation in SQL.
- Passwords hashed with werkzeug. This step doesn't touch authentication; leave `create_user` and `verify_user` unchanged.
- Use CSS variables; never hardcode hex values. The filter bar's styles use only existing `:root` tokens.
- All templates extend `base.html`. `profile.html` already does; keep it that way.
- **No DB logic in the route.** The SQL lives only in `database/db.py`. `/profile` stays "load the user, fetch expenses, build the context, render".
- **Every query is scoped to the signed-in user.** Take the user id from the loaded `user` row, never from a query string or form field.
- **Stats come from all expenses in the period, not the limited list.** Total spent, transaction count, top category and the category breakdown must reflect every expense the user has in the selected period. Only the "Recent transactions" table is limited to 10 rows.
- **The period is filtered in SQL** with a parameterised `BETWEEN ? AND ?`, never by building SQL from the query string. Only the three known keys are accepted; anything else becomes `today`.
- Reuse `summarise_categories()` and the `inr` and `short_date` filters as they are. Format money in rupees (`₹`) with Indian digit grouping, never `$` or USD.
- Keep the empty states working for a period with no expenses: `summarise_categories([])` returns `[]`, the top category is `"—"` and the total is `₹0.00`.
- No JavaScript: leave `static/js/main.js` unchanged. The filter is plain links.
- Don't implement custom date ranges or the expense routes (Steps 7–9). The `add_expense` link in the empty state stays pointing at the stub.

## Definition of done
- [ ] `python app.py` starts on port 5001 with no errors.
- [ ] `grep -n "SAMPLE_TRANSACTIONS" app.py` returns nothing.
- [ ] `grep -n "get_db" app.py` returns nothing.
- [ ] `grep -n "SELECT" app.py` returns nothing: all SQL is in `database/db.py`.
- [ ] The filter bar shows Today, Last week and Last month. Today is active by default (`aria-current="page"`), and each link goes to `/profile?period=today|week|month`.
- [ ] Signed in as `demo@spendly.com` / `demo123` on 11 Dec 2026 (4 seeded expenses are dated that day), the results are:
  - `/profile` and `?period=today`: Total spent `₹2,288.00`, Transactions `4`, Top category `Shopping`.
  - `?period=week`: `₹2,937.00`, `6`, `Shopping`.
  - `?period=month`: all 8 expenses, `₹5,107.50`, `8`, `Bills`.
- [ ] `?period=year` or any other unknown value shows the same results as Today, with Today active.
- [ ] The demo user's table is newest first. Rows with the same date are ordered by most recently added.
- [ ] Signed in as a user created with `/seed-user` who has expenses from `/seed-expense`, `/profile` shows only that user's expenses and totals in each period. None of the demo user's rows appear.
- [ ] For a period with no expenses, `/profile` shows Total spent `₹0.00`, Transactions `0`, Top category `—`, the "No expenses today" (or "in the last 7 days" / "in the last 30 days") empty state with its link, and the empty category message. Nothing errors.
- [ ] Expenses dated before the period's start or after today never appear.
- [ ] After seeding more than 10 expenses in one period, the table shows exactly 10 rows (the newest), while Transactions, Total spent and the category breakdown include every expense in the period.
- [ ] At 375px wide, the filter bar spans the full width and all three options fit, each at least 40px tall.
- [ ] The category percentages add up to 100 for any user with expenses.
- [ ] An expense with a NULL description shows `—` in the description column, not `None`.
- [ ] Signed out, visiting `/profile` still redirects to `/login` with "Please sign in to view your profile."
- [ ] `/expenses/add`, `/expenses/<id>/edit` and `/expenses/<id>/delete` are still the Step 7–9 stubs.
