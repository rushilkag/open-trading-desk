#!/usr/bin/env bash
# Starts the terminal in your browser at http://localhost:8000
cd "$(dirname "$0")"
source .venv/bin/activate
exec textual serve "python app.py"
