# Spec: Add Expense

## Overview
Step 7 lets a signed-in user record an expense. Today `/expenses/add` returns the placeholder string "Add expense — coming in Step 7", and the only rows in the `expenses` table come from `seed_db()` or the `/seed-expense` command. The profile page already reads, filters and summarises real expenses (Steps 5 and 6), but users have no way to create any.

This step does three things:
- Replaces the stub with a form page for the amount, category, date (if no date added then add date as default date) and an optional description.
- Validates the form on the server and saves the expense for the signed-in user through a new helper in `database/db.py`.
- Sends the user back to the profile page, showing the day they just added to, with a success message.

It is the first feature where users write their own expense data. It comes before editing (Step 8) and deleting (Step 9), which act on the rows created here. Step 8 can reuse the validation helper.

### Form behaviour
- **Fields:**

| Field | Required | Rule | Default |
|---|---|---|---|
| Amount (₹) | Yes | More than 0, at most 1,00,00,000 (1 crore), up to 2 decimal places | Empty |
| Category | Yes | One of `CATEGORIES` | "Choose a category" (empty value) |
| Date | No | Real `YYYY-MM-DD` date, today or earlier; blank means today | Today |
| Description | No | At most 200 characters | Empty |

- All values are stripped of surrounding whitespace before validation.
- **Validation:** checked in this order, and the first failure wins:
  1. Amount is missing, or isn't plain ASCII digits with an optional 1 or 2 decimal places (e.g. `abc`, `-5`, `1e5`, `nan`, `1,000`, `10.555`): "Enter an amount such as 250 or 250.50."
  2. Amount is 0 or over the maximum: "Amount must be more than ₹0 and at most ₹1,00,00,000."
  3. Category is missing or not in `CATEGORIES` (exact match): "Choose a category from the list."
  4. Date is given but is not exactly `YYYY-MM-DD`, or not a real date: "Enter the date as YYYY-MM-DD."
  5. Date is after today: "Date can't be in the future."
  6. Description is over 200 characters: "Description must be 200 characters or fewer."
- **On a validation error:** re-render the form with **status 400**, the error above the form and every submitted value kept. The exception is a category that isn't in the list: the dropdown has no such option, so it returns to "Choose a category". Nothing is saved.
- **On success:** save one row, flash "Expense added." (category `success`), and redirect to `url_for("profile", start=<expense date>)`. Step 6 shows a single `start` date as just that day, so the new expense is always in view, even when it is backdated.
- **A blank date** saves the expense with today's date.
- **An empty description** is stored as `NULL`. The profile table already shows `NULL` as "—".
- **"Today"** is the server's local date (`date.today()`), the same clock the period filter uses. Future dates are rejected because every preset period ends today, so a future expense would not appear in any of them.

## Depends on
- **Step 1 (Database setup):** the `expenses` table, `get_db()` and `CATEGORIES`.
- **Step 3 (Login and logout):** `session["user_id"]` identifies the signed-in user.
- **Step 4 (Profile page):** `profile.html`, which links to `add_expense` from its empty state.
- **Step 5 (Backend routes for profile page):** `get_expenses_by_user()`, which makes new rows appear on the profile page.
- **Step 6 (Date filter):** `parse_iso_date()`, and the single-date `?start=` view used after saving.

## Routes
Both methods are handled by the existing `add_expense()` view, which replaces the stub. No new URL paths.

- `GET /expenses/add` — render the empty form with today's date filled in — logged-in
- `POST /expenses/add` — validate the form, save the expense and redirect to the profile page, or re-render the form with an error and status 400 — logged-in

For both methods, use the same two guards as `/profile`:
- Not signed in: flash "Please sign in to add an expense." (category `info`) and redirect to `login`.
- The session's user no longer exists: clear the session, then the same flash and redirect.

A signed-out `POST` saves nothing.

## Database changes
No database changes. The `expenses` table already has every column needed: `user_id`, `amount REAL`, `category`, `date TEXT`, and `description TEXT`, which may be `NULL`.

**New helper in `database/db.py`** (a new function, not a schema change):

- `create_expense(user_id, amount, category, expense_date, description=None)` inserts one row with a parameterised query, commits, and returns the new row's `id`. It opens its connection with `get_db()` and closes it in a `finally` block, like `create_user()`.

## Templates
- **Create:** `templates/add_expense.html`:
  - Extends `base.html`, with the title "Add expense · Spendly".
  - Reuses the existing form layout classes (`auth-section`, `auth-container`, `auth-header`, `auth-title`, `auth-card`, `form-group`, `form-input`, `btn-submit`).
  - The error goes above the form in `<div class="auth-error" role="alert">`.
  - `<form method="POST" action="{{ url_for('add_expense') }}">` with four labelled fields:
    - Amount: `<input type="number" id="amount" name="amount" step="0.01" min="0.01" max="{{ max_amount }}" inputmode="decimal" required autofocus>`, label "Amount (₹)".
    - Category: `<select id="category" name="category" required>`, with an empty "Choose a category" option and then one option per item in `categories`.
    - Date: `<input type="date" id="date" name="date" max="{{ today }}">`, label "Date (defaults to today)". It is not `required`, so it can be left blank.
    - Description: `<input type="text" id="description" name="description" maxlength="{{ max_description }}">`, label "Description (optional)".
  - An "Add expense" submit button, and a "Cancel" link to `url_for('profile')`.
- **Modify:** `templates/profile.html`:
  - Show flashed messages at the top of `.profile-container`, with `get_flashed_messages(with_categories=true)`. Use `auth-success` for `success` and `auth-error` for anything else, as `login.html` does, and add `role="status"`. The page doesn't show flashes today, so "Expense added." would otherwise be missing here and turn up later on another page.
  - Add an "Add expense" link to `url_for('add_expense')` in the "Recent transactions" panel heading, shown only when there are transactions. The empty state already has its own "Add an expense" link, so there is always exactly one.

## Files to change
- `app.py`:
  - Import `CATEGORIES` and `create_expense` from `database.db`.
  - Add the constants `MAX_EXPENSE_AMOUNT` and `MAX_DESCRIPTION_LENGTH`, and pass them to the template so the browser and server limits can't drift apart.
  - Add `validate_expense_form(form, today=None)`. It returns `(expense, error)`:
    - On success, `expense` is a dict with `amount` (float), `category`, `date` (ISO string) and `description` (string or `None`), and `error` is `None`.
    - On failure, `expense` is `None` and `error` is the message.
    - `today` can be passed in for tests, as in `resolve_date_filter()`.
  - Replace the `add_expense()` stub with the real `GET`/`POST` view, and move it out of the "Placeholder routes" section.
- `database/db.py`: add `create_expense()`.
- `templates/profile.html`: see Templates.
- `static/css/style.css`: add an "Add expense" section for the Cancel link and the panel heading row (title on the left, link on the right), plus anything the `<select>` needs to match the other inputs. Use only existing `:root` tokens.
- `tests/test_06-date-filter-profile-page.py`: remove the `("/expenses/add", "Step 7")` case from `test_expense_routes_are_still_stubs`. It checks for the stub this step replaces. Keep the Step 8 and 9 cases.
- `.claude/CLAUDE.md`: in the route table, change the `/expenses/add` row to `GET/POST`, "Implemented", with a one-line description.

## Files to create
- `templates/add_expense.html`
- `tests/test_07-add-expense.py`, written after the implementation with `/test-feature 07-add-expense`

## New dependencies
No new dependencies. Amount parsing uses only the standard library (`re` and `decimal`).

## Rules for implementation
- No SQLAlchemy or ORMs. Use raw `sqlite3` through `get_db()`.
- Parameterised queries only. Never build SQL with f-strings or string concatenation.
- Passwords hashed with werkzeug. This step doesn't touch authentication.
- Use CSS variables. Never hardcode hex values.
- All templates extend `base.html`.
- **No DB logic in the route.** The `INSERT` belongs in `create_expense()`. Don't add SQL to `app.py`.
- **The owner comes from the session only.** Pass `user["id"]` from the loaded row, and ignore any `user_id` in the form.
- **The server validates everything.** The HTML attributes (`required`, `min`, `max`, `maxlength`) are only a convenience.
- **Check the amount format with a strict pattern before converting it.** `float()` alone accepts `nan`, `inf` and `1e5`. Compare limits using `Decimal`, and convert to `float` only for storage.
- **Redirect after a successful POST**, so refreshing the page doesn't save the expense twice.
- **Let Jinja escape user text.** Never use `|safe` on the description or any submitted value.
- Use `url_for()` for every internal link and form action.
- No JavaScript. Leave `static/js/main.js` unchanged.
- **Accessibility:** every field has a `<label for=...>`, the error has `role="alert"`, and every control is at least 40px tall.
- Show money in rupees (`₹`), never `$`.
- Don't implement Steps 8 and 9, and don't add custom categories, receipts, recurring expenses or CSV import.

## Definition of done
- [ ] `python app.py` starts on port 5001 with no errors.
- [ ] Signed out, opening `/expenses/add` redirects to `/login` with "Please sign in to add an expense." A signed-out `POST` does the same and saves nothing.
- [ ] Signed in, `/expenses/add` shows the form with today's date filled in, no category selected, and all 7 categories in the list.
- [ ] Adding `250.50`, Food, today, "Lunch" redirects to `/profile?start=<today>`, shows "Expense added." once, and lists the expense as `₹250.50`. Refreshing doesn't add it again or repeat the message.
- [ ] The total, transaction count and category breakdown on the profile page include the new expense.
- [ ] Adding an expense dated 3 days ago goes to the profile page for that day, with the expense listed.
- [ ] Leaving the date blank saves the expense with today's date.
- [ ] Leaving the description empty saves the expense, and the table shows "—".
- [ ] Each of these, sent past the browser checks (e.g. with `curl` or the test client), gives **status 400**, the message from "Form behaviour", the submitted values still filled in (except a category that isn't in the list), and no new row:
  - Amount: empty, `abc`, `-5`, `1e5`, `nan`, `inf`, `1,000`, `10.555`, `0`, `0.00`, `10000000.01`
  - Category: empty, `food`, `Travel`
  - Date: `abc`, `2026-02-30`, `20261201`, tomorrow
  - Description: 201 characters
- [ ] The limits themselves are accepted: amounts `0.01` and `10000000`, today's date, and a 200-character description.
- [ ] A `POST` with an extra `user_id` field still saves the expense for the signed-in user.
- [ ] Another user's profile page never shows the new expense.
- [ ] A description of `<script>alert(1)</script>` appears as plain text, and `'); DROP TABLE expenses; --` is saved as ordinary text.
- [ ] The profile page shows exactly one add-expense link, both with and without transactions. It opens the form, and "Cancel" returns to the profile page.
- [ ] At 375px wide, the form and the profile panel heading fit without horizontal scrolling.
- [ ] `grep -nE "SELECT|INSERT" app.py` returns nothing.
- [ ] `/expenses/<id>/edit` and `/expenses/<id>/delete` are still the Step 8 and 9 stubs.
- [ ] `pytest` passes.
