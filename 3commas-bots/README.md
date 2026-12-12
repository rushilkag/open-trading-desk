# 3Commas replacement: two open-source bots on your own machine

- `freqtrade/`: a signal + DCA bot ([freqtrade](https://github.com/freqtrade/freqtrade)), running in **dry-run** with a $5,000 paper wallet.
- `hummingbot/`: a pure market making bot ([hummingbot](https://github.com/hummingbot/hummingbot)), running on the **paper trade** connector.
- `summary.py`: one evening summary for both.

**Paper only.** `dry_run` is `true` and the market maker uses a `_paper_trade` connector. Neither bot
has, needs or asks for exchange keys. Do not change either setting until you decide to go live.

## Start (Docker; on Windows do all of this inside WSL2)

```bash
cd freqtrade
docker compose pull
docker compose up -d
docker compose logs -f          # look for "Dry run is enabled" and "Bot heartbeat"
```

```bash
cd hummingbot
cp .env.example .env            # then open .env and choose any password
docker compose pull
docker compose up -d
docker exec hummingbot hbot status
```

Stop either bot with `docker compose stop` in its folder.

## The DCA bot (`freqtrade/user_data/strategies/DcaEmaRsi.py`)

| Rule | Value |
|---|---|
| Pairs, timeframe | BTC/USDT, ETH/USDT, SOL/USDT on 1h, closed candles only |
| Entry | first close back above the 20 EMA, after RSI 14 went under 30 while price was under the EMA |
| Safety buys | up to 3, each 2% below the previous fill and 1.5x its size |
| Take profit | price 3% above the average entry |
| Stop loss | none (none was specified) |
| Wallet | $5,000 paper, split over 3 pairs; the first buy is about $203 so all 4 buys fit |

Every number is a constant at the top of the strategy file.

### Backtest: 23 Dec 2024 to 23 Dec 2026, 0.1% fee per side, OKX candles

| | DCA bot | Buy and hold (equal thirds) |
|---|---|---|
| Result | **-52.5%** ($5,000 to $2,374) | **-56.5%** |
| Trades | 75 | |
| Win rate | 96% (72 take profits, 3 still open at a loss) | |
| Max drawdown | 64.4% of closed-trade balance, 69.2% of wallet | BTC 67%, ETH 74%, SOL 82% |
| Worst trade | SOL/USDT -71.8% (-$1,581), open since 8 Oct 2025 | |

What happened: the bot took 72 profits of about 2.8% each (+$1,665), then on 8 Oct 2025 opened
BTC, ETH and SOL near the top. All three used every safety buy within days and have been open ever
since, for 440 days, while the market fell 60 to 70%. With no stop loss the whole wallet has been
stuck in those three trades for over a year. Buy and hold per coin over the same window: BTC -49.5%,
ETH -52.9%, SOL -66.5%.

This strategy as specified is not profitable over these two years. It is slightly less bad than
holding, and only because it sat in cash for part of the time.

Checks on the backtest itself:
- every take profit filled at exactly +3.00% over the average entry (0 exceptions in 72)
- every safety buy filled at least 2% under the previous fill and was 1.5x its size (0 exceptions).
  Fills are checked on 5-minute candles, so in fast drops a buy can fill lower than -2% (mean -2.3%, worst -5.1%)
- `lookahead-analysis`: no bias (20 signals, 0 biased). `recursive-analysis`: 0.000% drift at the strategy's 200 startup candles

Full tables: `freqtrade/backtest_report.txt`. Run it again:

```bash
cd freqtrade
docker compose run --rm freqtrade download-data --config user_data/config.json --timeframes 1h 5m --timerange 20241101-
docker compose run --rm freqtrade backtesting --config user_data/config.json --strategy DcaEmaRsi \
  --timerange 20241223-20261223 --timeframe-detail 5m --fee 0.001 --dry-run-wallet 5000
docker compose run --rm freqtrade lookahead-analysis --config user_data/config.json --strategy DcaEmaRsi --timerange 20250601-20261223
docker compose run --rm freqtrade recursive-analysis --config user_data/config.json --strategy DcaEmaRsi --timerange 20260601-20261223
```

