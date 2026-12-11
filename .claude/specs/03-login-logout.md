# Spec: Login and Logout

## Overview
Step 3 lets registered users sign in and out. Today `/login` only renders a form, which returns 405 when submitted, and `/logout` returns a placeholder string. This step does four things:
- Adds `POST /login`, which checks the email and password against the `users` table.
- Stores the user in Flask's signed-cookie `session`.
- Turns `/logout` into a real route that clears the session.
- Makes the navbar reflect whether the user is logged in.

Every later step (profile, add/edit/delete expenses) depends on knowing who the current user is, so session handling has to come first.

## Depends on
- **Step 1 (Database setup):** the `users` table, `get_db()` and the seeded demo user (`demo@spendly.com` / `demo123`).
- **Step 2 (Registration):** `get_user_by_email()`, `create_user()`, werkzeug password hashing, and the flash block in `login.html`.

## Routes
- `GET /login`: renders the sign-in form. If the user is already logged in, flash "You're already signed in." (category `info`) and redirect to `landing`. Public.
- `POST /login` (new method on the existing route): validates credentials. On success it clears the session, then sets `session["user_id"]` and `session["user_name"]` and redirects to `landing`. On failure it re-renders `login.html` with the generic error "Invalid email or password." and status 401. Public.
- `GET /logout`: replaces the stub. It calls `session.clear()`, flashes "You've been signed out." with category `success`, and redirects to `login`. Logged-in users are the normal case, but it is harmless when logged out.
- `GET /register` (existing, small change): if the user is already logged in, flash "You're already signed in — log out to create another account." (category `info`) and redirect to `landing`. Public.

## Database changes
No database changes. The `users` table already has `id`, `name`, `email` (UNIQUE) and `password_hash`.

New helper in `database/db.py`, with no schema change:
- `verify_user(email, password)`:
  - Looks up the user with `get_user_by_email(email)`.
  - If a user is found and `check_password_hash(user["password_hash"], password)` passes, returns that `sqlite3.Row`.
  - Otherwise returns `None`.
  - Import `check_password_hash` from `werkzeug.security` next to `generate_password_hash`.

## Templates
- **Create:** none.
- **Modify:**
  - `templates/login.html`:
    - Change `action="/login"` to `action="{{ url_for('login') }}"`.
    - Add `value="{{ email or '' }}"` to the email input so it is re-filled after a failed attempt.
  - `templates/base.html`: make the nav depend on the session.
    - Logged in (`session.user_id`): show "Hi, {{ session.user_name }}" and a "Log out" link to `url_for('logout')`.
    - Logged out: keep the existing "Sign in" and "Get started" links.
  - `templates/landing.html`: render flashed messages at the top of `.hero-inner` in a `.flash-message` box, so the "already signed in" notice is visible. (Not in `base.html`: Flask returns the same flashes to every call in a request, so `login.html` would show them twice.)
  - `templates/privacy.html`: update the line saying the app "does not currently set cookies or sessions". Spendly now sets one signed session cookie to keep users signed in.

## Files to change
- `app.py`:
  - Import `session`.
  - Let `/login` accept GET and POST.
  - Implement `/logout`.
  - Redirect logged-in users away from `/login` and `/register`.
  - Import `verify_user`.
- `database/db.py`: add `verify_user()` and import `check_password_hash`.
- `templates/login.html`
- `templates/base.html`
- `templates/privacy.html`
- `static/css/style.css`: add a style for the nav greeting if needed, using existing variables such as `--ink-muted`.
- `.claude/CLAUDE.md`: in the route table, mark `/login` as GET+POST implemented and `/logout` as implemented.

## New dependencies
No new dependencies. `werkzeug.security.check_password_hash` comes with werkzeug, and Flask's `session` comes with Flask.

## Rules for implementation
- No SQLAlchemy or ORMs.
- Parameterised queries only (`?` placeholders).
- Passwords hashed with werkzeug, and checked only with `check_password_hash`. Never compare plaintext.
- Use CSS variables and never hardcode hex values.
- All templates extend `base.html`.
- No DB or password logic in route functions. The route calls `verify_user()` and nothing else touches the DB.
- **Don't enforce the 8-character minimum at login.** The seeded demo password `demo123` has 7 characters and must still work.
- Use one generic error for an unknown email and for a wrong password, so login never reveals whether an email is registered.
- Normalise the email at login the same way as at registration (`.strip().lower()`).
- Call `session.clear()` before writing the new session keys, to avoid session fixation.
- Use `url_for()` for every link, form action and redirect.
- Keep `app.secret_key` as it is (env var with a dev fallback).
- Don't implement `/profile` (Step 4) or the expense routes.

## Definition of done
- [ ] `python app.py` starts on port 5001 with no errors.
- [ ] Submitting `/login` with `demo@spendly.com` / `demo123` redirects to `/`, and the nav shows "Hi, Demo User" and "Log out".
- [ ] A user registered through `/register` can sign in with their new credentials.
- [ ] A wrong password shows "Invalid email or password." with status 401, and the email field stays filled.
- [ ] An unknown email shows the same message as a wrong password.
- [ ] An empty form field shows the same generic error with status 401, with no crash or 500.
- [ ] Email matching is case-insensitive: `DEMO@Spendly.com` signs in.
- [ ] Clicking "Log out" redirects to `/login`, shows "You've been signed out.", and the nav goes back to "Sign in" / "Get started".
- [ ] After logout, the session cookie no longer holds `user_id` (check in DevTools → Application → Cookies).
- [ ] Visiting `/login` or `/register` while logged in redirects to `/`, which shows an "already signed in" message.
- [ ] The login form's `action` is rendered by `url_for`, and `grep 'action="/' templates/` finds nothing.
- [ ] The privacy page no longer claims the app sets no cookies or sessions.
