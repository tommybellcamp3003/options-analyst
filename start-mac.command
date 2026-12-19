#!/bin/bash
# Double-click this file to start the Options Analyst dashboard (Mac).
# On Linux, run it from a terminal: ./start-mac.command
# The first run sets everything up (a few minutes). After that it starts in seconds.

cd "$(dirname "$0")" || exit 1

fail() {
  echo
  echo "  $1"
  echo
  read -r -p "Press Enter to close this window." _
  exit 1
}

VENV_PY=".venv/bin/python"

# Get the newest version from GitHub before starting (.env and var/ are never touched).
# Kept as one if-block on purpose: bash reads a script as it runs, and the update can
# replace this file, so the fresh copy is started from the top straight away.
if [ "$1" != "--updated" ] && [ -x "$VENV_PY" ]; then "$VENV_PY" -m options_analyst.updater; exec /bin/bash "$0" --updated; fi

if [ ! -x "$VENV_PY" ]; then
  echo
  echo "First-time setup: this takes a few minutes. Please wait..."
  echo
  BASE_PY=""
  for c in python3.13 python3.12 python3.11 python3; do
    if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
      BASE_PY="$c"; break
    fi
  done
  if [ -z "$BASE_PY" ]; then
    command -v open >/dev/null 2>&1 && open "https://www.python.org/downloads/"
    fail "Python 3.11 or newer was not found. Install it from https://www.python.org/downloads/ and then double-click this file again."
  fi
  "$BASE_PY" -m venv .venv || fail "Could not set up the app folder. Delete the .venv folder and try again."
fi

if ! cmp -s pyproject.toml .venv/installed-pyproject.toml; then
  echo "Installing the app's building blocks. This needs an internet connection..."
  "$VENV_PY" -m pip install --upgrade pip >/dev/null 2>&1
  "$VENV_PY" -m pip install -e . || fail "Setup did not finish. Check your internet connection and try again. If it keeps failing, delete the .venv folder and try once more."
  cp pyproject.toml .venv/installed-pyproject.toml
  echo
  echo "Setup finished."
  echo
fi

"$VENV_PY" -m options_analyst.launch || fail "The app stopped because of an error (see the messages above)."
