# Spec: Registration

## Overview
For a new user so they can create their spendly account.
Turn the existing sign-up page into a working registration flow. Today `GET /register` only renders the form, and the form posts to a route that does not accept `POST`. This step adds the `POST /register` handler. It validates the submitted name, email and password, rejects emails that are already registered, hashes the password with werkzeug, and stores the new user in the `users` table. Then it sends the user to the sign-in page with a success message. Registration is the first feature that writes user data. It comes right after the database setup (Step 1) and before login/logout (Step 3), which will authenticate the accounts created here. This step does not log the user in or create a session; that belongs to Step 3.

## Depends on
- **Step 1 — Database setup** (`.claude/specs/database_setup.md`): `get_db()`, `init_db()` and the `users` table (`id`, `name`, `email UNIQUE`, `password_hash`, `created_at`) must exist.

## Routes
- `GET /register` — render the empty sign-up form (already exists; keep it working) — public
- `POST /register` — validate the form, create the user, then redirect to `/login` with a flash success message, or re-render the form with an error — public

Both methods are handled by the existing `register()` view (`methods=["GET", "POST"]`). No new URL paths are added.

## Database changes
No database changes. The `users` table in `database/db.py` already has every column needed, and `email` already has a `UNIQUE` constraint.

Two new helper functions are added to `database/db.py`. These are new functions, not schema changes:
- `get_user_by_email(email)` — returns the matching `sqlite3.Row` or `None`
- `create_user(name, email, password)` — hashes the password with `generate_password_hash`, inserts the row with a parameterised query, commits, and returns the new user's `id`. It raises `ValueError` when the email is already taken: it catches `sqlite3.IntegrityError` to cover a race between the existence check and the insert.

## Templates
- **Create:** none
- **Modify:**
  - `templates/register.html`
    - Change the hardcoded `action="/register"` to `action="{{ url_for('register') }}"`
    - Re-fill `name` and `email` with the submitted values when an error is shown (`value="{{ name or '' }}"`); never re-fill the password
    - Add `minlength="8"` to the password input to match the server-side rule
  - `templates/login.html`
    - Above the form, inside `.auth-card`, show flashed messages using `get_flashed_messages(with_categories=true)`, so the "Account created" success message appears after the redirect
    - Leave the login form itself as it is (Step 3)

## Files to change
- `app.py`
  - Import `request`, `redirect`, `url_for`, `flash` from `flask`
  - Set `app.secret_key` from the `SECRET_KEY` environment variable, falling back to a dev-only default (needed for `flash()`)
  - Change `register()` to accept `GET` and `POST`, using the new db helpers
- `database/db.py` — add `get_user_by_email()` and `create_user()`
- `templates/register.html` — see Templates
- `templates/login.html` — see Templates
- `static/css/style.css` — add an `.auth-success` class next to `.auth-error`, styled only with existing variables (`--accent-light` background, `--accent` text and border)

## Files to create
- `.claude/specs/02-registration.md` (this spec)

## New dependencies
No new dependencies. `flask` and `werkzeug` are already in `requirements.txt`.

## Rules for implementation
- No SQLAlchemy or ORMs
- Parameterised queries only (`?` placeholders), never f-strings or `%` formatting in SQL
- Passwords hashed with werkzeug (`generate_password_hash`); never store or log the plain-text password
- Use CSS variables — never hardcode hex values
- All templates extend `base.html`
- All DB logic lives in `database/db.py`; `register()` only reads the form, calls helpers, and renders or redirects
- Use `url_for()` for every internal link and redirect; no hardcoded paths
- Validation, on the server, in this order, with these exact error messages:
  1. Strip all fields; lowercase the email
  2. Any field empty → `"All fields are required."`
  3. Email without an `@` and a `.` after it → `"Please enter a valid email address."`
  4. Password shorter than 8 characters → `"Password must be at least 8 characters."`
  5. Email already registered → `"An account with this email already exists."`
- On a validation error, re-render `register.html` with `error`, `name` and `email` and HTTP status `400`
- On success, `flash("Account created — please sign in.", "success")` and `redirect(url_for("login"))` (Post/Redirect/Get)
- Do not create a session or log the user in; that is Step 3
- Do not implement any stub route (`/logout`, `/profile`, `/expenses/...`)
- Keep the app on port 5001

## Definition of done
- [ ] `python app.py` starts without errors on http://localhost:5001
- [ ] `GET /register` shows the sign-up form, unchanged in appearance
- [ ] Submitting a valid new name, email and password redirects to `/login`, which shows the green "Account created — please sign in." message
- [ ] Refreshing `/login` after that redirect does not show the message again and does not resubmit the form
- [ ] The new user appears in `spendly.db`'s `users` table, with a werkzeug hash (starting `scrypt:` or `pbkdf2:`) in `password_hash`, not the plain password
- [ ] Registering with an email that already exists (e.g. `demo@spendly.com`) shows "An account with this email already exists." and creates no second row
- [ ] Registering with `Demo@Spendly.com ` (mixed case, trailing space) is also rejected as a duplicate
- [ ] Submitting a password under 8 characters (with browser validation bypassed) shows "Password must be at least 8 characters."
- [ ] Submitting an empty field (with browser validation bypassed) shows "All fields are required."
- [ ] After any error, the name and email fields keep what was typed and the password field is empty
- [ ] The form's `action` attribute is generated by `url_for()` (no hardcoded `/register` in the template)
- [ ] `grep` finds no f-strings or `%` formatting in any SQL in `database/db.py`
- [ ] The new `.auth-success` style uses only CSS variables
