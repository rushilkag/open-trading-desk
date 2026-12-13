#!/usr/bin/env bash
# Every morning: fresh prices, new top 10 long/short list, score older lists. Research only.
set -euo pipefail
cd "$(dirname "$0")"
.venv/bin/python scanner/update_data.py
.venv/bin/python scanner/scan.py
