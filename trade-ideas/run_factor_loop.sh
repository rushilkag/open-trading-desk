#!/usr/bin/env bash
# Steps 3 and 4: RD-Agent proposes and tests new factors for 5 rounds, then the benchmark is
# run again with the factors it kept. Needs your model key in .env. Research only.
set -euo pipefail
cd "$(dirname "$0")"
[ -f .env ] || { echo "Copy .env.example to .env and add your model key first."; exit 1; }
grep -Eq '^(ANTHROPIC|OPENAI|DEEPSEEK|AZURE)_API_KEY=.+' .env || { echo "No model key in .env yet."; exit 1; }
ROUNDS="${1:-5}"
if grep -q '^LITELLM_PROXY_API_BASE=http://127.0.0.1' .env; then   # local embedding server
  export NO_PROXY="127.0.0.1,localhost${NO_PROXY:+,$NO_PROXY}"
  .venv-rdagent/bin/python setup/local_embeddings.py & EMB=$!
  trap 'kill $EMB 2>/dev/null || true' EXIT
  sleep 20
fi
.venv-rdagent/bin/rdagent health_check
.venv-rdagent/bin/rdagent fin_factor --loop-n "$ROUNDS"
.venv-rdagent/bin/python research/collect_kept_factors.py
.venv/bin/python research/compare.py
echo "Comparison saved to research/comparison.md. Kept factors are in factors/ and the scanner now uses them."
