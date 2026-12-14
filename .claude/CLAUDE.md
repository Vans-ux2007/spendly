# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

**Spendly** is a personal expense tracker (amounts in rupees) built with Flask and Jinja templates, with plain CSS and vanilla JS. It is a step-by-step learning project: a lot of the code is still scaffolding, and the stubs name the "Step N" where each feature gets built.

## Commands

```bash
source venv/bin/activate          # the venv is already in the repo (Python 3.13); it is gitignored
pip install -r requirements.txt   # flask, werkzeug, pytest, pytest-flask, gunicorn (production server)
python app.py                     # dev server with debug on, at http://localhost:5001 (not 5000)
pytest                            # run all tests (tests/test_NN-slug.py, one file per step)
pytest tests/test_x.py::test_name # run a single test
```

There is no linter, build step or JS bundler.

## Architecture

```text
expense-tracker/
├── app.py                  # Flask app: routes, profile and analytics helpers, template filters (inr, short_date), entry point
├── database/
│   ├── __init__.py         # makes database/ a Python package
│   └── db.py               # SQLite helpers: get_db, init_db, seed_db, user lookup/create/verify, expense list/create/get-by-id/update/remove, CATEGORIES
├── templates/              # Jinja2 HTML pages
│   ├── _expense_form.html  # form shared by the add and edit pages (included, not extended)
│   ├── add_expense.html    # add-expense form at /expenses/add (login required)
│   ├── analytics.html      # analytics page at /analytics (login required)
│   ├── base.html           # shared layout: fonts, CSS, JS, page blocks
│   ├── delete_expense.html # delete confirmation page at /expenses/<id>/delete (login required)
│   ├── edit_expense.html   # edit-expense form at /expenses/<id>/edit (login required)
│   ├── landing.html        # home page at /
│   ├── login.html          # sign-in form at /login
│   ├── privacy.html        # privacy policy at /privacy
│   ├── profile.html        # profile page at /profile (login required)
│   ├── register.html       # sign-up form at /register
│   └── terms.html          # terms and conditions at /terms
├── static/                 # files served as-is
│   ├── css/style.css       # all styling
│   ├── img/favicon.svg     # browser tab icon (the ◈ brand mark)
│   └── js/main.js          # vanilla JS, one IIFE per feature (currently: landing video modal)
├── spendly.db              # SQLite database, created on startup (gitignored)
├── requirements.txt        # Python dependencies
└── .gitignore
```

## Code Style

- Python: PEP 8, snake_case for all variables and functions
- Templates: Jinja2 with `url_for()` for every internal link — never hardcode URLs
- Route functions: one responsibility only — fetch data, render template, done
- DB queries: always use parameterized queries (`?` placeholders) — never f-strings in SQL
- Error handling: use `abort()` for HTTP errors, not bare `return "error string"`

## Tech Constraints

- **Flask Only** - no FastAPI, no Django, no other frameworks.
- **VanillaJS Only** - no React, no JQuery, pure vanilla JS
- **No new pip packages** - work within `requirements.txt` unless explicitly told otherwise.


## Subagent policy

- Always use @Explore subagent for codebase exploration
before implementing any new feature.
- Always use a subagent to verify after test implementation.
- Always use a built in sub agent in plan mode.
- When asked to plan, delegate codebase research 
  to a subagent before presenting the plan


## Implemented vs stub routes

| Route | Status |
|---|---|
| `GET /` | Implemented — renders `landing.html` |
| `GET/POST /register` | Implemented — sign-up form; POST validates, creates the user, redirects to `/login` |
| `GET/POST /login` | Implemented — sign-in form; POST verifies credentials, starts a session, redirects to `/profile` |
| `GET /logout` | Implemented — clears the session, redirects to `/login` |
| `GET /profile` | Implemented — renders `profile.html` with the signed-in user's details and their real expenses for `?period=today|week|month` (default today; stats cover the whole period, table shows the 10 most recent), or for a custom `?start=YYYY-MM-DD&end=YYYY-MM-DD` range (overrides `period`; a single date shows just that day; invalid dates give a 400 with an inline error and fall back to today), login required |
| `GET /analytics` | Implemented — renders `analytics.html` with the signed-in user's spending for `?range=3m|6m|12m` (default 6m; calendar months ending today; unknown values fall back to the default, never an error): summary tiles, comparison with the previous equal-length period, monthly trend, category breakdown with change, top 5 expenses. Read-only, login required |
| `GET /terms` | Implemented — renders `terms.html` (placeholder legal text) |
| `GET /privacy` | Implemented — renders `privacy.html` (placeholder legal text) |
| `GET/POST /expenses/add` | Implemented — add-expense form; POST validates (400 with an inline error if invalid; a blank date means today), saves the expense for the signed-in user, redirects to `/profile?start=<date>`, login required |
| `GET/POST /expenses/<id>/edit` | Implemented — edit form pre-filled with the expense; POST validates like add (400 with an inline error if invalid), updates it, redirects to `/profile?start=<date>`; 404 if the expense is missing or not the signed-in user's, login required |
| `GET/POST /expenses/<id>/delete` | Implemented — GET shows a confirmation page and never deletes; POST deletes the expense; delete and Cancel both return to the profile view passed along as `?period=` or `?start=&end=` (without a valid one, `/profile?start=<date>`); 404 if the expense is missing or not the signed-in user's, login required |

**Do not implement a stub route unless the active task explicitly targets that step.**


## Warnings and things to avoid

- **Never use raw string returns for stub routes** once a step is implemented — always render a template
- **Never hardcode URLs** in templates — always use `url_for()`
- **Never put DB logic in route functions** — it belongs in `database/db.py`
- **Never install new packages** mid-feature without flagging it — keep `requirements.txt` in sync
- **Never use JS frameworks** — the frontend is intentionally vanilla
- **`database/db.py`** — do not assume helpers exist until the step that implements them
- **FK enforcement is manual** — SQLite foreign keys are off by default; `get_db()` runs `PRAGMA foreign_keys = ON`, so always open connections through `get_db()`, never `sqlite3.connect()` directly
- The app runs on **port 5001**, not the Flask default 5000 — don't change this