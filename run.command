#!/bin/zsh
# macOS / Linux launcher: double-click (macOS) or run ./run.command
# First run creates a private Python environment and installs what's needed.
cd "$(dirname "$0")" || exit 1
if [ ! -x .venv/bin/python ]; then
  echo "First run: setting up (this takes a minute)…"
  python3 -m venv .venv && ./.venv/bin/pip install -q -r requirements.txt || exit 1
fi
exec ./.venv/bin/python mosaic.py
