#!/usr/bin/env bash
# First run sets up Python packages, then starts the app. Open http://127.0.0.1:8050
set -euo pipefail
cd "$(dirname "$0")"
[ -d .venv ] || { python3 -m venv .venv && .venv/bin/pip -q install -r requirements.txt; }
exec .venv/bin/python app.py
