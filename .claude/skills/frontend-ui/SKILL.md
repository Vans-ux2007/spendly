---
name: frontend-ui
description: Designs, builds or redesigns UI pages and components for Spendly, the Flask + Jinja personal expense tracker, using its existing design system, plain CSS and vanilla JS. Use this whenever the user says "design the ___ page", "create UI for ___", "/frontend-ui", "redesign/improve this page", "make this look better", or asks for any visual or layout change to a Spendly template, even if they don't say "UI".
---

# Spendly Frontend UI Designer

Build modern, production-ready UI for Spendly that looks like it belongs to the app already there. The job is the **look and layout only**: the backend, routes and data flow stay exactly as they are.

## Inputs

- **Target** (required): the page or component, e.g. "dashboard", "login page", "expense list card". If it's unclear which template this means, ask before you start.
- **Optional**: constraints ("mobile first", "no JS"), sample data, or a reference (a screenshot, a site the user likes).

## Step 1: Read before designing

The design must match what exists, so read these first. Don't work from memory: the files change as the project grows.

1. `.claude/CLAUDE.md`: project rules and the route table (which routes are real and which are stubs).
2. `static/css/style.css`: especially the `:root` variables and the existing sections.
3. `templates/base.html`: the shared navbar, footer, fonts and blocks.
4. The target template, if it exists, plus `app.py` for the route that renders it. Note every variable, form field `name`, `url_for()` call and `{% block %}` the page uses. These connect the page to the backend and must survive the redesign.

## Step 2: Stay inside the UI boundary

The user wants nothing but the UI changed. In practice:

**You may change:** markup and class names inside templates, `static/css/style.css`, and `static/js/main.js` (for UI behaviour only).

**Leave alone:**
- `app.py`, `database/`, `requirements.txt`, and route names.
- Form `action`/`method`, input `name` attributes, and `required`/`type` attributes that validation depends on.
- Jinja variables, `{% if %}`/`{% for %}` logic, flash-message handling, and `url_for()` targets. You can wrap or move them, but they must keep doing what they do.
- Stub routes. If the page's route is still a stub (see the CLAUDE.md table), you can create or design the template, but don't wire up the route. Say in your summary that the route still needs its step.

If a good design seems to need a backend change (new data, a new field), don't make it. Mention it as a suggestion instead.

## Step 3: Design within Spendly's system

Spendly has a calm, editorial, warm-paper look. Extend that look rather than replacing it.

**Tokens:** always use the `:root` variables (`--ink*`, `--paper*`, `--accent` deep green, `--accent-2` amber, `--danger`, `--border*`, `--radius-sm/md/lg`). Don't hard-code a hex value that a token already covers. If you really need a new colour (e.g. a category colour), add it as a named variable in `:root`.

**Type:** `--font-display` (DM Serif Display) for page titles and card headings. `--font-body` (DM Sans) for everything else. Use font weight and `--ink-muted` to build hierarchy, not lots of different sizes.

**Layout:** cards follow the pattern `background: var(--paper-card); border: 1px solid var(--border); border-radius: var(--radius-md);` with generous padding (1.5–2rem). Use CSS grid or flex and keep spacing in steps of 0.25rem. Constrain content to `--max-width` (or `--auth-width` for forms).

**Money:** amounts are in rupees. Show them as `₹1,240.00`, right-aligned in tables, with `font-variant-numeric: tabular-nums`. Use `--accent` for income or savings, `--danger` for overspend, and a neutral colour for ordinary expenses.

**Icons:** use Lucide (or Heroicons) icons pasted in as **inline SVG**: `width/height` 18–20, `stroke="currentColor"`, `stroke-width="1.75"`, `aria-hidden="true"`. Don't mix the two sets on one page. Every icon should name something real: a category, an action, a status. Skip purely decorative icons. Only add the Lucide CDN script if the user asks for it.

**Responsive:** it must work at 375px, 768px and 1200px. Add rules to the existing `@media (max-width: 900px)` / `(max-width: 600px)` blocks rather than inventing new breakpoints. Grids collapse to one column, tables become stacked cards or scroll horizontally, and tap targets are at least 40px.

**States and accessibility:** design the empty state ("No expenses yet" plus a call to action), hover and `:focus-visible` states, and error and success messages (reuse `.auth-error`/`.auth-success` styling where it fits). Use semantic elements (`<main>`, `<section>`, `<table>`, `<button>` for actions), give every input a `<label>`, and keep contrast readable.

**Avoid** generic or dated UI: Bootstrap-looking defaults, heavy drop shadows, gradients everywhere, neon or rainbow palettes, centred-everything layouts, emoji as icons, tiny grey text, and walls of identical cards with no hierarchy. Each screen should make it obvious what matters most, usually a total or the primary action.

## Step 4: Code conventions

- **CSS**: add new styles to `style.css` as their own section, using the existing banner comment style:
  ```css
  /* ------------------------------------------------------------------ */
  /* Dashboard                                                           */
  /* ------------------------------------------------------------------ */
  ```
  Use class selectors only: no IDs and no `!important`. Prefix classes by page or component (`.dash-`, `.expense-`) so they don't clash. Put no inline `style=""` in templates.
- **JS**: vanilla only. Follow the pattern in `main.js`: one IIFE per feature that returns early if its element isn't on the page, `var`/`function` style, and comments explaining why. Use JS only where CSS can't do the job (toggles, filters, modals). The page must still work without it.
- **Templates**: extend `base.html`, fill `{% block title %}` and `{% block content %}`, and link only through `url_for()`.

## Step 5: Edit, then report

Edit the files directly. Then reply in this format, kept short:

```
## UI structure
- <section/component>: <what it is and what changed, one line each>

## Files changed
- templates/<page>.html: <summary>
- static/css/style.css: <new section name>
- static/js/main.js: <only if touched>

## Notes
- <anything left for a backend step, or design trade-offs; omit if none>
```

Don't paste full file contents back into the reply, since the edits are already in the files. Finish by suggesting the user check the page at `http://localhost:5001/<route>` at both desktop and phone widths.