# 3 premium-style indicators on live BTC/USDT, as a local web app

Charts: [TradingView Lightweight Charts](https://github.com/tradingview/lightweight-charts) (bundled in `static/`).
Structure: [smart-money-concepts](https://github.com/joshyattridge/smart-money-concepts).
Data: ccxt, public candles, no API key.

**Signals only. This app never places an order and has no exchange keys.**

```bash
./run.sh
```

Then open http://127.0.0.1:8050. The first start installs the Python packages (Python 3.10+).

![screenshot](ref/round3.png)

## The 4 windows

| Window | Rule | Function |
|---|---|---|
| Waves, 1h | Trailing band at 2.3 x ATR 14. A close above it flips long, a close below flips short. A flip opens a trade at that close with 3 targets, 2 ATR apart. Target hits are marked. A trade ends at the next flip. | `signals.waves()` |
| Liquidity map, 5m | `smc.swing_highs_lows(swing_length=5)`. Each swing high and low is a pool until price trades through it (a sweep). Brighter = bigger volume on the swing candle. A close back inside within 2 candles of the sweep is a reversal signal; stop at the sweep's extreme, targets at the nearest live pools on the other side. | `signals.liquidity()` |
| Hologram, 1d | 8 volume profiles over the last 10, 20 ... 80 days, drawn as see-through blocks, magenta at the lows to blue at the highs. Trend from the last 2 swing highs and lows: both higher = up, both lower = down, otherwise range. | `signals.hologram()` |
| Signal log | Time, source, side, entry, stop, targets, status. Purple rows are the moments all 3 agreed, with the candle that put each indicator on that side. | `signals.agreement()` |

Every number on the page is computed in `signals.py`; `static/app.js` only draws. The settings are
the constants at the top of `signals.py`.

**Alert.** When all 3 agree on a side, a banner appears and the 3 candles are marked "3/3" on the
charts. Click "Turn on alerts" for a beep and a browser notification as well. The Hologram has no
side while its trend is "range", so there is no agreement then.

## Closed candles only

The forming candle is drawn, but `signals.build_state()` removes it before anything is calculated.
A swing needs 5 later candles, so each swing is recorded at the moment it is confirmed and never
changed afterwards.

```bash
.venv/bin/python tests/test_no_repaint.py          # saved snapshot
.venv/bin/python tests/test_no_repaint.py --live   # candles downloaded now
```

Test 1 feeds the same history with three different forming candles (+5% spike, -5% crash, flat) and
checks that every signal is identical. Test 2 cuts the history off at 12 earlier moments and checks
that every signal that existed then is unchanged now. Both pass.

## Things to know

- **Exchange.** Binance is tried first. Where Binance is blocked (it answers HTTP 451 in some
  countries), OKX is used, then Gate. The header shows which one is live. Change with
  `EXCHANGES=binance,okx ./run.sh`; another pair with `SYMBOL=ETH/USDT`.
- **Updates** come every 10 seconds by polling, not by a streaming connection.
- **Liquidity side** is the side of the latest reversal signal and stays until the next one.
- **History**: 1,500 x 5m, 1,000 x 1h and 500 x 1d candles. Liquidity signals start 300 candles in,
  because each swing check looks at the 300 candles before it.
- `ref/` holds the screenshot of each of the 3 fix rounds.
