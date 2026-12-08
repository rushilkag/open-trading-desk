# Bloomberg-style market screen (open source rebuild)

A live market screen in the style of a Bloomberg launchpad, built with
[Textual](https://github.com/Textualize/textual), [OpenBB](https://github.com/OpenBB-finance/OpenBB),
yfinance, ccxt and [Kronos](https://github.com/shiyu-coder/Kronos).

**Read-only.** It shows data. There is no order entry, no broker connection, and it never asks for
exchange keys. The only key it can use is a free FRED key, which you put in `.env` yourself.

## Setup

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # optional: add your FRED key
python check_feeds.py       # calls every feed once and prints panel / source / symbol / last / time
./run.sh                    # then open http://localhost:8000
```

`python app.py` runs it straight in your terminal instead of the browser.

## What is on screen and where each number comes from

| Panel | Source | Refresh |
|---|---|---|
| 11 world indices, 12 stocks, gold, oil, silver, dollar, EUR, JPY | Yahoo Finance (yfinance) | 30 s |
| US 10Y | FRED `DGS10` through OpenBB with your key; otherwise Yahoo `^TNX`, labelled | 30 s |
| BTC, ETH, SOL, XRP and the BTC chart | public exchange API through ccxt (Binance, else Kraken, else Coinbase) | 5 s quotes, 15 s candles |
| World map: 33 countries coloured by their index % change | Yahoo Finance | 5 min |
| News and top stories, tagged with the tickers they can move | public RSS: MarketWatch, WSJ Markets, BBC Business, CoinDesk, Cointelegraph | 2 min |
| Forecast: 100 separate BTC paths, 44 five-minute candles ahead | Kronos-small on the last 400 closed 5m candles | each new candle, one run at a time |
| `TICKER GP` chart: 2 years of daily candles + 50/200 day averages | OpenBB (Yahoo provider) | on demand |

The `FEEDS` bar at the bottom shows the last successful call of every feed, and turns red when one fails.
A cell with no live value shows `—`; nothing on screen is a placeholder number.

## Commands

Type in the top line and press Enter: `NVDA GP`, `SPX GP`, `BTC GP`, `GC1 GP`, `EURUSD GP`. `Esc` closes
the chart. `HELP` lists commands, `QUIT` exits. The tabs (World Map / Equity Move / …, 1D / 5D / …,
All News / Equities / …) are clickable. The menu bar entries are labels only.

## Notes

- Kronos on a 4-core CPU takes roughly 7 to 10 minutes per run of 100 paths, so the paths on screen start from
  a candle one or two bars back (the legend shows the start time). With a GPU it takes seconds.
  The paths are samples from a model, not advice.
- Delayed data: Yahoo index and stock quotes can lag the exchange by up to 15 minutes.
- Fincept Terminal (the ready-made desktop terminal from the same guide) is a separate download:
  https://github.com/Fincept-Corporation/FinceptTerminal/releases
- `vendor/Kronos` is a copy of the Kronos model code (MIT licence, commit in `vendor/Kronos/COMMIT`).
- `data/countries.geojson` is Natural Earth 1:110m (public domain).
