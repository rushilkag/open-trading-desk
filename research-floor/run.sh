#!/usr/bin/env bash
# First run makes a virtualenv and installs the packages; after that it just starts.
set -e
cd "$(dirname "$0")"
if [ ! -d .venv ]; then python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt; fi
echo "Open http://127.0.0.1:${PORT:-8060}"
exec .venv/bin/python app.py
