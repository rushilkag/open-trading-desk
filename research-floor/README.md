# Research Floor

A pixel-art office where little analysts research real stocks, room by room, and post a thesis for each one.

![The floor](ref/floor.png)

## Run it

```bash
./run.sh
```

Then open http://127.0.0.1:8060. The first start installs five Python packages. No account or key is needed.

## What happens

Six rooms, one per sector: Tech, Oil & Gas, Banks, Healthcare, Consumer, Industrials. Each room covers 6 stocks and has 4 people:

| Shirt | Role | Looks at |
|---|---|---|
| Blue | Trend analyst | 12-month momentum, 50- and 200-day averages, strength against the S&P 500 and the room |
| Green | Value analyst | P/E against the room, revenue growth, RSI, distance from the 52-week high |
| Orange | Risk analyst | Volatility, beta, worst drop in the last year |
| White, red tie | Room lead | Weighs the three notes into LONG, SHORT or WATCH, with a conviction from 1 to 5 |

For each stock the analysts work at their desks, say what they found, walk to the whiteboard to debate, and the lead posts the call. After all 6 they take a coffee break until fresh prices arrive (every 15 minutes), then start again.

- Click a room to see its theses. Click a card for the points for and against, and what would prove it wrong.
- Hover a person to see what they are doing.
- The strip along the bottom of each room shows the latest call per stock: green long, red short, yellow no call.

## Where the numbers come from

Prices and company figures come from Yahoo Finance through `yfinance`. Every sentence an analyst says is the output of a function in `research.py` (`trend_note`, `value_note`, `risk_note`, `thesis`). The scoring is a fixed set of rules, not a language model, so the same data always gives the same call.

To change the rooms or stocks, edit `ROOMS` at the top of `research.py`. `PACE=0.5 ./run.sh` makes the office twice as fast.

## Limits

- Research only. Nothing here places an order, and it is not financial advice.
- The rules are simple and have not been backtested. Treat a call as a starting point for your own reading, not a signal.
- Prices are daily closes, so calls change at most once a day.
- Company figures are whatever Yahoo reports, and can be stale or missing.
