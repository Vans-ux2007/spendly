# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

**Spendly** is a personal expense tracker (amounts in rupees) built with Flask and Jinja templates, with plain CSS and vanilla JS. It is a step-by-step learning project: a lot of the code is still scaffolding, and the stubs name the "Step N" where each feature gets built.

## Commands

```bash
source venv/bin/activate          # the venv is already in the repo (Python 3.13); it is gitignored
pip install -r requirements.txt   # flask, werkzeug, pytest, pytest-flask
python app.py                     # dev server with debug on, at http://localhost:5001 (not 5000)
pytest                            # run all tests (there are none yet)
pytest tests/test_x.py::test_name # run a single test
```

There is no linter, build step or JS bundler.

## Architecture

expense-tracker/
├── app.py                  # Flask app: routes and the entry point
├── database/
│   ├── __init__.py         # makes database/ a Python package
│   └── db.py               # database helpers (currently only comments)
├── templates/              # Jinja2 HTML pages
│   ├── base.html           # shared layout: fonts, CSS, JS, page blocks
│   ├── landing.html        # home page at /
│   ├── login.html          # sign-in form at /login
│   ├── profile.html        # profile page at /profile (login required)
│   └── register.html       # sign-up form at /register
├── static/                 # files served as-is
│   ├── css/style.css       # all styling
│   └── js/main.js          # JavaScript (currently empty)
├── requirements.txt        # Python dependencies
└── .gitignore

## Code Style

- Python: PEP 8, snake_case for all variables and functions
- Templates: Jinja2 with `url_for()` for every internal link — never hardcode URLs
- Route functions: one responsibility only — fetch data, render template, done
- DB queries: always use parameterized queries (`?` placeholders) — never f-strings in SQL
- Error handling: use `abort()` for HTTP errors, not bare `return "error string"`

## Tech Constraints

- **Flask Only** - no FastAPI,no Django,no other frameworks.
- **VanillaJS Only** - no React,no JQuery,pure vanilla JS
- **No new pip packages** - work within `requirements.txt' unless explicitly told otherwise.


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
| `GET /register` | Implemented — renders `register.html` |
| `GET/POST /login` | Implemented — sign-in form; POST verifies credentials and starts a session |
| `GET /logout` | Implemented — clears the session, redirects to `/login` |
| `GET /profile` | Implemented — renders `profile.html` with the signed-in user's details (sample transactions; real expenses in a later step), login required |
| `GET /expenses/add` | Stub — Step 7 |
| `GET /expenses/<id>/edit` | Stub — Step 8 |
| `GET /expenses/<id>/delete` | Stub — Step 9 |

**Do not implement a stub route unless the active task explicitly targets that step.**


## Warnings and things to avoid

- **Never use raw string returns for stub routes** once a step is implemented — always render a template
- **Never hardcode URLs** in templates — always use `url_for()`
- **Never put DB logic in route functions** — it belongs in `database/db.py`
- **Never install new packages** mid-feature without flagging it — keep `requirements.txt` in sync
- **Never use JS frameworks** — the frontend is intentionally vanilla
- **`database/db.py`** — do not assume helpers exist until the step that implements them
- **FK enforcement is manual** — SQLite foreign keys are off by default; `get_db()` must run `PRAGMA foreign_keys = ON` on every connection
- The app runs on **port 5001**, not the Flask default 5000 — don't change this