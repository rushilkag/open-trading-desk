<h1 align="center">open-trading-desk</h1>

<p align="center">
  Paid trading tools rebuilt on open-source software and run on your own machine.<br>
  <b>Paper trading and research only. No exchange keys. No orders.</b>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/license-MIT-blue" alt="MIT license">
  <img src="https://img.shields.io/badge/mode-paper%20only-brightgreen" alt="paper only">
  <img src="https://img.shields.io/badge/exchange%20keys-none-lightgrey" alt="no keys">
  <img src="https://img.shields.io/badge/python-3.10%20%7C%203.12-informational" alt="python">
</p>

<p align="center">
  <a href="research-floor"><img src="research-floor/ref/floor.gif" alt="Fund Floor: a pixel-art office running a paper fund. Trades print, a losing desk gets three strikes and is replaced" width="900"></a><br>
  <sub><a href="research-floor"><b>Fund Floor</b></a>: a $1,000,000 paper fund you can walk around. Real prices, paper trades, three strikes and the desk gets a new hire.</sub>
</p>

---

## What's inside

| Folder | Stands in for | Built on | What it does |
|---|---|---|---|
| [`bloomberg-terminal/`](bloomberg-terminal) | a market data terminal | [OpenBB](https://github.com/OpenBB-finance/OpenBB), [Kronos](https://github.com/shiyu-coder/Kronos), [Textual](https://github.com/Textualize/textual) | One screen of live stocks, indexes, crypto, FX, rates and news, plus a 100-path price forecast chart |
| [`tradingview/`](tradingview) | premium chart indicators | [lightweight-charts](https://github.com/tradingview/lightweight-charts), [smart-money-concepts](https://github.com/joshyattridge/smart-money-concepts) | Trend band, liquidity map and volume-profile "hologram" on live BTC/USDT, with an alert when all three agree |
| [`3commas-bots/`](3commas-bots) | hosted trading bots | [freqtrade](https://github.com/freqtrade/freqtrade), [hummingbot](https://github.com/hummingbot/hummingbot) | A DCA bot in dry-run and a market maker on a paper connector, with one evening summary |
| [`trade-ideas/`](trade-ideas) | an AI stock scanner | [qlib](https://github.com/microsoft/qlib), [RD-Agent](https://github.com/microsoft/RD-Agent) | A daily S&P 500 scan: top 10 long and short ideas with the 3 features behind each |
| [`research-floor/`](research-floor) | a fund you can walk around | [yfinance](https://github.com/ranaroussi/yfinance), [FastAPI](https://github.com/fastapi/fastapi) | A walkable pixel-art office running a $1,000,000 paper fund: three rooms research 18 stocks and trade a paper book that is saved between runs. You play the owner, and three strikes replaces a losing desk |

Each folder has its own README with setup steps and the details behind every number.

<p align="center"><img src="tradingview/ref/round3.png" alt="Three indicators and a signal log on live BTC/USDT" width="900"></p>

<p align="center"><img src="bloomberg-terminal/ref/round3.png" alt="Terminal dashboard" width="900"></p>

## The honest results

This repo reports what the tests showed, including when the answer was "this doesn't work".

| Test | Result |
|---|---|
| DCA bot, BTC/ETH/SOL, 2 years, 0.1% fees | **-52.5%**, against -56.5% for buy and hold. 96% of trades won, then three positions opened near the top were never closed (no stop loss in the spec) |
| LightGBM Alpha158 on the S&P 500, 2017-2020, after costs | **4.8% a year behind the index**. IC 0.0066 |
| Indicator signals changing in hindsight | **None.** Same history with 3 different forming candles gives identical signals, and past signals are unchanged at 12 earlier cut-off points |
| Look-ahead and recursive bias checks on the DCA strategy | Clean |

Nothing here has shown a trading edge. What it gives you is a free place to watch markets and to
test an idea on paper before believing it.

## Quick start

```bash
git clone https://github.com/rushilkag/open-trading-desk.git
cd open-trading-desk
```

| Tool | Start it |
|---|---|
| Indicators | `cd tradingview && ./run.sh`, then open http://127.0.0.1:8050 |
| Terminal | `cd bloomberg-terminal`, make a Python 3.12 venv, `pip install -r requirements.txt`, `./run.sh`, then open http://localhost:8000 |
| Bots | `docker compose up -d` in `3commas-bots/freqtrade` and in `3commas-bots/hummingbot` (see its README for the one password to set) |
| Scanner | `cd trade-ideas && bash setup/install.sh`, then `./daily_scan.sh` |
| Fund floor | `cd research-floor && ./run.sh`, then open http://127.0.0.1:8060 |

Needs Python, Docker for the bots and the factor search, and git. On Windows, use WSL2.
Built and tested on Linux.

## Safety rules this repo keeps

- `dry_run` is `true` and the market maker uses a paper-trade connector.
- No file asks for, stores or reads an exchange API key.
- The scanner and the indicators only print signals. They cannot place an order.
- The only optional keys are ones you add yourself in a local `.env`: a FRED key for one rates
  series, a Telegram bot token for the evening summary, and a model key for the factor search or
  for the fund floor's desk talk.

## Not financial advice

This is software for learning and research. Markets can and do take all of your money. Nothing in
this repository is a recommendation to buy or sell anything.

## Credits and licenses

The code written for this repository is under the [MIT license](LICENSE). It stands on other
people's work, which keeps its own license:

- `bloomberg-terminal/vendor/Kronos` is a copy of the Kronos model code (MIT, see the LICENSE in that folder).
- `tradingview/static/lightweight-charts.standalone.production.js` is TradingView Lightweight Charts (Apache 2.0, see the LICENSE beside it).
- `bloomberg-terminal/data/countries.geojson` is Natural Earth (public domain).
- Market data comes from Yahoo Finance and public exchange APIs at run time and is not redistributed here,
  apart from a small candle snapshot used by one test.

Bloomberg, TradingView, 3Commas and Trade Ideas are trademarks of their owners. This project is not
affiliated with or endorsed by any of them, and it copies none of their code.
