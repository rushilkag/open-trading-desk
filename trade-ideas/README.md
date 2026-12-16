# Trade Ideas replacement: qlib + RD-Agent on your own machine

A daily S&P 500 scanner (top 10 long and short ideas with the 3 factors driving each) built on
Microsoft's [qlib](https://github.com/microsoft/qlib), with [RD-Agent](https://github.com/microsoft/RD-Agent)
set up to search for new factors.

**Research and paper only.** Nothing here places orders or connects to a broker.

## Where things stand

| Step | Status |
|---|---|
| 1. qlib from source, US daily data | Done |
| 2. LightGBM Alpha158 benchmark | Done, results below |
| 3. RD-Agent factor loop, 5 rounds | **Not run: needs your model key.** Set up and tested up to the point where the model is called |
| 4. Benchmark again with kept factors | Waiting on step 3. The comparison tool is tested and runs as part of the same command |
| 5. Daily scanner | Done, on the benchmark model |

## Setup

```bash
bash setup/install.sh
```

Installs qlib and RD-Agent from source into two Python 3.10 environments, downloads qlib's US data
to `~/.qlib/qlib_data/us_data`, and points RD-Agent at it (RD-Agent ships set up for Chinese
stocks and a GPU image; `setup/patch_rdagent_us.sh` switches it to the S&P 500 and a CPU image).
Needs git, Python 3.10 and Docker. On Windows use WSL2.

## Benchmark result (step 2)

```bash
.venv/bin/qrun configs/baseline_us_alpha158.yaml
```

S&P 500, trained 2008-2014, tested 2017-01 to 2020-08, holding the top 50 stocks, 0.1% cost per side.

| | LightGBM Alpha158 |
|---|---|
| IC | 0.0066 (Rank IC 0.0047) |
| Yearly return vs S&P 500, after costs | **-4.8%** |
| Yearly return vs S&P 500, before costs | -2.0% |
| Max drawdown vs S&P 500, after costs | 21.4% |
| S&P 500 itself, same years | +12.1% a year, max drawdown 38.2% |

The benchmark model has almost no skill on US large caps in this test: it trails the index. Full
output: `research/baseline_result.txt`. qlib's free US data ends in November 2020, which is why the
test stops there.

## Factor search (steps 3 and 4)

```bash
cp .env.example .env      # then put your own model key in .env
./run_factor_loop.sh      # 5 rounds; ./run_factor_loop.sh 10 for more
```

`.env.example` is set up for a Claude (Anthropic) key: RD-Agent also needs an embedding model, which
Anthropic does not offer, so a small open one (`setup/local_embeddings.py`) runs on your machine and
no second key is needed. An OpenAI key works too (Option B in the file). Run this on your own
machine, not in a cloud session.

This runs `rdagent fin_factor --loop-n 5`, copies the code of the factors RD-Agent kept into
`factors/`, and runs the benchmark again with them on the same test years and costs. The result is
written to `research/comparison.md`. Keep a factor set only if it beats the Alpha158-only column
after costs. Expect a few dollars of model usage and a few hours.

## Daily scanner (step 5)

```bash
./daily_scan.sh
```

Downloads fresh prices for today's S&P 500 members from Yahoo Finance, trains the benchmark model
(plus any files in `factors/`) on 2012 to a year ago, and prints and saves `scans/YYYY-MM-DD.csv`:
top 10 longs and shorts, each with the 3 features that pushed its score most. Takes about 3 minutes.
To run it every weekday morning, add with `crontab -e` (your own folder, your own time zone):

```
30 7 * * 1-5 cd /path/to/trade-ideas && ./daily_scan.sh >> scans/cron.log 2>&1
```

**How lists are scored.** The model predicts the return from the next close to the close after it
(qlib's standard target). A list made from Monday's close is about Tuesday's close to Wednesday's
close, so it is scored on Thursday morning, not the next morning. Each run scores every list whose
two closes are in and adds a row to `scans/scores.csv`: average return of the longs, of the shorts,
of all stocks, long minus short, and the rank IC of the full ranking.

Things to know:
- The stock list is today's S&P 500 members, so the training history leaves out companies that
  dropped out of the index. That flatters history a little.
- Yahoo's daily feed sometimes leaves out the latest finished day while the market is open. The
  updater rebuilds such days from hourly bars; their volume is lower than the official figure.
  Running before the open avoids this.
- A handful of lists says nothing. Judge the scanner on a few months of `scans/scores.csv`.
