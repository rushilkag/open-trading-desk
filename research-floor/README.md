# Fund Floor

A walkable pixel-art office that runs a $1,000,000 paper fund. Three rooms of little people research real stocks, trade a paper book, and you are the owner who walks the floor.

![The floor](ref/floor.png)

**Paper only.** There is no broker, no exchange key and no order routing anywhere in this folder. A "fill" is a line in a list in memory.

## Run it

```bash
./run.sh
```

Then open http://127.0.0.1:8060. The first start installs five Python packages. No account or key is needed.

## Controls

| Key | Does |
|---|---|
| WASD or arrows | Walk. You cannot walk through desks |
| E | Open the screen of the nearest person |
| F, or click a person | Hit them |
| Esc | Close the screen |

A blinking red square over someone's head means they are underperforming: their own score is negative, or their room is losing money and they are a trader or the MD. Hit one of those and they are shamed, flinch and go back to their desk. Hit someone whose numbers are fine and they push back.

## The floor

| Room | Style | Stocks |
|---|---|---|
| Tech | momentum | AAPL MSFT NVDA GOOGL META AMD |
| Oil & Gas | trend | XOM CVX COP SLB EOG OXY |
| Banks | value | JPM BAC GS MS WFC C |

Each room has five people:

| Shirt | Role | Job | Score |
|---|---|---|---|
| Blue | Tape researcher | Momentum, moving averages, strength against the S&P 500 | How the room's calls did on the last day, in basis points |
| Green | Book researcher | Valuation, growth, volatility, drawdown | Same |
| Orange | Long trader | Paper buys toward the room's targets | P&L of the long positions |
| Red | Short trader | Paper shorts toward the room's targets | P&L of the short positions |
| White, red tie | Managing Director | Makes the call on each stock and owns the room | Room P&L |

Each room loops through: research the six names one at a time, debate each at the whiteboard, the MD posts LONG, SHORT or WATCH with a conviction from 1 to 5, then the traders walk to the pit and rebalance the paper book. After that they take a break until fresh prices arrive.

## How the paper book works

- The fund starts at $1,000,000, split evenly across the three rooms.
- A call becomes a target weight of 4% plus 2.5% per conviction point, tilted by the room's style. WATCH is 0. A room's total exposure is capped at 90% of its NAV and one name at 18%.
- Trades under $400 are skipped, a buy cannot spend more cash than the room has, and a room cannot trade a stock another room holds.
- **No hindsight.** Calls are made using prices up to the previous close and filled at that close. Positions are then valued at the latest close. So the P&L you see is what yesterday's decisions earned today, and no call ever sees the move it is scored on.
- There are no trading costs, no borrow fees on shorts, and whole shares only.
- The book lives in memory. Restarting the app starts again at $1,000,000.

The rules are in `fund.py`. The scoring of each stock is in `research.py` and uses Yahoo Finance data through `yfinance`.

## Optional: let Claude write the talk

By default people say fixed, rule-based sentences ("rules desk" in the header). With an Anthropic API key, Claude rewrites what they say in character:

```bash
cp .env.example .env     # then paste your key into .env
./run.sh
```

- Claude writes speech only. Prices, scores, weights and fills are computed the same way with or without it.
- The key stays on the server and is never sent to the browser. `.env` is in `.gitignore`.
- Lines are cached, so the same finding is not sent twice. Each new line is one small API call, which costs money on your account.
- If the key is missing or a call fails, the rule-based sentence is used.

## Tests

```bash
python -m pytest tests
```

The tests use no network. `tests/test_fund.py` covers the paper book and `tests/test_agents.py` runs the desk talk against a local stub.

## Limits

- Not financial advice, and not a trading system. The rules are simple and have not been backtested.
- Prices are daily closes, so the book changes at most once a day.
- Company figures are whatever Yahoo reports, and can be stale or missing.

`PACE=0.5 ./run.sh` makes the floor twice as fast.
