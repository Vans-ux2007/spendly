# Spec: Edit Expense

## Overview
Step 8 lets a signed-in user correct an expense they already recorded. Today `/expenses/<id>/edit` returns the placeholder string "Edit expense — coming in Step 8", and the profile page lists expenses with no way to change one. A typo in an amount or a wrong category currently can't be fixed.

This step does four things:
- Replaces the stub with a form page that is pre-filled with the expense's current amount, category, date and description.
- Validates the submitted form with the existing `validate_expense_form()` from Step 7, so add and edit follow exactly the same rules.
- Saves the changes through a new helper in `database/db.py`, only if the expense belongs to the signed-in user.
- Adds an "Edit" link to every row of the profile page's "Recent transactions" table, and sends the user back to the profile page with a success message.

It builds on Step 7 (which created the rows and the validator) and comes before Step 9 (delete), which will add its own link beside the Edit link.

### Form behaviour
- **Fields, rules and error messages:** identical to Step 7's add form (amount, category, date, description), because the same `validate_expense_form()` is used. See `.claude/specs/07-add-expense.md`.
- **Pre-filled values on GET:** the saved values. The amount is shown with two decimals (a stored `250.0` is shown as `250.00`), the date as `YYYY-MM-DD`, and a `NULL` description as an empty field.
- **A blank date** on submit means today, as in Step 7. The date field is pre-filled, so this only happens if the user clears it.
- **On a validation error:** re-render the form with **status 400**, the error above the form and every submitted value kept (except a category that isn't in the list, which returns to "Choose a category"). Nothing is saved.
- **On success:** update the one row, flash "Expense updated." (category `success`), and redirect to `url_for("profile", start=<new expense date>)`. Step 6 shows a single `start` date as just that day, so the edited expense is always in view, even if the date was changed.
- **Saving without changing anything** is allowed and still succeeds.
- **Ownership:** a user can only edit their own expenses. If the id doesn't exist, or belongs to another user, respond with `abort(404)` for both GET and POST. The two cases look identical, so the app doesn't reveal which ids exist. Nothing is changed.
- **What can change:** amount, category, date and description only. `id`, `user_id` and `created_at` never change, and any `user_id` or `id` field in the submitted form is ignored.

## Depends on
- **Step 1 (Database setup):** the `expenses` table, `get_db()` and `CATEGORIES`.
- **Step 3 (Login and logout):** `session["user_id"]` identifies the signed-in user.
- **Step 4 (Profile page):** `profile.html`, which lists the expenses and gets the Edit links.
- **Step 5 (Backend routes for profile page):** the expense row shape (`id`, `date`, `description`, `category`, `amount`).
- **Step 6 (Date filter):** the single-date `?start=` view used after saving, and `parse_iso_date()`.
- **Step 7 (Add expense):** `validate_expense_form()`, the form constants, `add_expense.html` and the flash display on `profile.html`.

## Routes
The existing `edit_expense(id)` stub becomes a real view that handles both methods. The URL path doesn't change.

- `GET /expenses/<int:id>/edit` — render the form pre-filled with the expense's current values; 404 if it isn't the user's — logged-in
- `POST /expenses/<int:id>/edit` — validate the form, update the expense and redirect to the profile page, or re-render the form with an error and status 400; 404 if it isn't the user's — logged-in

For both methods, use the same two guards as `add_expense()`:
- Not signed in: flash "Please sign in to edit an expense." (category `info`) and redirect to `login`. A signed-out `POST` changes nothing.
- The session's user no longer exists: clear the session, then the same flash and redirect.

The guards run before the expense is looked up, so a signed-out visitor gets the redirect and never a 404.

`/expenses/<id>/delete` stays the Step 9 stub.

## Database changes
No schema changes. The `expenses` table already has every column needed.

**New helpers in `database/db.py`** (new functions, not schema changes):

- `get_expense_by_id(expense_id, user_id)` returns a dict with `id`, `amount`, `category`, `date` and `description` for the expense with this id **owned by this user**, or `None` if there is no such row. The query filters on both `id = ?` and `user_id = ?`, so another user's expense is never returned.
- `update_expense(expense_id, user_id, amount, category, expense_date, description=None)` runs an `UPDATE ... WHERE id = ? AND user_id = ?` for the four editable columns, commits, and returns `True` if a row was changed and `False` if none matched (`cursor.rowcount`). Both helpers use parameterised queries, open their connection with `get_db()` and close it in a `finally` block, like `create_expense()`.

## Templates
- **Create:** `templates/edit_expense.html`:
  - Extends `base.html`, with the title "Edit expense · Spendly".
  - Same page layout as `add_expense.html`, with the heading "Edit expense" and the subtitle "Update what you spent and when".
  - Includes the shared form partial with the submit button "Save changes" and the form action `url_for('edit_expense', id=expense_id)`.
  - A "Cancel" link to `url_for('profile')`.
- **Create:** `templates/_expense_form.html`: the error block and the four labelled fields (amount, category, date, description), moved out of `add_expense.html` so add and edit can't drift apart. It takes `form`, `error`, `categories`, `today`, `max_amount`, `max_description`, `action` (the form URL) and `submit_label` from the including page. It starts with `autofocus` on the amount field as today.
- **Modify:** `templates/add_expense.html`: replace the duplicated form fields with `{% include "_expense_form.html" %}`, passing `action=url_for('add_expense')` and `submit_label="Add expense"`. The rendered page must stay the same as before.
- **Modify:** `templates/profile.html`:
  - Add an "Actions" column header (visually small, with an accessible label) to the "Recent transactions" table, and an "Edit" link in each row to `url_for('edit_expense', id=t.id)`. Give each link an `aria-label` such as "Edit expense: <description or category>" so screen-reader users can tell the links apart.
  - Do not add a Delete link. That is Step 9.

## Files to change
- `app.py`:
  - Import `abort` from `flask`, and `get_expense_by_id` and `update_expense` from `database.db`.
  - Replace the `edit_expense(id)` stub with the real `GET`/`POST` view, and move it out of the "Placeholder routes" section (only the delete stub stays there).
  - Add a small helper that turns a stored expense dict into the pre-fill `form` dict (amount formatted with `f"{amount:.2f}"`, `description` of `None` as `""`).
  - Pass the same template variables as `add_expense()` (`categories`, `today`, `max_amount`, `max_description`), plus `expense_id`.
  - No SQL in `app.py`.
- `database/db.py`: add `get_expense_by_id()` and `update_expense()`.
- `templates/add_expense.html`: use the shared partial (see Templates).
- `templates/profile.html`: add the Actions column and Edit links.
- `static/css/style.css`: style the Edit link in the table (compact, at least 40px tall touch target on mobile), the narrow Actions column, and keep the table inside its scroll wrapper at 375px. Reuse the existing `expense-cancel` styling for the new page's Cancel link. Use only existing `:root` tokens.
- `tests/test_06-date-filter-profile-page.py`: remove the `("/expenses/1/edit", "Step 8")` case from `test_expense_routes_are_still_stubs`, since it checks for the stub this step replaces. Keep the Step 9 case. Check that no other test there depends on the number of table columns.
- `.claude/CLAUDE.md`: update the architecture tree (new templates, new db helpers) and change the `/expenses/<id>/edit` row in the route table to `GET/POST`, "Implemented", with a one-line description.

## Files to create
- `templates/edit_expense.html`
- `templates/_expense_form.html`
- `tests/test_08-edit-expense.py`, written after the implementation with `/test-feature 08-edit-expense`

## New dependencies
No new dependencies.

## Rules for implementation
- No SQLAlchemy or ORMs. Use raw `sqlite3` through `get_db()`.
- Parameterised queries only. Never build SQL with f-strings or string concatenation.
- Passwords hashed with werkzeug. This step doesn't touch authentication.
- Use CSS variables. Never hardcode hex values.
- All templates extend `base.html` (the `_expense_form.html` partial is included, not extended, and is the only exception).
- **No DB logic in the route.** Both the `SELECT` and the `UPDATE` belong in `database/db.py`.
- **Ownership is enforced in SQL, not only in the route.** Both helpers filter on `user_id`, and the route takes the owner from `user["id"]` of the loaded session user. Ignore any `user_id` or `id` in the form body.
- **Use `abort(404)`** for a missing or foreign expense. Don't return a bare string and don't return 403, which would reveal that the id exists.
- **Reuse `validate_expense_form()` unchanged.** Don't copy its rules into a second function.
- **Redirect after a successful POST**, so refreshing doesn't resubmit the edit.
- **Let Jinja escape user text.** Never use `|safe` on the description or any submitted value.
- Use `url_for()` for every internal link and form action.
- No JavaScript. Leave `static/js/main.js` unchanged.
- **Accessibility:** every field has a `<label for=...>`, the error has `role="alert"`, every control is at least 40px tall, and each Edit link has a distinguishing `aria-label`.
- Show money in rupees (`₹`), never `$`.
- Don't implement Step 9 (delete), and don't add edit history, bulk edit, or inline editing on the profile page.

## Definition of done
- [ ] `python app.py` starts on port 5001 with no errors.
- [ ] Signed out, opening `/expenses/1/edit` redirects to `/login` with "Please sign in to edit an expense." A signed-out `POST` does the same and changes nothing (even for an id that doesn't exist).
- [ ] Signed in, every row in the profile's "Recent transactions" table has an "Edit" link that opens `/expenses/<that row's id>/edit`. There is no Delete link.
- [ ] The edit form shows that expense's current amount (two decimals, e.g. `250.00`), category selected, date, and description. An expense with no description shows an empty field.
- [ ] Changing the amount to `300`, the category to Transport and the description, then saving, redirects to `/profile?start=<the expense's date>`, shows "Expense updated." once, and lists the expense with the new `₹300.00`, category and description. Refreshing doesn't repeat the message or change anything again.
- [ ] Changing the date to another day redirects to the profile page for the new date, with the expense listed there and no longer listed on the old day.
- [ ] The profile totals, transaction count and category breakdown reflect the edit.
- [ ] Clearing the description saves successfully and the table shows "—".
- [ ] Saving without changing anything succeeds.
- [ ] Each of these, sent past the browser checks (e.g. with `curl` or the test client), gives **status 400**, the same message as the add form, the submitted values still filled in (except a category that isn't in the list), and leaves the stored expense unchanged:
  - Amount: empty, `abc`, `-5`, `1e5`, `nan`, `1,000`, `10.555`, `0`, `10000000.01`
  - Category: empty, `food`, `Travel`
  - Date: `abc`, `2026-02-30`, `20261201`, tomorrow
  - Description: 201 characters
- [ ] The limits are accepted when editing: amounts `0.01` and `10000000`, today's date, and a 200-character description.
- [ ] `/expenses/99999/edit` returns 404 for both GET and POST when signed in.
- [ ] Signed in as user A, `/expenses/<id of a user B expense>/edit` returns 404 for GET, and a POST returns 404 and leaves B's expense unchanged.
- [ ] A `POST` with extra `user_id` and `id` fields still updates the expense that is in the URL, and its owner stays the same.
- [ ] A description of `<script>alert(1)</script>` appears as plain text on the edit form and the profile page, and `'); DROP TABLE expenses; --` is saved as ordinary text.
- [ ] "Cancel" on the edit page returns to the profile page without saving.
- [ ] The add-expense page at `/expenses/add` looks and behaves exactly as before the change to the shared partial.
- [ ] At 375px wide, the edit form and the profile table with its new Edit column fit without the page scrolling horizontally.
- [ ] `grep -nE "SELECT|INSERT|UPDATE" app.py` returns nothing.
- [ ] `/expenses/<id>/delete` is still the Step 9 stub.
- [ ] `pytest` passes.
