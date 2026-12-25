<h1 align="center">open-trading-desk</h1>

<p align="center">
  Four paid trading tools, rebuilt on open-source software and run on your own machine.<br>
  <b>Paper trading and research only. No exchange keys. No orders.</b>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/license-MIT-blue" alt="MIT license">
  <img src="https://img.shields.io/badge/mode-paper%20only-brightgreen" alt="paper only">
  <img src="https://img.shields.io/badge/exchange%20keys-none-lightgrey" alt="no keys">
  <img src="https://img.shields.io/badge/python-3.10%20%7C%203.12-informational" alt="python">
</p>

<p align="center"><img src="tradingview/ref/round3.png" alt="Three indicators and a signal log on live BTC/USDT" width="900"></p>

---

## What's inside

| Folder | Stands in for | Built on | What it does |
|---|---|---|---|
| [`bloomberg-terminal/`](bloomberg-terminal) | a market data terminal | [OpenBB](https://github.com/OpenBB-finance/OpenBB), [Kronos](https://github.com/shiyu-coder/Kronos), [Textual](https://github.com/Textualize/textual) | One screen of live stocks, indexes, crypto, FX, rates and news, plus a 100-path price forecast chart |
| [`tradingview/`](tradingview) | premium chart indicators | [lightweight-charts](https://github.com/tradingview/lightweight-charts), [smart-money-concepts](https://github.com/joshyattridge/smart-money-concepts) | Trend band, liquidity map and volume-profile "hologram" on live BTC/USDT, with an alert when all three agree |
| [`3commas-bots/`](3commas-bots) | hosted trading bots | [freqtrade](https://github.com/freqtrade/freqtrade), [hummingbot](https://github.com/hummingbot/hummingbot) | A DCA bot in dry-run and a market maker on a paper connector, with one evening summary |
| [`trade-ideas/`](trade-ideas) | an AI stock scanner | [qlib](https://github.com/microsoft/qlib), [RD-Agent](https://github.com/microsoft/RD-Agent) | A daily S&P 500 scan: top 10 long and short ideas with the 3 features behind each |

Each folder has its own README with setup steps and the details behind every number.

<p align="center"><img src="bloomberg-terminal/ref/round3.png" alt="Terminal dashboard" width="900"></p>

