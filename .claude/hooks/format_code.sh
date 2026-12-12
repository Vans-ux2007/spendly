#!/usr/bin/env bash
# PostToolUse hook (matcher: Write|Edit): format the file Claude just changed.
#
# Reads the tool call as JSON on stdin. Always exits 0 so a formatter problem
# (e.g. a syntax error black can't parse) never blocks Claude.
#
#   .py              black, else ruff format, else autopep8
#   .js .css .json   prettier, only if it is already installed (no npx download)
#   .html            skipped on purpose: templates/ is Jinja, and prettier
#                    breaks {% %} / {{ }} blocks

file=$(jq -r '.tool_input.file_path // empty')

[ -n "$file" ] && [ -f "$file" ] || exit 0

case "$file" in
  */venv/* | */node_modules/* | */.git/* | */__pycache__/*) exit 0 ;;
esac

case "$file" in
  *.py)
    if command -v black > /dev/null; then
      black --quiet "$file"
    elif command -v ruff > /dev/null; then
      ruff format --quiet "$file"
    elif command -v autopep8 > /dev/null; then
      autopep8 --in-place "$file"
    fi
    ;;
  *.js | *.css | *.json)
    if command -v prettier > /dev/null; then
      prettier --write --log-level silent "$file"
    fi
    ;;
esac

exit 0
