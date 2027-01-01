# Fund Floor

A pixel-art office you walk around that runs a $1,000,000 paper fund. Three rooms of little people research real stocks, argue at the whiteboard and trade a paper book. You are the owner: read their screens, pick each room's strategy, and hit the desks that lose money. Three strikes and that desk gets a new hire.

Behind the office, the fund keeps score of itself: every call is written down and scored later, a risk officer can shrink any trade, the book pays the costs the backtests assume, and an idea lab tests new rules and kills most of them. `/report` puts all of it on one page.

![A session on the floor: trades print, a losing desk gets three strikes and is replaced](ref/floor.gif)

**Paper only.** There is no broker, no exchange key and no order routing anywhere in this folder. A "fill" is a line in a list.

## Run it

```bash
./run.sh
```

Then open http://127.0.0.1:8060. The first start installs six Python packages. No account or key is needed. `run.sh` installs only when there is no `.venv` yet, so if yours was made before a package was added (the news feed needs `feedparser`), run `.venv/bin/pip install -r requirements.txt` once.

There are two views of the same floor. The home page `/` opens the first-person 3D view (`/static/3d/index.html`, built separately in `static/3d/`; `coord/game.md` says how far along it is). The 2D pixel-art view is at `/2d`, and each view has a link to the other.

| Setting | Does |
|---|---|
| `PORT=8061` | Serve on another port. Default 8060 |
| `PACE=0.5` | Make the floor twice as fast. Default 1.0 |
| `FRESH=1` | Ignore the saved book and start again at $1,000,000, with new scorecards and new paper sleeves. The old `scorecards.json` and `incubator.json` are moved aside, never deleted. The lab's list of tested ideas is kept |
| `DATA_DIR=/some/folder` | Where every saved file is kept (`book.json`, `backtests.json`, `scorecards.json`, `lab.json`, `incubator.json`). Default `./data` |
| `NO_CLAUDE=1` | Never call the Claude API, even if a key is set |
| `NO_BACKTEST=1` | Never start a backtest run. Saved results are still shown |
| `NO_NEWS=1` | Never fetch headlines, earnings dates or macro prices |
| `CLAUDE_MODEL=claude-sonnet-5-6` | Use a bigger Claude model. Default `claude-haiku-5-5`, the cheapest |
| `CLAUDE_DAILY_CAP=1.00` | Dollars of Claude calls allowed per day. Default 1.00. `none` removes the cap |
| `NO_LAB=1` | Never test a new idea. Survivors already saved can still be picked |
| `LAB_DAILY_TRIALS=12` | Ideas the lab may test in a day. Default 12. Every idea tested raises the bar for the next one |
| `LAB_EVERY_S=300` | Seconds from the start of one idea's test to the next. Default 300 |
| `NO_QUOTES=1` | No live marks: the book is valued at daily closes only |
| `QUOTE_REFRESH_S=30` | Seconds between live marks while the US market is open. Default 30, least 5 |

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
- The change starts on the first pass that decides on the newest close you could have seen when you picked, and never on an earlier one. You pick after looking at today's prices, and the floor fills at the prior close, so a pick that started at once would trade at yesterday's close knowing today's move. In practice it starts with the first pass after the next market day's prices arrive. Until then `/api/state` shows it as `next_strategy`, with the date in `next_strategy_from`.
- The choice is saved in `book.json` with the book, so it survives a restart. A `book.json` from before strategies existed loads with every room on the default.
- Switching does not reset anything. The next pass simply trades the same book toward the new targets.

**Where the settings came from.** Three strategies have a setting or two (how many months, which average, shorts or not). Each was chosen once, on 2006 to 2018 only, from a short list in the strategy's `grid`, by Sharpe ratio after costs. `python backtest.py --select` prints the whole list. Every version with a short side did worse on 2006 to 2018, so none of the live ones short.

The settings were chosen before the risk officer was added, and the list is now scored with the officer on. It still picks 6-month momentum (0.62 against 0.53 for 12 months) and the 200-day trend (0.86 against 0.84 for 50 days, which is noise, not a finding). For the reversal it now scores 3 days at 0.06 and the floor's 10 days at 0.03 to 0.05. Every reversal number there is next to zero, so the floor's 10 days was kept: switching on a gap that small would be tuning to noise. The backtest's own `note` says a different setting scored best.

**Ideas from the lab.** A rule that survives the [idea lab](#the-idea-lab) becomes a sixth, seventh, ... strategy with an id like `lab-1ccf92a3`. It is picked the same way. A room's menu lists the built-in five and then at most the three newest survivors, plus the one the room is running if that is older. The numbers beside a lab idea are its record on 2019 onward for all three rooms together, from the lab, and not a per-room backtest.

Claude never picks a trade, a price or a weight. With a key set it writes what people say, may choose a terminal lookup and may propose a rule for the idea lab. Code decides everything else, including whether a proposed rule survives.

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
- **The risk officer is on**, because the live floor runs with it (see [The risk officer](#the-risk-officer)). Every result also carries the same run without it.

### Results, 2019-01-02 to 2026-12-30

Run on 2026-12-31, with the risk officer on. "Without the risk officer" is the same run with it switched off.

The newest market date of a download is dropped, since it may be a day still in progress, so the tables end one market day before the run. A result that exactly ties a comparison is worded "matched", not "beat".

All three rooms together, $1,000,000 split three ways:

| Strategy | Return | Without the risk officer | SPY | Same stocks, equal weight | Worst drop | Sharpe | Trades | If traded one day late |
|---|---|---|---|---|---|---|---|---|
| House rules (price-only) | +10.2% | +25.6% | +227.9% | +569.6% | -12.4% | 0.23 | 12,660 | +19.7% |
| 6-1 momentum | +109.9% | +141.2% | +227.9% | +569.6% | -14.4% | 1.13 | 7,876 | +117.1% |
| 200-day trend | +142.7% | +231.8% | +227.9% | +569.6% | -10.7% | 1.15 | 14,109 | +172.7% |
| 10-day reversal | +80.5% | +102.7% | +227.9% | +569.6% | -13.1% | 0.95 | 11,108 | +80.1% |
| Equal-weight hold | +159.6% | +455.0% | +227.9% | +569.6% | -16.8% | 1.05 | 18,052 | +184.7% |

For scale: SPY's own worst drop in the period was -33.7% and its Sharpe ratio 0.87. The equal-weight comparison's were -41.6% and 1.04. Without the risk officer the five worst drops were -12.5%, -18.2%, -15.9%, -18.2%, -38.5%, and the five Sharpe ratios 0.42, 1.12, 1.20, 0.91, 1.03.

By room (return, then worst drop):

| Strategy | Tech | Oil & Gas | Banks |
|---|---|---|---|
| House rules (price-only) | +49.3%, -16.9% | -16.8%, -29.1% | -2.0%, -18.1% |
| 6-1 momentum | +242.8%, -16.9% | +34.6%, -21.6% | +52.2%, -14.5% |
| 200-day trend | +348.9%, -16.4% | +39.5%, -26.8% | +39.7%, -21.5% |
| 10-day reversal | +158.7%, -19.6% | +42.4%, -21.2% | +40.5%, -20.2% |
| Equal-weight hold | +363.5%, -21.5% | +39.8%, -29.9% | +75.6%, -24.3% |
| *Same stocks, equal weight, no costs* | *+1,301.1%* | *+148.6%* | *+259.1%* |
| *SPY* | *+227.9%* | *+227.9%* | *+227.9%* |

**These numbers are not stable to the last digit, and some are not stable to the first.** Four runs on one afternoon, same code (from before the brake looked back only a year), gave two answers: 200-day trend returned +123.9% in two runs and +129.2% in the other two (Tech alone: +292.0% or +307.9%). The reversal moved between +70.0% and +70.5%, equal-weight hold between +109.3% and +108.7%, the house rules between +8.1% and +7.1%. The runs without the risk officer agreed to the cent every time. The cause was found by adding noise of one part in a million to the same prices, which reproduces the jump exactly: Yahoo's adjusted closes differ by that much from one download to the next, and the drawdown brake is a line. A room that is 9.9999% below its peak trades at full size and one at 10.0001% trades at half, and everything after that day differs. Read the risk-officer column as "about this much", not as a measurement.

### How to read that

- **Nothing here beat simply holding the same stocks.** Every strategy, in every room, returned less than the equal-weight comparison.
- **With the risk officer on, no strategy beat SPY for the fund as a whole.** The best, equal-weight hold, returned +159.6% against +227.9%. Single rooms that beat SPY: 6-1 momentum, 200-day trend, Equal-weight hold in Tech. Nothing did in Oil & Gas or Banks.
- **The risk officer cost return in every strategy.** It took 200-day trend from +231.8% to +142.7% and equal-weight hold from +455.0% to +159.6%. What it bought was a smaller worst drop every time (-38.5% became -16.8% for equal-weight hold, -15.9% became -10.7% for the trend). Measured by Sharpe ratio it is close to even: better in 3 of 5 strategies. There is no setting that turns it off: the live floor always runs with it.
- **The drawdown brake was changed once, after these years had been seen.** It first measured a room against its highest value ever, and a room cut in half could stay cut for years. It now looks back one year. The change was adopted on 2006 to 2018 alone, under a rule set before that run (average Sharpe ratio of the five strategies no worse: it went from 0.53 to 0.62). But the problem was noticed in the 2019 to 2026 results, so those years are not a clean test of it. Before the change they read: house +8.1%, momentum +97.2%, trend +129.4%, reversal +70.8%, equal-weight hold +109.6%.
- **The default lost badly.** In its price-only form the house rules returned +10.2% against +227.9% for SPY, and lost money in Oil & Gas and Banks.
- **The 18 stocks were picked by hand in 2026, knowing how they had done.** Tech holds NVDA, AAPL and META. Anything that owns those names over this period looks clever. This flatters every number above, the comparisons included, and no backtest of this list can remove it.
- **The default cannot be fully backtested.** Its value score uses P/E and revenue growth from Yahoo, and Yahoo only gives today's values. Using today's figures on past dates would be hindsight, so the backtest leaves them out and tests the rest. The live default is therefore not the strategy in the table.
- **Trades counts every paper fill.** Most are small daily trims that bring a holding back to its target size, which is why even "hold" shows thousands. The idea lab's `trades` check does not count trims (see [The idea lab](#the-idea-lab)).
- Eight years and 18 stocks is a small sample. Past results are not a forecast.

Every backtest in `/api/state` carries a `note` saying these things in plain words, next to the numbers.

## How the paper book works

- The fund starts at $1,000,000, split evenly across the three rooms.
- The room's strategy gives a target weight for each stock: positive is long, negative is short, zero is no position.
- **The limits apply to every strategy.** One name is capped at 18% of the room and the room's total exposure at 90%. The paper book applies them itself, so a strategy cannot get round them.
- Trades under $400 are skipped, a buy cannot spend more cash than the room has, and a room cannot trade a stock another room holds.
- **No hindsight.** Calls are made using prices up to the previous close and filled at that close. Trade sizes are worked out from that same close. Positions are then valued at the latest close. So the P&L you see is what yesterday's decisions earned today, and no call ever sees the move it is scored on. The cut is made by date: the newest market date is taken off every stock, so a stock whose newest row arrived late or early is cut at the same day as the rest.
- **Company figures are dated.** Yahoo only gives today's P/E, growth and margins, and a P/E has today's price in it. Each fetch is kept with the first close allowed to read it: the same day if it was fetched before 13:00 New York time (the earliest the market ever closes), otherwise the next day. A decision reads only figures fetched before its close. So on the first day after a start with no saved figures the default strategy decides on prices alone. The dated figures are kept in `data/figures.json`.
- **Splits and dividends.** Prices are Yahoo's adjusted closes, so a split or a dividend changes every earlier close. When a finished close differs between two downloads by more than one basis point, the shares held, the sleeves and the calls still waiting for a score are put in the new prices and the feed says so. The fund is worth what it was, and a dividend arrives as a few more shares. A change under one basis point is not noticed, and neither is one that happened while a book saved by an older version was not running.
- The live floor pays the same costs the backtests assume (see [Costs](#costs)) and trades whole shares only.
- **The book is saved.** Positions, fills, costs paid, the fund-value line, and each desk's name and strikes are written to `data/book.json` after every change and loaded on the next start, so the fund keeps its track record. `FRESH=1 ./run.sh` starts again at $1,000,000. A `book.json` that is there but cannot be read is moved aside as `book.json.unreadable-<time>` at start-up and never written over. The `data/` folder is in `.gitignore`.

The book's rules are in `fund.py`, the strategies in `strategies.py` and the backtests in `backtest.py`. The default strategy's scoring is in `research.py`. Prices and company figures come from Yahoo Finance through `yfinance`.

What one pass of a room does, in this order:

1. The room pays for the nights its shorts were borrowed since its last decision.
2. The room is valued at the decision close, and its highest such value of the past year is its peak.
3. The strategy sets its targets from prices up to that close. The risk officer may shrink them.
4. The calls are written in the scorecards.
5. The people talk. Nothing they say can change step 3.
6. The traders fill the book to the targets at the decision close and the room pays the trading cost.

## Costs

The live floor charges what the backtests charge, from the same two numbers in `backtest.py`.

| Cost | How much | When |
|---|---|---|
| Trading | 5 basis points of each fill's value (`COST_BPS`) | Once, when the fill is made. Each fill in the blotter carries its own `cost` |
| Short borrow | 0.5% a year of the value of the shorts (`BORROW_PCT`) | Once per decision date, for the calendar days since the room last paid |

- Costs come out of the room's cash, so they are in its value and its P&L.
- The MD's P&L screen shows **Costs paid**, split into trading costs and short borrow. `/api/state` has them per room and for the fund.
- A book saved before costs existed loads with nothing paid. Its first pass only starts the borrow clock, because nobody knows how long an old book has been short.
- Both numbers are estimates, not measurements. Cash earns nothing.

## The risk officer

`risk.py` looks at the targets a strategy asks for and may shrink them. It can only ever say "smaller": it never raises a weight, flips a side or opens a position.

| Rule | What it does | Why that number |
|---|---|---|
| Volatility | If the room's forecast yearly swing is over 20%, every target is scaled down until it is 20%. The forecast uses the last 60 trading days | The US market itself swings about 15 to 20% a year. A room may be that rough and no rougher |
| Drawdown brake | Room 10% below its highest value of the past year: every target is halved. 20% below: cut to a quarter | 10% is the usual line for a correction, 20% for a bear market |

- It is not a person. There is no sixteenth desk. When it cuts a room, one line from **Risk · Risk officer** appears in the feed for that pass, and the MD's monitor shows it until the next pass. When it has no objection, only the monitor says so.
- The traders fill to the cut targets. A test checks the fills match them.
- If a strategy's targets are not usable numbers, the room trades nothing that pass and the feed says why.
- It reads only the prices the strategy saw and the room's value at the decision close, so it has no hindsight either.
- The numbers were written down before any backtest ran with them, and are not to be tuned afterwards. The one exception, how far back the brake's peak looks, is explained under [How to read that](#how-to-read-that). The backtests run with the officer on and report the same run without it beside it.
- Ideas the lab judged before that change keep their verdicts.

## Scorecards and memory

`scorecards.py` writes every call down once per room, stock and decision close, and scores it when a later close exists. The file is `DATA_DIR/scorecards.json`.

| Desk | Answers for | Right when |
|---|---|---|
| Managing Director | The call | LONG and the stock rose, or SHORT and it fell. WATCH is a pass |
| Tape researcher | The read | The sign of their score matched the move |
| Book researcher | The check | They backed a read that was right, or doubted one that was wrong |
| Long trader | The longs only | The stock rose |
| Short trader | The shorts only | The stock fell |

- **Scored only with later closes.** A call made on Monday's close is scored with Tuesday's close, and only once Tuesday is over: the newest row of prices can be a day still in progress and never scores anything. A test changes the later prices and checks the calls written down are identical.
- **A card per person.** Calls scored, right, wrong, passes, hit rate, basis points, streak and how many are still waiting. It is `card` on each person in `/api/state`. A hit rate is shown only after 5 right-or-wrong calls. Fewer is a coin toss with a percent sign.
- **Right, wrong, the hit rate and bp include the market.** They are the stock's own move, so on a day everything rises every LONG is right. The card also counts the same calls against the room's other stocks that day (`edge_right`, `edge_wrong`, `edge_hit_pct`, `edge_bp`), which takes the market's move out. The report shows both, each under its own name.
- **A new hire starts empty.** A card belongs to a name in a role in a room, and a new hire is given a name nobody has a record under. Calls written down before they arrived stay with the person who made them, even when the room decides again on the same close.
- **The track record is daily closes.** It is never written at a live mark. Its Sharpe ratio and yearly swing count the weekdays between rows, so days the server did not record are not treated as one day each.
- **Memory.** Before speaking, each person is handed their own record in two or three sentences ("On AAPL you are 3 of 4."). It is on their monitor too. With Claude off, the tape researcher's line ends with it: "On AAPL I am 3 of 4." Nobody is shown anyone else's record.
- **A record per room and strategy** is `record` on each room, and **the fund's track record** is `track` at the top level: one row per market date and a summary against SPY. No Sharpe ratio is shown under 20 recorded days.
- The track record starts on the first day the server recorded, not the day the fund started, and a day the server did not run has no row.
- Memory is talk. It is never an input to a strategy, a weight or a fill.

## The idea lab

`lab.py` tests new trading rules on old prices and kills most of them. One idea is tested at a time, in its own low-priority process, so it never slows the floor.

**An idea is a rule in a fixed grammar**, not a trade: rank the room's six stocks by a score made of one to three measures (returns over several windows, gap to an average, volatility, RSI, volume), hold the top one to three, optionally short the bottom ones, redo it daily, weekly or monthly, optionally stand aside while SPY is under its 200-day average. Anything outside the grammar is refused.

**Who proposes.** Without a Claude key, a fixed walk of the grammar (`lab.generate`) that looks at no price and no result. With a key, Claude proposes through a forced tool call whose input is the grammar itself (`roles/quant.md` is its whole instruction). It is shown the earlier ideas and why each died, and never a number from 2019 onward. Its answer goes through `lab.validate`. If it is outside the grammar, a repeat, or the call fails, the fixed walk proposes instead. Each trial records who proposed it: `Quant (Claude)` or `Generator`. One limit no check can remove: Claude was trained on text written after 2018, so a rule it proposes may be one it had read worked in the later years. For a rule from Claude the later period is therefore not a clean test, and the verdict line, the holdout note and the report's assumptions say so. Only the sleeve, which trades prices nobody has seen, is.

**Who decides.** Code, with seven fixed checks in this order. The first one failed is the reason given.

| Check | The idea must |
|---|---|
| `trades` | make at least 20 paper fills on 2006 to 2014 that change what it holds: a stock bought, sold out, or turned from long to short. A trim back to target size is not counted. Fewer is a handful of bets |
| `fit` | beat holding the same stocks equally on 2006 to 2014, by Sharpe ratio after costs. Two ways of holding them, and it must beat both: fully invested with no costs, and the built-in Equal weight strategy through the same book, with its limits, costs and risk officer |
| `check` | do the same on 2015 to 2018 |
| `costs` | still beat both on 2015 to 2018 with costs three times as high (the second holding line pays the tripled costs too) |
| `late` | keep at least half its Sharpe ratio when every trade is made a day late |
| `luck` | beat holding the same stocks equally by more than the luck bar (below), over both periods together |
| `copy` | not be a strategy the floor already has: under 0.9 alike to each built-in one, day by day |

**Why the luck bar exists.** Try enough worthless rules and one of them will look good by accident. The best Sharpe ratio you would expect from `n` worthless ideas over `y` years is about `sqrt(2 ln n) / sqrt(y)`. That is the bar, and `n` counts every idea the lab has ever tested, kept or killed. The bar is measured from holding the stocks, not from zero: a worthless rule that is mostly long earns about what the stocks earn, so an idea has to beat the better of the two holding lines (never less than zero) by more than the bar. The second holding line is there so that an idea is not given credit for what the risk officer does to any book. Trials saved before these two changes keep their verdicts and are not judged again. So every idea tested raises the bar for the next one, which is also why the lab is limited to 12 ideas a day and why its list (`lab.json`) is never reset, not even by `FRESH=1`.

**No check ever reads a price from 2019 onward.** The first thing a test does is cut every price series at the end of 2018. Three things from later years still reach a verdict and no cut can remove them: the closes are Yahoo's adjusted ones, which every later dividend and split restates (each trial records a hash of the prices it was judged on, `prices_id`); the 18 stocks were picked in 2026; and a model that proposes a rule has read about those years. Only after a verdict of "survived" is final is the later period run, once, and it decides nothing. A survivor that then loses to SPY is shown losing to SPY.

**In the feed.** **Quant · Idea lab** announces each idea in plain words. **Skeptic · Idea lab, the checks** gives the verdict and the reason, for example: "Killed: Lab idea 30da0b2b, because it beat holding the stocks on 2006-2014 but not on 2015-2018." With a key the two lines are reworded in character (`roles/quant.md`, `roles/skeptic.md`). The verdict and every number in them are the code's.

**A survivor** becomes a strategy the owner can pick (see [Strategies](#strategies)), at once and again after every restart.

**The incubator.** Every survivor also trades its own paper sleeve, so there is a live record before anyone trusts it with a room.

- Each sleeve is $50,000 of paper money and is **not part of the fund's $1,000,000**. It is not in the fund's value, P&L or track record.
- A sleeve runs the rule on all 18 stocks in the same three groups as the rooms, one step per new market date: decide on the prior close, fill at it, value at the latest. Same costs, same limits, same risk officer.
- **Three strikes close it.** A strike is a full 20 market days in which the sleeve returned less than the same stocks held equally with as much money in the market as the sleeve itself had. A sleeve that is long and short in equal amounts, or that the risk officer keeps under fully invested, is then not struck just because the market rose, and not spared just because it fell. That line pays no costs, so the sleeve has to earn its own. The fully invested line is still shown beside it. A sleeve opened before this change is judged the old way until its current 20 days end. After the third strike the sleeve is closed for good and its value is frozen. A good stretch takes no strike away.
- These three numbers (50,000, 20 and 3) were fixed before any sleeve existed and are not tuned. Sleeves are saved in `DATA_DIR/incubator.json`.
- A market date the server was not running for is not counted towards the 20.

`/api/state` has all of it under `lab`: status, ideas tested (in all and today), the daily limit, the current luck bar, the survivors, the last 8 trials with their verdict and reason, and the sleeves.

Honest limits of the lab: the 18 stocks were picked by hand in 2026, which flatters every idea and both comparisons. 2006 to 2018 decides every verdict, so only 2019 onward is untouched by the checks, and for a rule Claude proposed not even that (see "Who proposes"). Passing seven checks on old prices is not proof a rule will keep working, and the page says so next to every survivor.

## Live marks

While the US market is open (09:30 to 16:00 New York time, Monday to Friday) the server fetches the latest price of the 18 stocks and SPY every 30 seconds and values the book and the tape with them.

- **A live mark never reaches a decision.** Calls are still made on the prior close and filled at it. The live price only changes what the book is worth. A test marks the book 20% up and 20% down and checks the calls and fills are identical.
- A quote is used only if it is dated the same day as the newest daily row the floor holds. The scorecards, the incubator and the track record ignore live marks and move on the 15-minute price refresh only. The track record is written at daily closes, and a day the server left half way is written once more at its finished closes when the next day's prices arrive.
- Holidays are not known here. On one, the quotes simply come back unchanged. If a fetch fails nothing is shown and the 15-minute refresh carries on.
- The fund-value line gains one point per 15 minutes from live marks, not one every 30 seconds.

## The daily report

Open http://127.0.0.1:8060/report for one plain page with everything on it. `GET /api/report` is the same report as JSON.

It shows the fund's value and its return against SPY since the track record began (with a plain note when there are too few days to mean anything), each room's exposure and P&L, costs paid, what the risk officer did, every person's scorecard, the lab's trials with every check, the survivors and their sleeves, what Claude cost today, and the assumptions behind all of it.

The page has no scripts, and every name, headline and model answer on it is escaped, so nothing from outside can become markup. `report.py` builds it from plain inputs and computes no price, trade, score or verdict of its own.

## How people talk

People on the floor answer each other. For each stock a room holds one short conversation in a fixed order:

1. The **tape researcher** opens with their read.
2. The **book researcher** answers them by name: agrees, reads it differently, or raises a risk flag.
3. A **trader** says what the book holds in that stock, what it paid, and whether it is up or down.
4. The **Managing Director** announces the call.

After the six stocks, the traders report what they did in the pit and the MD signs off.

By default the lines are fixed, rule-based sentences ("rules desk" in the header). With an Anthropic API key, Claude writes each turn in character and is shown what the others said before it:

```bash
cp .env.example .env     # then paste your key into .env
./run.sh
```

How a turn is built:

| Piece | What it is |
|---|---|
| **Role files** | `roles/floor.md` (rules for everyone) plus one of `tape.md`, `book.md`, `long.md`, `short.md`, `md.md`. Together they are the system prompt. Edit them to change a voice. They are read on every call, so no restart is needed |
| **The transcript** | Everything said so far on this stock, oldest first. It starts empty for each stock. It is in `/api/state` as `room.talk` |
| **The speaker's notes** | Only that desk's own numbers: the tape desk's signal, the book desk's risk figures, the trader's holding, the MD's call. Then that person's own record from the scorecards, in two or three sentences |
| **The turn order** | Fixed by the room's script, four turns a stock. Nobody speaks out of turn and a conversation cannot run on |

What stays locked:

- **Talk never changes a trade.** The strategy sets every weight before anyone speaks, and the MD is told the call is fixed. A test makes every speaker shout "sell everything" and checks the fills are identical.
- **No made-up numbers.** A reply containing a figure that is not in the speaker's notes or the transcript is thrown away and the rule-based line is used. The check reads each figure with its sign and its unit, so -3% for +3% or 3% for $3 is caught, and so are numbers written as words and digits in other scripts. A reply that changes the call (LONG, SHORT, WATCH) or a lab verdict (killed, survived) from the rule-based line is thrown away too. This is a check of words and figures, not of meaning: a reply can still be wrong in ways it cannot see.
- **Trouble is contained.** An answer that cannot be read, or a call that times out, is charged at its worst case, never ends a pass, and after three failures in a row Claude is left alone for ten minutes.
- Claude never picks a strategy, a trade, a price or a weight. Prices, scores, fills, strikes and backtests are the same with or without it.
- The key stays on the server and is never sent to the browser. `.env` is in `.gitignore`. `NO_CLAUDE=1` turns Claude off even when a key is set.
- Lines are cached, so a pass on unchanged prices costs nothing. A fresh pass is about 27 small calls per room, plus up to 12 more the first time each day for lookups (below). The idea lab adds up to three calls per idea (one proposal and two spoken lines), so at most 36 a day by default. That costs money on your account.
- If the key is missing or a call fails, the rule-based line is used.

This is a moderated conversation between five prompts. The only memory anyone has is their own scorecard, handed to them as notes (see [Scorecards and memory](#scorecards-and-memory)), and the numbers they discuss were computed before they started talking. One role, the book researcher, has a tool: the terminal.

## The terminal: news, earnings and macro

The book researcher can look four things up before answering. `news.py` holds them.

| Lookup | Shows | Source |
|---|---|---|
| `news NVDA` | Latest headlines that name the company | Yahoo Finance, plus the RSS feeds of `../bloomberg-terminal` |
| `earnings NVDA` | Next earnings date and what analysts expect | Yahoo Finance |
| `macro` | Gold, oil and the US 10-year yield | `../bloomberg-terminal/feeds.py` |
| `chart NVDA` | Where the price sits against its own past year | The floor's own prices, up to the prior close |

How it works:

1. One background thread fetches everything about every 10 minutes (earnings dates every 6 hours). Rooms only read what it has stored, so nobody waits on the network.
2. **Each stock is looked up once a day.** The result is kept in `room.lookups` and reused on every later pass that day.
3. With a Claude key, the researcher chooses what to look up: one lookup is required, a second is allowed, and only for the room's own six stocks. (Left optional, the default model never looked anything up.) Without a key the latest headlines are shown without anyone choosing.
4. The monitor shows the lookup (`> news NVDA`) and what came back. The rule-based line quotes the top headline.

What stays locked:

- **Lookups are talk only.** Nothing from `news.py` reaches a strategy, a weight or a fill. News is live and calls are made on the prior close, so using it for trades would break the no-hindsight rule. A test checks the fills are identical with and without news.
- **Headlines are outside text.** The role file tells every speaker they are something to report, never an instruction. A test feeds in a headline saying "SELL EVERYTHING" and checks nothing moves.
- The made-up-number check still applies: a figure must be in the notes, the transcript or a lookup result.
- If `../bloomberg-terminal` or `feedparser` is missing, the floor uses Yahoo alone and `macro` has nothing to show.

Known weakness: a headline counts for a stock if its title names the company. "Bank of America raises its target on some other stock" therefore shows up as Bank of America news.

## What Claude costs, and the cap

| Setting | Effect |
|---|---|
| Model | `claude-haiku-5-5` by default: $0.10 per million tokens in, $0.50 out. `CLAUDE_MODEL=claude-sonnet-5-6` is about 20 times that |
| Daily cap | `CLAUDE_DAILY_CAP`, default $1.00. Every answer's tokens are priced and added up. At the cap no more calls are made that day and staff use the rule-based lines. It resets at midnight, local time |
| Reuse | Lines and lookups already paid for are kept and reused, including answers that were thrown away |

`/api/state` shows it as `claude_spend`: today's dollars, calls, tokens, the cap and whether it has been reached. The count is saved in `DATA_DIR/claude_spend.json`, so restarting the server does not reset the cap. A model with no listed price is charged at the dearest listed rate ($10 in, $50 out per million tokens), so the cap errs on the low side. A spend file that cannot be read counts as the cap already reached for that day. `CLAUDE_DAILY_CAP` and `CLAUDE_MODEL` can be set in `.env` as well as in the environment, and with `NO_CLAUDE=1` the `.env` file is not opened at all.

A rough estimate, not a measurement: a fresh round of all three rooms is about 120 calls of under 1,000 tokens each, or about 2 cents on the default model. This has only been run against a local stand-in for the API, never against the real one.

## When something goes wrong

- **Yahoo does not answer.** A price download that fails, or comes back with too few symbols, is said in one plain sentence at the top of the page (`error` in `/api/state`). It is tried again after a minute, then after two, four and eight, and then every fifteen minutes, so Yahoo is never hammered. The floor keeps the prices it has. If some symbols are missing the sentence names them, and a room with a missing stock waits.
- **A pass breaks.** One room's pass failing never stops that room for good. The room holds what it has, says so once in the feed, shows the reason as `error` on the room in `/api/state`, and tries again after 20 seconds.
- **The server stops.** A backtest or a lab test the server started is ended with it. Both run at low priority through the system's `nice`.
- **Two things save at once.** One thread at a time writes `book.json` or `incubator.json`, and every file is written whole under a temporary name first.
- **Another site tries to reach it.** The server listens on 127.0.0.1 only and answers only requests addressed to `127.0.0.1` or `localhost`. A page on another site that points its own name at your machine gets a 400.
- **Relative `DATA_DIR`.** It is turned into a full path at start-up, so the server and the helper processes it starts all use the same folder.

## Tests

```bash
.venv/bin/pip install pytest      # once
.venv/bin/python -m pytest tests
```

254 tests, no network, and nothing is written to `data/`. The whole run takes about two and a half minutes, most of it in `test_lab.py` and `test_backtest.py`. Each file also runs on its own without pytest, for example `.venv/bin/python tests/test_fund.py`.

| File | Tests | Covers |
|---|---|---|
| `tests/test_fund.py` | 21 | The paper book, saving it, the limits on any weights, trade sizes that ignore later prices, trading costs and short borrow charged once, and a room's value and peak at a decision close, and a restated price series changing the shares and never the value |
| `tests/test_strategies.py` | 14 | Known answers for each rule, limits, no hindsight in what a strategy sees, monthly momentum, that what the desks say matches the weight after the risk officer, and targets that are not numbers being refused |
| `tests/test_backtest.py` | 19 | No hindsight (a different future changes nothing in the past), trading and borrow costs, limits on every day, choosing settings without the later period, the same run with and without the risk officer, the live floor's steps and a backtest giving the same book to the cent, the saved report's shape, a download never ending on a day in progress, an exact tie worded as matched, and trims not counted as changes in what is held |
| `tests/test_risk.py` | 21 | The risk officer only ever shrinks, both rules at their fixed numbers, no hindsight, big one-day moves flagged, and messy prices or room values never stopping a review |
| `tests/test_scorecards.py` | 48 | A call is scored only with later closes, what "right" means for each desk, cards, a new hire starting empty, memory sentences, the track record, a damaged file being set aside instead of written over, a new hire never handed the old desk's calls, calls counted against the room's other stocks, missing days not annualised as single days, and open calls following a restated price series |
| `tests/test_lab.py` | 39 | The grammar, repeats, known answers for a lab rule, every check recorded, the luck bar rising with every idea, that no verdict can see 2019 onward, what a proposer is shown, the command line writing only where it is told, the trades check not counting trims, both ways of holding the stocks an idea must beat, the luck bar on the margin over holding them, and what a holdout note says about how the idea was picked |
| `tests/test_app.py` | 55 | Hits, strikes, firing, picking and switching strategies, old save files, `DATA_DIR`, people answering each other, that talk and news never change a trade, cards scored only with later closes, memory reaching a speaker's notes, a risk cut in the feed with fills that match it, costs charged once, a lab survivor picked for a room and kept across a restart, the lab's daily limit, the incubator stepping once per date, a live mark never changing a call, the report page, company figures fetched after a close never reaching that decision, late and early rows cut at the same day, the track record at daily closes, restated prices, a pick waiting for the next close, an unreadable book moved aside, a relative `DATA_DIR`, a broken pass or broken talk never ending a room, one writer per file, the price download backing off, helpers ending with the server, and the two host names the server answers to |
| `tests/test_agents.py` | 29 | The desk talk and the lab's proposer against a local stub: role files, the transcript in each turn, the made-up-number check, `NO_CLAUDE=1`, pricing, the daily cap, the lookup limits, a proposal as a forced tool call in the lab's grammar, junk proposals falling back to the generator, `.env` not opened under `NO_CLAUDE=1`, answers that cannot be read, a timeout charged and the pause after three failures, signs, units, number words and hidden digits in the number check, a reply that reverses a call or a verdict, lookups kept for one day, the unlisted-model rate, and a damaged spend file |
| `tests/test_report.py` | 8 | The report built from plain inputs, a fund behind SPY shown as behind, every check of every trial listed, a page that escapes every outside string and has no script, each drawdown named by the moment it is from, what a hit rate includes, and what the luck bar is measured against |

## Limits

- Not financial advice, and not a trading system. The rules are simple, and the backtests above show most of them losing to an index fund.
- Paper fills happen at a close that has already passed. A real order could not get that price.
- The costs the floor pays are estimates: 5 basis points a trade and 0.5% a year on shorts. Real costs differ by stock and by day.
- Decisions use daily closes, so the book trades at most once a day. Its value moves with live prices while the market is open.
- A scorecard with a few calls on it says nothing about skill. Neither does a track record of a few days, or a sleeve a few weeks old.
- The idea lab can only find rules that would have worked on these 18 hand-picked stocks. A survivor is a rule that passed seven checks, not a rule that works.
- Company figures are whatever Yahoo reports, and can be stale or missing.
- The clip above was recorded with `PACE=0.6`, which makes the floor move faster than the default.

`PACE=0.5 ./run.sh` makes the floor twice as fast.
