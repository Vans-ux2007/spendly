# Spec: Date Filter for Profile Page

## Overview
Step 6 lets a signed-in user filter the profile page by a **custom date range**. Step 5 added three fixed, rolling periods (Today, Last week, Last month) as plain links. It explicitly left custom ranges for later. Users still can't answer questions such as "what did I spend from 1 to 5 December?" or "what did I spend on 8 December?".

This step adds a small start/end date form next to the existing period filter. Submitting it filters the whole page (the stats, the category breakdown and the recent-transactions table) to expenses dated from the start date to the end date, both inclusive.
- The three presets keep working exactly as before.
- The filter is driven entirely by the query string (`?start=YYYY-MM-DD&end=YYYY-MM-DD`), submitted by a plain `GET` form, so no JavaScript is needed and every filtered view has a shareable URL.
- It reuses `get_expenses_by_user(user_id, start_date, end_date)` from Step 5 unchanged, so no database work is needed.

It comes after the profile page reads real data (Step 5) and before the add, edit and delete expense routes (Steps 7–9).

### Filter behaviour
- **No custom range:** if both `start` and `end` are missing or empty, the page behaves exactly as in Step 5. `?period=today|week|month` picks the preset, and a missing or unknown value falls back to `today`.
- **Single date:** if only one of `start` or `end` is given (the other missing or empty), show the expenses of just that one date. It is treated as a range where start equals end. Any `period` value is ignored.
- **Custom range:** if both `start` and `end` are present and valid, they are used. Any `period` value is ignored.
- **Validation:** checked in this order, and the first failure wins:
  1. Any given value is not exactly `YYYY-MM-DD` (10 characters, ASCII digits and dashes) or not a real calendar date (e.g. `2026-02-30`, `abc`, `20261201`): "Enter dates as YYYY-MM-DD."
  2. Both are given and `start` is after `end`: "Start date must be on or before the end date."
- **On a validation error:**
  - The page responds with **status 400**.
  - It shows the error message above the form.
  - It falls back to the default **Today** preset for the data, with Today marked active.
  - It never returns a 500.
- **Dates in the future or far in the past are allowed.** They simply match no expenses (or all of them). There is no maximum range length.
- **Wording:** a custom range is described as "from 01 Dec 2026 to 05 Dec 2026". When start equals end, it reads "on 08 Dec 2026". The empty states use this wording, e.g. "No expenses from 01 Dec 2026 to 05 Dec 2026".

## Depends on
- **Step 1 (Database setup):** the `expenses` table, with `date` stored as ISO `YYYY-MM-DD` text.
- **Step 3 (Login and logout):** `session["user_id"]` identifies the signed-in user.
- **Step 4 (Profile page):** `profile.html`, `build_profile_context()`, `summarise_categories()`, and the `inr` and `short_date` filters.
- **Step 5 (Backend routes for profile page):** `get_expenses_by_user(user_id, start_date, end_date)`, `PERIODS`, `DEFAULT_PERIOD`, `get_period_range()`, the period filter bar and the period-aware empty states.

## Routes
No new routes.

- `GET /profile` (existing, logged-in only):
  - Keep the sign-in guard and the "user no longer exists" guard unchanged.
  - Resolve the filter from `request.args` with one helper call (see "Files to change"). That call returns the active range and an optional error.
  - Fetch the user's expenses in that range with `get_expenses_by_user(user["id"], start, end)`.
  - Render `profile.html` with status `400` if there was an error, otherwise `200`.

## Database changes
No database changes. `get_expenses_by_user()` already filters by an inclusive `start_date`/`end_date` with a parameterised `BETWEEN ? AND ?`, and it is reused as is. No new helpers in `database/db.py`.

## Templates
- **Create:** none.
- **Modify:** `templates/profile.html`:
  - **Filter area:** wrap the existing `<nav class="period-filter">` and a new form in a `<div class="profile-filters">`, placed between the user card and the stats.
  - **The date form:**
    - `<form class="date-range" method="get" action="{{ url_for('profile') }}" aria-label="Custom date range">` with two labelled `<input type="date">` fields.
    - Start: `id="range-start"`, `name="start"`, label "From".
    - End: `id="range-end"`, `name="end"`, label "To".
    - Both inputs have the class `form-input`. They are **not** `required`, so a single date can be submitted.
    - An "Apply" submit button.
    - Both inputs are pre-filled with the active range's start and end. For the Today preset, both are today.
  - **Clear link:** shown only while a custom range is active. It is labelled "Clear" and links to `url_for('profile')`.
  - **Active state:**
    - When a custom range is active, none of the three preset links has `period-filter-link--active` or `aria-current`.
    - The preset links stay `url_for('profile', period=...)`, so clicking one drops `start` and `end`.
  - **Range caption:** a short line under the filters, e.g. "Showing expenses from 01 Dec 2026 to 05 Dec 2026" (or "today", "in the last 7 days", "on 08 Dec 2026"), built from `period.phrase`.
  - **Error message:** when `error` is set, show it in a `<p class="date-range-error" role="alert">` directly above the form.
  - **Empty states:** keep using `period.phrase`, which now also covers custom ranges, as described in "Filter behaviour".

## Files to change
- `app.py`:
  - Add `parse_iso_date(value)`. It returns a `date` for a string that is exactly `YYYY-MM-DD` and a real date, and returns `None` otherwise. Check the format strictly, because `date.fromisoformat` also accepts forms like `20261201`.
  - Add `format_short_date(value)`, the "10 Dec 2026" formatting. Have the existing `short_date` template filter call it, so the phrase and the table use identical formatting.
  - Add `resolve_date_filter(args, today=None)`:
    - Returns `(period, error)`. `period` is a dict with `key`, `label`, `phrase`, `start` and `end` (ISO strings); `error` is a message string or `None`.
    - Custom ranges use `key="custom"` and `label="Custom range"`.
    - Presets keep their `PERIODS` label and phrase, plus their computed `start` and `end` from `get_period_range()`.
    - On a validation error, it returns the default preset together with the error.
  - Change `build_profile_context(user, expenses, period)` so `period` is this resolved dict instead of a `PERIODS` key. The returned `period` is that dict, and `periods` is unchanged. Update the docstring.
  - `/profile`: replace the inline `period` parsing with `resolve_date_filter(request.args)`. Pass `error` to the template, and return status `400` when it is set.
- `templates/profile.html`: the filter wrapper, date form, Clear link, range caption, error message and active-state change described above.
- `static/css/style.css`:
  - Add a new "Profile date range" section after "Profile period filter", using only existing `:root` tokens:
    - `.profile-filters`: a flex row that wraps, with the presets and form side by side on wide screens.
    - `.date-range`: inputs and button in one row.
    - `.date-range-error`: uses `--danger` / `--danger-light`.
    - The caption, muted.
    - 40px minimum tap targets.
  - In the 600px media query, stack the form fields full width.
- `.claude/CLAUDE.md`: in the route table, extend the `/profile` row to mention the custom `?start=YYYY-MM-DD&end=YYYY-MM-DD` range, which overrides `period` and gives a 400 with an error message for invalid input.

## Files to create
None.

## New dependencies
No new dependencies. Strict date-format checking uses only the standard library (`datetime`, and `re` if needed).

## Rules for implementation
- No SQLAlchemy or ORMs. Use raw `sqlite3` through `get_db()`.
- Parameterised queries only. The range reaches SQL only as `?` parameters through `get_expenses_by_user()`, never interpolated into a query.
- Passwords hashed with werkzeug. This step doesn't touch authentication.
- Use CSS variables. Never hardcode hex values.
- All templates extend `base.html`. `profile.html` already does.
- **No DB logic in the route.** Don't add SQL to `app.py`. Reuse `get_expenses_by_user()` unchanged.
- **Only validated `date` objects reach the query.** Pass `start` and `end` to the DB helper only after `parse_iso_date()` succeeds. Pass them as `.isoformat()` strings, never the raw query-string text.
- **Every query stays scoped to the signed-in user**, via `user["id"]` from the loaded row, never from the query string.
- **Stats still come from all expenses in the range.** Only the table is limited to `RECENT_TRANSACTIONS_LIMIT` rows.
- **No JavaScript.** Leave `static/js/main.js` unchanged. The form is a plain `GET` form, and the presets stay plain links.
- **Accessibility:**
  - Every input has a `<label for=...>`.
  - The error uses `role="alert"`.
  - The active preset keeps `aria-current="page"`, and no preset has it during a custom range.
- Format money in rupees (`₹`) with Indian digit grouping, via the existing `inr` filter.
- Don't add new presets (e.g. "All time"), export, or category filtering. Don't implement Steps 7–9. The `add_expense` link in the empty state stays pointing at the stub.

## Definition of done
- [ ] `python app.py` starts on port 5001 with no errors.
- [ ] `grep -n "SELECT" app.py` returns nothing.
- [ ] `/profile` with no query string looks and behaves exactly as in Step 5. Today is active, and the date inputs are both pre-filled with today's date.
- [ ] The "From" and "To" inputs and the "Apply" button appear next to the preset links. Submitting goes to `/profile?start=…&end=…`.
- [ ] Signed in as `demo@spendly.com` / `demo123`, with the demo data seeded on 11 Dec 2026, the results are:
  - `?start=2026-12-01&end=2026-12-05`: Total spent `₹2,320.50`, Transactions `3`, Top category `Bills`, with the caption reading "from 01 Dec 2026 to 05 Dec 2026".
  - `?start=2026-12-08&end=2026-12-08`: `₹499.00`, `1`, `Health`, with the caption reading "on 08 Dec 2026".
  - `?start=2026-12-01&end=2026-12-11`: all 8 expenses, `₹5,107.50`, `8`, `Bills`.
  - `?start=2026-12-02&end=2026-12-02`: `₹0.00`, `0`, `—`, the empty state "No expenses on 02 Dec 2026" and the empty category message, with no error.
- [ ] A single date shows just that day, with status 200 and no preset highlighted:
  - `?start=2026-12-08`: `₹499.00`, `1`, `Health`, with the caption reading "on 08 Dec 2026".
  - `?end=2026-12-11`: `₹2,288.00`, `4`, `Shopping`, with the caption reading "on 11 Dec 2026".
  - `?start=2026-12-08&end=` gives the same result as `?start=2026-12-08`.
- [ ] Expenses dated exactly on the start date and exactly on the end date are included. The days just outside the range are not.
- [ ] During a custom range, no preset link is highlighted, and a "Clear" link returns to `/profile` (Today).
- [ ] Clicking a preset link after a custom range shows that preset, with no `start` or `end` in the URL.
- [ ] `?start=2026-12-01&end=2026-12-05&period=month` shows the custom range, not Last month.
- [ ] The following give **status 400**, show the message above the form, show Today's data with Today active, and never give a 500:
  - `?start=2026-12-05&end=2026-12-01`: "Start date must be on or before the end date."
  - `?start=2026-02-30&end=2026-03-01`, `?start=abc&end=2026-12-01`, `?start=20261201&end=20261205` and `?start=' OR 1=1 --&end=2026-12-01`: "Enter dates as YYYY-MM-DD."
- [ ] `?start=&end=` (both empty) behaves like no custom range: status 200, Today.
- [ ] Signed in as another user (from `/seed-user` + `/seed-expense`), a custom range shows only that user's expenses. No demo rows ever appear.
- [ ] With more than 10 expenses in a custom range, the table shows the newest 10, while the totals and the breakdown include all of them.
- [ ] At 375px wide, the presets and the date form each span the full width, nothing overflows, and every control is at least 40px tall.
- [ ] Every date input has a visible label, and the error message is announced (it has `role="alert"`).
- [ ] Signed out, `/profile?start=2026-12-01&end=2026-12-05` still redirects to `/login` with "Please sign in to view your profile."
- [ ] `/expenses/add`, `/expenses/<id>/edit` and `/expenses/<id>/delete` are still the Step 7–9 stubs.
