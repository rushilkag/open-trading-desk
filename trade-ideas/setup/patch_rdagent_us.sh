#!/usr/bin/env bash
# Points RD-Agent's qlib factor loop at US data (S&P 500) instead of its built-in Chinese setup.
# Usage: setup/patch_rdagent_us.sh RD-Agent        (safe to run twice)
set -euo pipefail
R="${1:?path to the RD-Agent clone}/rdagent"
HERE="$(cd "$(dirname "$0")" && pwd)"
for f in "$R"/scenarios/qlib/experiment/factor_template/conf_*.yaml "$R"/scenarios/qlib/experiment/model_template/conf_*.yaml; do
  sed -i -e 's#qlib_data/cn_data#qlib_data/us_data#' -e 's#region: cn#region: us#' \
         -e 's#&market csi300#\&market sp500#' -e 's#&benchmark SH000300#\&benchmark ^GSPC#' \
         -e 's#limit_threshold: 0.095#limit_threshold: null#' \
         -e 's#open_cost: 0.0005#open_cost: 0.001#' -e 's#close_cost: 0.0015#close_cost: 0.001#' \
         -e 's#min_cost: 5#min_cost: 0#' "$f"
done
# price/volume table handed to the factor code: S&P 500 members only, same region
G="$R/scenarios/qlib/experiment/factor_data_template/generate.py"
sed -i -e 's#qlib.init(provider_uri="~/.qlib/qlib_data/cn_data")#qlib.init(provider_uri="~/.qlib/qlib_data/us_data", region="us")#' \
       -e 's#^instruments = D.instruments()#instruments = D.instruments("sp500")#' "$G"
sed -i 's#| CSI300  |#| S\&P 500 |#' "$R/scenarios/qlib/experiment/prompts.yaml"
# do not download Chinese data when the US data is already there
sed -i -e 's#/ "qlib_data" / "cn_data").exists()#/ "qlib_data" / "us_data").exists()#' \
       -e 's#qlib_data/cn_data --region cn --interval 1d#qlib_data/us_data --region us --interval 1d#' "$R/utils/env.py"
cp "$HERE/qlib.Dockerfile" "$R/scenarios/qlib/docker/Dockerfile"
# the small debug table: take 100 stocks that actually traded in its 2018-2019 window
sed -i 's#\.loc\[data\.reset_index()\["instrument"\]\.unique()\[:100\]\]#.loc[lambda d: d.index.get_level_values(0).unique()[:100]]#' "$G"
echo "RD-Agent patched for US data"
