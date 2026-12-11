# Spec: Profile Page Design

## Overview
Step 4 turns the `/profile` stub into a real, signed-in-only page and settles its **design**: the layout, components and states that a user's profile and spending overview will use. Right now `/profile` returns the placeholder string "Profile page — coming in Step 4", and nothing in the app links to it.

This step builds the full page:
- A user info card.
- A row of summary stats.
- A recent-transactions table.
- A spending-by-category breakdown.

It fills the page with **hardcoded sample data** passed from the route, so the design can be built and reviewed before any expense queries exist. Wiring the page to real rows from the `expenses` table is deliberately left to a later step. Because the template receives plain Python data in the same shape the DB helpers will return, that later step only has to swap the data source, not the markup.

## Depends on
- **Step 1 (Database setup):** the `users` and `expenses` schema and the `CATEGORIES` list in `database/db.py`, whose shape the sample data must match.
- **Step 3 (Login and Logout):** `session["user_id"]` and `session["user_name"]`, the session-aware navbar in `base.html`, and the flash block in `login.html`.

## Routes
- `GET /profile`: replaces the stub. Logged-in only.
  - If `session.get("user_id")` is falsy: flash "Please sign in to view your profile." (category `info`) and redirect to `url_for("login")`.
  - Otherwise: render `profile.html` with hardcoded sample data (see "Sample data" below).

No other new routes.

### Sample data (hardcoded in the route for this step)
Pass these template variables:
- `user`: a dict with:
  - `name`: taken from `session["user_name"]`, so the page greets whoever is signed in.
  - `email`: a placeholder such as `"demo@spendly.com"`.
  - `member_since`: a placeholder date string such as `"2026-01-15"`.
  - `initials`: derived from `name`, e.g. "DU" for "Demo User".
- `stats`: a dict with:
  - `total_spent`: a float, in rupees.
  - `transaction_count`: an int.
  - `top_category`: a string from `CATEGORIES`.
- `transactions`: a list of about 8 dicts, newest first. Each has:
  - `date`: ISO format `YYYY-MM-DD`.
  - `description`: a string.
  - `category`: a value from `CATEGORIES`.
  - `amount`: a float.
- `categories`: a list of dicts with `name`, `amount` and `percent` (an int from 0 to 100), sorted by amount in descending order. The percentages add up to 100.

`stats` and `categories` must agree with `transactions`: the sum of amounts, the count and the top category all match. Keep the data in one module-level constant or a small helper in `app.py`, so the route stays "get data, render template". There is no DB access in this step.

## Database changes
No database changes. The existing `users` table (`id`, `name`, `email`, `password_hash`, `created_at`) and `expenses` table (`id`, `user_id`, `amount`, `category`, `date`, `description`, `created_at`) already hold everything the page will eventually show. This step adds no new helpers to `database/db.py`.

## Templates
- **Create:**
  - `templates/profile.html`: extends `base.html` and sets `{% block title %}Profile · Spendly{% endblock %}`. Sections, in order:
    1. **Profile header card:**
       - An initials avatar (circle using `--accent` / `--accent-light`).
       - The name in `--font-display`.
       - The email and "Member since" in `--ink-muted`.
    2. **Summary stats row:** three stat cards.
       - Total spent, formatted as `₹1,240.00`.
       - Number of transactions.
       - Top category.
       - The total is the visually dominant figure.
    3. **Recent transactions:** a semantic `<table>` with the columns Date, Description, Category (shown as a small pill/badge) and Amount.
       - Amounts are right-aligned, in `₹` with Indian digit grouping, and use `font-variant-numeric: tabular-nums`.
       - Include an empty state: if `transactions` is empty, show "No expenses yet" plus a link to `url_for('add_expense')`.
    4. **Spending by category:** one row per category showing the name, the rupee amount, the percentage, and a horizontal bar whose width comes from `percent`.
- **Modify:**
  - `templates/base.html`: when logged in, turn the "Hi, {{ session.user_name }}" greeting from a `<span>` into a link to `url_for('profile')`, keeping the `nav-greeting` class. Don't change the logged-out links.

## Files to change
- `app.py`:
  - Replace the `/profile` stub with the guarded route.
  - Add the hardcoded sample data as a module-level constant or helper.
- `templates/base.html`: make the nav greeting link to the profile.
- `static/css/style.css`: add a new `/* ---- Profile ---- */` section for the profile card, avatar, stat cards, transactions table, category pills and category bars.
  - Add responsive rules to the existing `@media (max-width: 900px)` and `(max-width: 600px)` blocks.
  - Add hover and focus styles for the new nav link.
- `.claude/CLAUDE.md`: in the route table, mark `GET /profile` as "Implemented — renders `profile.html` (sample data; real data in a later step)".

## Files to create
- `templates/profile.html`

## New dependencies
No new dependencies.

## Rules for implementation
- No SQLAlchemy or ORMs.
- Parameterised queries only. This step needs no queries, and none may be added to the route.
- Passwords hashed with werkzeug. This step doesn't touch authentication logic.
- Use CSS variables and never hardcode hex values. If a category needs its own colour, add it as a named variable in `:root`.
- All templates extend `base.html`.
- Use `url_for()` for every link and redirect. Never hardcode a URL.
- No DB logic in the route. Don't call `get_db()` or add helpers to `database/db.py` in this step.
- Format money in rupees (`₹`), never `$` or USD. Use Indian digit grouping, e.g. `₹1,23,456.00`. Do this with a small Jinja filter or helper, not by hand in the template.
- Fonts: `--font-display` for the page and card headings, `--font-body` for everything else.
- The page must work at 375px, 768px and 1200px.
  - Stat cards and sections collapse to one column.
  - The table scrolls horizontally or stacks.
  - Tap targets are at least 40px.
- Use semantic markup: `<section>` for each block, a real `<table>` with `<th scope="col">`, and visible `:focus-visible` states.
- No JavaScript is needed for this step. Leave `static/js/main.js` unchanged; period filtering and other interactivity belong to a later step.
- Don't implement the expense routes (Steps 7–9). Links to `add_expense` may be rendered, but those routes stay stubs.
