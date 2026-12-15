#!/usr/bin/env bash
# One-time setup. Run from the trade-ideas folder:  bash setup/install.sh
# Needs: git, Python 3.10, Docker (for RD-Agent). On Windows use WSL2.
set -euo pipefail
cd "$(dirname "$0")/.."
venv() { if command -v uv >/dev/null; then uv venv -q --seed --python 3.10 "$1"; else python3.10 -m venv "$1"; fi; "$1/bin/python" -m pip -q install --upgrade pip; }

# 1. qlib from source, as its README says
[ -d qlib ] || git clone https://github.com/microsoft/qlib.git
git -C qlib checkout -q 8a165037314818e6d6b93dc165841e5582063a74 2>/dev/null || echo "using qlib's current commit"
[ -d .venv ] || venv .venv
.venv/bin/python -m pip -q install numpy cython
.venv/bin/python -m pip -q install ./qlib yfinance tables pyyaml

# 2. qlib's US daily data (about 450 MB download)
if [ ! -d "$HOME/.qlib/qlib_data/us_data/features" ]; then
  .venv/bin/python qlib/scripts/get_data.py qlib_data --target_dir "$HOME/.qlib/qlib_data/us_data" --region us
fi

# 3. RD-Agent from source, pointed at the US data
[ -d RD-Agent ] || git clone https://github.com/microsoft/RD-Agent.git
git -C RD-Agent checkout -q 484776c211e4fbbeef03e0ec00d6bbee7362a4f4 2>/dev/null || echo "using RD-Agent's current commit"
[ -d .venv-rdagent ] || venv .venv-rdagent
.venv-rdagent/bin/python -m pip -q install -e ./RD-Agent
.venv-rdagent/bin/python -m pip -q install fastembed fastapi uvicorn   # for the local embedding server
bash setup/patch_rdagent_us.sh RD-Agent
echo "Setup done. Next: see README.md"
