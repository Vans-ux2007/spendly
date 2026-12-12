# Spec: Delete Expense

## Overview
Step 9 lets a signed-in user remove an expense they no longer want. Today `/expenses/<id>/delete` returns the placeholder string "Delete expense — coming in Step 9", and the profile page has no way to remove a mistaken or duplicate entry. This is the last piece of the expense CRUD set (add in Step 7, edit in Step 8).

This step does four things:
- Replaces the stub with a two-part flow: a **confirmation page** (`GET`) and the **actual deletion** (`POST`).
- Deletes through a new helper in `database/db.py`, only if the expense belongs to the signed-in user.
- Adds a "Delete" link beside the "Edit" link on every row of the profile page's "Recent transactions" table.
- Sends the user back to the profile page with a success message.

It builds on Step 8, which added the Actions column and the Edit link that the Delete link now sits beside.

### Why the delete is a POST, not a GET
The route table in `CLAUDE.md` lists the stub as `GET /expenses/<id>/delete`. A `GET` must never change data: a browser prefetch, a link crawler, or an `<img src="/expenses/3/delete">` on another site would delete a user's expense without them clicking anything. So:
- `GET` only **shows** a confirmation page. It deletes nothing.
- `POST` (from the button on that page) does the delete.

The URL stays the same, and the route table in `CLAUDE.md` is updated to `GET/POST`. The confirmation page needs no JavaScript, so it also works with JS off and avoids `confirm()` pop-ups.

### Behaviour
- **Confirmation page (`GET`):** shows the expense's amount (as `₹`), category, date and description (or "No description"), the question "Delete this expense?", a warning "This can't be undone.", a **Delete expense** button (a `POST` form) and a **Cancel** link to the profile page. Nothing is deleted.
- **Delete (`POST`):** removes that one row, flashes "Expense deleted." (category `success`), and redirects to the profile view the user came from, where the totals are updated.
- **Keeping the view:** the profile page's delete link carries its current filter as `?period=` or `?start=&end=`, and the confirmation form passes it on. Both the delete and Cancel return to that filter. The values go through `resolve_date_filter()` and the URL is rebuilt from the result, so nothing from the query string is used directly. If there is no filter, or its dates are invalid, return to `url_for("profile", start=<the expense's date>)`.
- **Ownership:** a user can only delete their own expenses. If the id doesn't exist, or belongs to another user, respond with `abort(404)` for both `GET` and `POST`. The two cases look identical, so the app doesn't reveal which ids exist. Nothing is changed.
- **Already deleted:** a second `POST` for the same id (double click, back button, two tabs) gets a 404 and changes nothing. It is not an error page that leaks anything.
- **Only the one row** is deleted. Other expenses and the user account are never touched.
- **Request body is ignored:** any `id`, `user_id` or other field submitted with the `POST` has no effect. The id comes from the URL and the owner from the session.

## Depends on
- **Step 1 (Database setup):** the `expenses` table and `get_db()`.
- **Step 3 (Login and logout):** `session["user_id"]` identifies the signed-in user.
- **Step 4 (Profile page):** `profile.html`, which lists the expenses and gets the Delete links, and shows flash messages.
- **Step 6 (Date filter):** the single-date `?start=` view used after deleting.
- **Step 8 (Edit expense):** `get_expense_by_id()`, the "Actions" column and `.txn-edit` styling, and the signed-in / missing-user guard pattern used by `edit_expense()`.

## Routes
The existing `delete_expense(id)` stub becomes a real view that handles both methods. The URL path doesn't change.

- `GET /expenses/<int:id>/delete` — render the confirmation page for the expense; deletes nothing; 404 if it isn't the user's — logged-in
- `POST /expenses/<int:id>/delete` — delete the expense and redirect to the profile page; 404 if it isn't the user's — logged-in

For both methods, use the same two guards as `edit_expense()`:
- Not signed in: flash "Please sign in to delete an expense." (category `info`) and redirect to `login`. A signed-out `POST` deletes nothing.
- The session's user no longer exists: clear the session, then the same flash and redirect.

The guards run before the expense is looked up, so a signed-out visitor gets the redirect and never a 404.

## Database changes
No schema changes. No new columns or constraints, and no `ON DELETE` rules are needed: nothing references `expenses`.

**New helper in `database/db.py`** (a new function, not a schema change):

- `delete_expense(expense_id, user_id)` runs `DELETE FROM expenses WHERE id = ? AND user_id = ?`, commits, and returns `True` if a row was deleted and `False` if none matched (`cursor.rowcount > 0`). It uses a parameterised query, opens its connection with `get_db()` and closes it in a `finally` block, like `update_expense()`.

The helper is named `delete_expense` in `db.py`, and the route function in `app.py` is also called `delete_expense`. Import the helper with an alias (`from database.db import delete_expense as delete_expense_row`) or rename the helper to `remove_expense`, so the route doesn't shadow it. Pick one and be consistent.

## Templates
- **Create:** `templates/delete_expense.html`:
  - Extends `base.html`, with the title "Delete expense · Spendly".
  - Same page layout as `edit_expense.html`, with the heading "Delete expense" and the subtitle "Check this is the one you want to remove".
  - A read-only summary of the expense: amount (`|inr`), category, date (`|short_date`) and description (or "No description"). Plain text only, escaped by Jinja.
  - The warning "This can't be undone."
  - A `<form method="post" action="{{ url_for('delete_expense', id=expense_id) }}">` with a single **Delete expense** submit button (styled as dangerous with `--danger`), and a **Cancel** link back to the same view as a successful delete.
- **Modify:** `templates/profile.html`:
  - In the Actions cell of each row, add a trash-icon link (no visible text, `title="Delete"`) to `url_for('delete_expense', id=t.id, **view_args)` next to the Edit link. Give it an `aria-label` such as "Delete expense: <description or category>" so screen-reader users can tell the links apart.
  - The link is a plain `<a>` (a `GET` to the confirmation page), never a form that deletes immediately.

## Files to change
- `app.py`:
  - Import `delete_expense` (or its renamed form) from `database.db`.
  - Replace the `delete_expense(id)` stub with the real `GET`/`POST` view, and remove the "Placeholder routes" section, since no stubs remain after this step.
  - Pass the expense dict and `expense_id` to the template.
  - No SQL in `app.py`.
- `database/db.py`: add the delete helper.
- `templates/profile.html`: add the Delete link (see Templates).
- `static/css/style.css`:
  - Style `.txn-delete` like `.txn-edit` but in `var(--danger)` with a `var(--danger-light)` hover, at least 40px tall touch target on mobile, and keep the two links apart in the Actions cell without wrapping badly at 375px.
  - Style the dangerous submit button on the confirmation page (reuse `.btn-submit` sizing with a `--danger` background) and the expense summary block. Reuse the existing `expense-cancel` styling for Cancel.
  - Use only existing `:root` tokens. No hardcoded hex values.
- `tests/test_06-date-filter-profile-page.py`: remove the `("/expenses/1/delete", "Step 9")` case from `test_expense_routes_are_still_stubs`, since it checks for the stub this step replaces. If that leaves the test with no cases, delete the test. Check that no other test there depends on the number of links in the Actions cell.
- `tests/test_08-edit-expense.py`: update the three tests that assume Step 9 doesn't exist yet:
  - `test_edit_page_has_no_delete_link` — still true (the edit page gets no Delete link in this step), so keep it.
  - `test_profile_has_no_delete_link` — now false. Replace it with a check that each row has exactly one `/expenses/<id>/delete` link.
  - `test_delete_route_is_still_the_step_9_stub` — now false. Remove it (the new test file covers the route).
- `.claude/CLAUDE.md`: update the architecture tree (new `delete_expense.html` template, new db helper in the `db.py` line), and change the `/expenses/<id>/delete` row in the route table to `GET/POST`, "Implemented", with a one-line description.

## Files to create
- `templates/delete_expense.html`
- `tests/test_09-delete-expense.py`, written after the implementation with `/test-feature 09-delete-expense`

## New dependencies
No new dependencies.

## Rules for implementation
- No SQLAlchemy or ORMs. Use raw `sqlite3` through `get_db()`.
- Parameterised queries only. Never build SQL with f-strings or string concatenation.
- Passwords hashed with werkzeug. This step doesn't touch authentication.
- Use CSS variables. Never hardcode hex values.
- All templates extend `base.html`.
- **A `GET` must never delete.** Only the `POST` branch calls the delete helper. This is the most important rule of the step.
- **No DB logic in the route.** The `DELETE` belongs in `database/db.py`, and the page's data comes from the existing `get_expense_by_id()`.
- **Ownership is enforced in SQL, not only in the route.** The helper filters on `user_id`, and the route takes the owner from `user["id"]` of the loaded session user. Ignore any `user_id` or `id` in the form body.
- **Use `abort(404)`** for a missing or foreign expense, on both methods. Don't return a bare string and don't return 403, which would reveal that the id exists. If the helper returns `False` on `POST`, `abort(404)`.
- **Redirect after a successful POST**, so refreshing doesn't resubmit the delete.
- **Hard delete.** Remove the row. Don't add a `deleted` flag, a trash bin or undo. Those are out of scope.
- **Let Jinja escape user text.** Never use `|safe` on the description or any value.
- Use `url_for()` for every internal link and form action.
- No JavaScript. Leave `static/js/main.js` unchanged.
- **Accessibility:** the Delete link and the Delete button are at least 40px tall, each Delete link has a distinguishing `aria-label`, and the warning isn't conveyed by colour alone (the words "This can't be undone." are shown).
- Show money in rupees (`₹`), never `$`.
- Don't add bulk delete, "delete all", or a Delete link on the edit page.
- Don't add CSRF tokens in this step: no other form in the app has one, and adding the pattern is a separate step. Mention it in the PR notes as a known gap.

## Definition of done
- [ ] `python app.py` starts on port 5001 with no errors.
- [ ] Signed out, opening `/expenses/1/delete` redirects to `/login` with "Please sign in to delete an expense." A signed-out `POST` does the same and deletes nothing (even for an id that exists).
- [ ] Signed in, every row in the profile's "Recent transactions" table has a trash-icon link beside "Edit" that opens `/expenses/<that row's id>/delete`.
- [ ] Opening that link shows the confirmation page with that expense's amount in `₹`, category, date and description, and the expense is **still listed** on the profile page afterwards (a `GET` deletes nothing).
- [ ] An expense with no description shows "No description" on the confirmation page.
- [ ] Clicking "Cancel" returns to the profile page with the same filter, and the expense is still there.
- [ ] Clicking "Delete expense" returns to the same filter (e.g. Last month stays Last month), shows "Expense deleted." once, and the expense is no longer listed. Refreshing doesn't repeat the message.
- [ ] The profile totals, transaction count and category breakdown no longer include the deleted expense.
- [ ] Deleting the only expense of a day shows the profile's empty state for that day.
- [ ] Only the chosen row is gone: other expenses (including ones on the same date with the same amount) are still listed.
- [ ] Repeating the `POST` for an already-deleted id returns 404 and changes nothing.
- [ ] `/expenses/99999/delete` returns 404 for both `GET` and `POST` when signed in.
- [ ] Signed in as user A, `/expenses/<id of a user B expense>/delete` returns 404 for `GET`, and a `POST` returns 404 and leaves B's expense in the database.
- [ ] A `POST` with extra `user_id` and `id` fields still deletes only the expense that is in the URL.
- [ ] A description of `<script>alert(1)</script>` appears as plain text on the confirmation page and the profile page.
- [ ] A `GET` to `/expenses/<id>/delete` sent with `curl` (with the session cookie) leaves the expense in the database.
- [ ] At 375px wide, the profile table with both links in the Actions column and the confirmation page fit without the page scrolling horizontally.
- [ ] `grep -nE "SELECT|INSERT|UPDATE|DELETE" app.py` returns nothing.
- [ ] `/expenses/add` and `/expenses/<id>/edit` look and behave exactly as before.
- [ ] `pytest` passes.
