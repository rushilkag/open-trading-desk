# Fund Floor

A pixel-art office you walk around that runs a $1,000,000 paper fund. Three rooms of little people research real stocks, argue at the whiteboard and trade a paper book. You are the owner: read their screens, pick each room's strategy, and hit the desks that lose money. Three strikes and that desk gets a new hire.

![A session on the floor: trades print, a losing desk gets three strikes and is replaced](ref/floor.gif)

**Paper only.** There is no broker, no exchange key and no order routing anywhere in this folder. A "fill" is a line in a list.

## Run it

```bash
./run.sh
```

Then open http://127.0.0.1:8060. The first start installs five Python packages. No account or key is needed.

There are two views of the same floor: the 2D pixel-art view at `/`, and a first-person 3D view at `/static/3d/index.html` (built separately in `static/3d/`; `coord/game.md` says how far along it is).

| Setting | Does |
|---|---|
| `PORT=8061` | Serve on another port. Default 8060 |
| `PACE=0.5` | Make the floor twice as fast. Default 1.0 |
| `FRESH=1` | Ignore the saved book and start again at $1,000,000 |
| `DATA_DIR=/some/folder` | Where `book.json` and `backtests.json` are kept. Default `./data` |
| `NO_CLAUDE=1` | Never call the Claude API, even if a key is set |
| `NO_BACKTEST=1` | Never start a backtest run. Saved results are still shown |

For example, a second floor that cannot touch your saved fund: `NO_CLAUDE=1 PORT=8061 DATA_DIR=/tmp/floor-test ./run.sh`

## Controls

| Key | Does |
|---|---|
| WASD or arrows | Walk. You cannot walk through desks |
| E | Open the screen of the person in the yellow brackets |
| F, or click a person | Hit them |
| Esc | Close the screen |
| H | Hide the side panels so the floor fills the window |
| M | Sound on or off |

A blinking red square over someone's head means they are underperforming: their own score is negative, or their room is losing money and they are a trader or the MD.

- Hit one of those and it is a **strike**. They flinch, own it and go back to their desk.
- The **third strike** fires them. They walk out of the door and a new hire walks in and takes the desk. The new hire inherits the same book and cannot be struck for their first 90 seconds.
- Hit someone whose numbers are fine and they push back. No strike.

Firing changes who sits at the desk and nothing else. Positions, cash and P&L are untouched.

![The floor with the paper book and floor chatter beside it](ref/floor.jpg)

## The floor

| Room | Style | Stocks |
|---|---|---|
| Tech | momentum | AAPL MSFT NVDA GOOGL META AMD |
| Oil & Gas | trend | XOM CVX COP SLB EOG OXY |
| Banks | value | JPM BAC GS MS WFC C |

Each room runs one strategy at a time (see [Strategies](#strategies)). The style only tilts position sizes under the default strategy.

Each room has five people:

| Shirt | Role | Job | Score |
|---|---|---|---|
| Blue | Tape researcher | Works out the number the room's strategy runs on (a trend score, a momentum rank, the gap to an average) | How the room's calls did on the last day, in basis points |
| Green | Book researcher | Valuation and growth under the default strategy. Volatility and drawdown under all of them | Same |
| Orange | Long trader | Paper buys toward the room's targets | P&L of the long positions |
| Red | Short trader | Paper shorts toward the room's targets | P&L of the short positions |
| White, red tie | Managing Director | Posts the strategy's call on each stock and owns the room | Room P&L |

Each room loops through: research the six names one at a time, go through each at the whiteboard, the MD posts LONG, SHORT or WATCH (no position), then the traders run to the pit and rebalance the paper book. Each fill prints beside the pit. After that they take a break until fresh prices arrive. What people are doing, what is on their screens and what they say all come from the room's active strategy.

Around the floor:

- The header shows fund value, P&L and a line of fund value since the book was opened.
- The ticker tape shows the last close and day move of all 18 stocks and the S&P 500 ETF.
- **Paper book** lists every room's positions and the latest fills. **Desks** lists all 15 people with their score and strikes, underperformers first.

## Strategies

A strategy looks at prices up to a close and says what share of the room each stock should be. All five live in `strategies.py` behind one interface, and the live floor and the backtests call the same code.

| Id | Name | Rules |
|---|---|---|
| `house` | House rules (default) | The floor's original rules. A trend score (12-1 momentum, 50- and 200-day averages, 3 months against the S&P 500) and a value score (P/E against the room, revenue growth, RSI) are mixed 55/45 and cut back for volatility. +0.22 or more is LONG, -0.22 or less is SHORT. Size is 4% plus 2.5% per conviction point, tilted by the room's style |
| `momentum` | 6-1 momentum | At each month-end, rank the six stocks by their 6-month return, leaving out the latest month. Hold the top two at 18% each until the next ranking. No shorts |
| `trend` | 200-day trend | Every day, hold each stock at 15% while its close is above its 200-day average. Below it, hold cash |
| `reversion` | 10-day reversal | Every day, rank the six stocks by their 10-day return. Hold the two weakest at 18% each, betting on a bounce. No shorts |
| `equal` | Equal-weight hold | Hold all six at 15% each and only trade to keep them even. The plain comparison for the others |

**Picking one.** The 3D view has a strategy board in each room for this. The 2D view shows the result but has no picker. From a terminal:

```bash
curl -X POST http://127.0.0.1:8060/api/strategy -H 'content-type: application/json' -d '{"room": "tech", "strategy": "trend"}'
```

- Room ids are `tech`, `energy` and `banks`. An unknown room or strategy id is rejected with a 404.
- The change starts on the room's next pass: at once if the room is on a break, otherwise when the current pass ends. Until then `/api/state` shows it as `next_strategy`.
- The choice is saved in `book.json` with the book, so it survives a restart. A `book.json` from before strategies existed loads with every room on the default.
- Switching does not reset anything. The next pass simply trades the same book toward the new targets.

**Where the settings came from.** Three strategies have a setting or two (how many months, which average, shorts or not). Each was chosen once, on 2006 to 2018 only, from a short list in the strategy's `grid`, by Sharpe ratio after costs. `python backtest.py --select` prints the whole list. Every version with a short side did worse on 2006 to 2018, so none of the chosen ones short. 6 months beat 12 months by 0.52 to 0.51, which is noise, not a finding.

Claude never picks a trade, a price or a weight. With a key set it rewords what people say, and that is all.

## Backtests

`backtest.py` runs every strategy over past prices, using the same strategy code and the same paper book as the live floor.

```bash
.venv/bin/python backtest.py            # about 30 seconds, needs the network once for Yahoo prices
.venv/bin/python backtest.py --select   # also prints how each candidate setting did on 2006 to 2018
```

The server does this for you. On start it looks for `backtests.json` in `DATA_DIR`. If the file is missing, more than a week old, or was made by different strategy code, the server starts `backtest.py` as a separate low-priority process and carries on. `/api/state` only ever reads the finished file from memory, so a run never slows the floor. Each room's `backtest` in `/api/state` is the result for its active strategy.

### What is assumed

- **Two periods.** Settings were chosen on 2006 to 2018. Results are reported on 2019-01-02 onward, which had no say in any choice.
- **No hindsight.** On each day the strategy sees closes up to that day only, trades at that day's close and is valued at the next day's close, as on the live floor. A test changes the future and checks that nothing in the past moves.
- **Costs.** Every trade pays 5 basis points of its value (half the spread plus slippage on large US stocks, no commission). Shorts pay 0.5% a year on their value. Cash earns nothing. These are estimates, not measurements.
- **Comparisons.** SPY, and the room's own six stocks held in equal amounts, 100% invested and rebalanced daily. Neither pays costs. Prices are Yahoo's adjusted closes, so dividends are in all three.
- **Same limits as live.** 18% of the room in one stock, 90% in total, whole shares, no trade under $400, and a buy cannot spend more cash than the room has.

### Results, 2019-01-02 to 2026-12-31

Run on 2026-12-31. The last day was still trading, so the figures move slightly from run to run.

All three rooms together, $1,000,000 split three ways:

| Strategy | Return | SPY | Same stocks, equal weight | Worst drop | Sharpe | Trades | If traded one day late |
|---|---|---|---|---|---|---|---|
| House rules (price-only) | +25.6% | +223.5% | +560.5% | -12.5% | 0.42 | 12,726 | +29.2% |
| 6-1 momentum | +140.2% | +223.5% | +560.5% | -18.2% | 1.11 | 8,433 | +138.3% |
| 200-day trend | +229.8% | +223.5% | +560.5% | -15.9% | 1.19 | 15,014 | +262.3% |
| 10-day reversal | +102.0% | +223.5% | +560.5% | -18.2% | 0.91 | 11,475 | +93.2% |
| Equal-weight hold | +448.4% | +223.5% | +560.5% | -38.5% | 1.02 | 21,820 | +448.4% |

For scale: SPY's own worst drop in the period was -33.7% and its Sharpe ratio 0.86. The equal-weight comparison's were -41.6% and 1.03.

By room (return, then worst drop):

| Strategy | Tech | Oil & Gas | Banks |
|---|---|---|---|
| House rules (price-only) | +95.1%, -16.2% | -22.0%, -31.5% | +3.8%, -18.8% |
| 6-1 momentum | +292.6%, -20.7% | +49.2%, -31.5% | +78.8%, -20.1% |
| 200-day trend | +489.6%, -27.2% | +82.0%, -38.4% | +117.9%, -22.3% |
| 10-day reversal | +185.7%, -26.7% | +71.0%, -33.5% | +49.2%, -21.2% |
| Equal-weight hold | +987.7%, -46.5% | +136.3%, -63.2% | +221.1%, -44.6% |
| *Same stocks, equal weight, no costs* | *+1,278.4%* | *+148.3%* | *+254.8%* |
| *SPY* | *+223.5%* | *+223.5%* | *+223.5%* |

### How to read that

- **Nothing here beat simply holding the same stocks.** Every strategy, in every room, returned less than the equal-weight comparison. What the trend and momentum rules bought was a smaller worst drop, paid for with a lot of the gain.
- **Only one strategy beat SPY, barely, and only because of Tech.** 200-day trend returned +229.8% against +223.5%. In Oil & Gas and Banks every strategy lost to SPY.
- **The default lost badly.** In its price-only form the house rules returned +25.6% against +223.5% for SPY, and lost money in Oil & Gas.
- **The 18 stocks were picked by hand in 2026, knowing how they had done.** Tech holds NVDA, AAPL and META. Anything that owns those names over this period looks clever. This flatters every number above, the comparisons included, and no backtest of this list can remove it.
- **The default cannot be fully backtested.** Its value score uses P/E and revenue growth from Yahoo, and Yahoo only gives today's values. Using today's figures on past dates would be hindsight, so the backtest leaves them out and tests the rest. The live default is therefore not the strategy in the table.
- **Trades counts every paper fill.** Most are small daily trims that bring a holding back to its target size, which is why even "hold" shows thousands.
- Eight years and 18 stocks is a small sample. Past results are not a forecast.

Every backtest in `/api/state` carries a `note` saying these things in plain words, next to the numbers.

## How the paper book works

- The fund starts at $1,000,000, split evenly across the three rooms.
- The room's strategy gives a target weight for each stock: positive is long, negative is short, zero is no position.
- **The limits apply to every strategy.** One name is capped at 18% of the room and the room's total exposure at 90%. The paper book applies them itself, so a strategy cannot get round them.
- Trades under $400 are skipped, a buy cannot spend more cash than the room has, and a room cannot trade a stock another room holds.
- **No hindsight.** Calls are made using prices up to the previous close and filled at that close. Trade sizes are worked out from that same close. Positions are then valued at the latest close. So the P&L you see is what yesterday's decisions earned today, and no call ever sees the move it is scored on.
- The live floor charges no trading costs and no borrow fees, and trades whole shares only. The backtests do charge costs.
- **The book is saved.** Positions, fills, the fund-value line, and each desk's name and strikes are written to `data/book.json` after every change and loaded on the next start, so the fund keeps its track record. `FRESH=1 ./run.sh` starts again at $1,000,000. The `data/` folder is in `.gitignore`.

The book's rules are in `fund.py`, the strategies in `strategies.py` and the backtests in `backtest.py`. The default strategy's scoring is in `research.py`. Prices and company figures come from Yahoo Finance through `yfinance`.

## Optional: let Claude write the talk

By default people say fixed, rule-based sentences ("rules desk" in the header). With an Anthropic API key, Claude rewrites what they say in character:

```bash
cp .env.example .env     # then paste your key into .env
./run.sh
```

- Claude writes speech only. Prices, scores, weights, fills, strikes and backtests are computed the same way with or without it. It never chooses a strategy or a trade.
- `NO_CLAUDE=1` turns it off even when a key is set.
- The key stays on the server and is never sent to the browser. `.env` is in `.gitignore`.
- Lines are cached, so the same finding is not sent twice. Each new line is one small API call, which costs money on your account.
- If the key is missing or a call fails, the rule-based sentence is used.

## Tests

```bash
.venv/bin/pip install pytest      # once
.venv/bin/python -m pytest tests
```

45 tests, no network, and nothing is written to `data/`. Each file also runs on its own without pytest, for example `.venv/bin/python tests/test_fund.py`.

| File | Covers |
|---|---|
| `tests/test_fund.py` | The paper book, saving it, the limits on any weights, and trade sizes that ignore later prices |
| `tests/test_strategies.py` | Known answers for each rule, limits, no hindsight in what a strategy sees, monthly momentum, and that what the desks say matches the trade |
| `tests/test_backtest.py` | No hindsight (a different future changes nothing in the past), trading and borrow costs, limits on every day, choosing settings without the later period, the saved report's shape |
| `tests/test_app.py` | Hits, strikes, firing, picking and switching strategies, loading an old save file, `DATA_DIR`, backtests in `/api/state` |
| `tests/test_agents.py` | The desk talk against a local stub, and `NO_CLAUDE=1` |

## Limits

- Not financial advice, and not a trading system. The rules are simple, and the backtests above show most of them losing to an index fund.
- Paper fills happen at a close that has already passed. A real order could not get that price.
- The live floor has no trading costs, so its P&L is a little kinder than the backtests.
- Prices are daily closes, so the book changes at most once a day.
- Company figures are whatever Yahoo reports, and can be stale or missing.
- The clip above was recorded with `PACE=0.6`, which makes the floor move faster than the default.

`PACE=0.5 ./run.sh` makes the floor twice as fast.
