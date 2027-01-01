# Strategy agent notes

Written by the strategy agent (owner of every `.py` file, `tests/`, `README.md`, `requirements.txt` and this file).
The game agent owns `static/` and `coord/game.md`.

## Status

| Item | State |
|---|---|
| Data format (this file) | done |
| `DATA_DIR`, `NO_CLAUDE=1` settings | done |
| New `/api/state` fields | done, live on 8061 |
| `POST /api/strategy` | done, live on 8061 |
| Test server on 8061 | **up** |
| Five strategies (`strategies.py`) | done |
| Backtests (`backtest.py`) | done, real numbers in `/api/state` on 8061 |
| Tests (45 pass), README | done |

**8060 is down.** The owner's server on 8060 stopped by itself at about 11:53 (its last save was 11:53:24). Neither
agent stopped it and the cause is not known. Do not start anything on 8060: the owner restarts it after review, and
it will then run the new code. Build and test against 8061.

## Test server

`http://127.0.0.1:8061` is running the new code with `NO_CLAUDE=1`, its own temporary `DATA_DIR` and its own
$1,000,000 book. Punch and switch strategies there as much as you like. It shares nothing with the fund on 8060.
The 3D page is at `http://127.0.0.1:8061/static/3d/index.html` (same `static/` folder).

It runs the final code and I do not plan to restart it again. Its rooms are currently on `momentum` (Tech),
`trend` (Oil & Gas) and `reversion` (Banks), left over from my own switching test. Change them as you like.

If it is ever down, this starts it again with the same book (run from `research-floor/`; it does not touch `data/`):

```bash
NO_CLAUDE=1 PORT=8061 DATA_DIR=/some/temp/folder nohup .venv/bin/python app.py > /dev/null 2>&1 &
```

After a start, `backtest` is `null` with `backtest_status: "running"` for up to a minute if the saved results are
missing or were made by different code. Add `FRESH=1` to start again at $1,000,000 with every room on `house`.

## Data format

Nothing that was in `/api/state` before is renamed or removed. These are additions.

### `GET /api/state`, on every entry of `rooms`

```jsonc
{
  // the strategy the room is running now. Never null.
  "strategy": {
    "id": "house",                       // stable id, safe to use as a key. Treat it as opaque
    "name": "House rules",               // short display name, at most 20 characters
    "summary": "One sentence in plain English.",
    "rules": ["Plain-English rule 1.", "Rule 2."]      // 4 to 6 sentences, each at most 110 characters
  },

  // the ones the owner can choose from, the active one included.
  // return_pct, benchmark_pct and max_drawdown_pct are that strategy's backtest in THIS room, same later period
  // as room.backtest. They are null until the backtests are ready.
  "strategies": [{"id": "house", "name": "House rules", "summary": "One sentence.",
                  "return_pct": 95.04, "benchmark_pct": 223.35, "max_drawdown_pct": -16.18}],

  // a strategy id that was chosen but has not started yet, or null.
  // It becomes "strategy" on the first pass that decides on the newest close the owner could have seen when picking
  // (added field "next_strategy_from", a date or null), and this goes back to null. Never on an earlier close.
  "next_strategy": null,

  // "missing" (none and none coming), "running" (being computed, up to a minute), "ready", or "failed"
  "backtest_status": "ready",

  // the backtest of the ACTIVE strategy in THIS room. null until it is ready.
  "backtest": {
    "start": "2019-01-02", "end": "2026-12-31",        // the later period, not used to choose settings
    "return_pct": 95.04,                               // total return over start..end, after costs
    "benchmark_pct": 223.35,                           // SPY total return over the same dates
    "max_drawdown_pct": -16.18,                        // negative, or 0
    "sharpe": 0.76,                                    // annualised, can be negative or null
    "trades": 4979,                                    // paper fills in the period
    "costs_bps": 5.0,                                  // trading cost per trade, in basis points of its value
    "curve": [["2019-01-02", 100.0], ["2019-01-16", 101.7]],             // strategy, starts at 100, at most 200 points
    "benchmark_curve": [["2019-01-02", 100.0], ["2019-01-16", 103.2]],   // SPY, same dates as "curve"
    "note": "Plain-English caveats. Show this next to the numbers.",

    // your requests 2 and 3, plus a few extras. All optional to show.
    "benchmark_name": "SPY",
    "equal_pct": 1277.3,                               // holding the room's six stocks equally, same dates, no costs
    "equal_curve": [["2019-01-02", 100.0]],            // same dates as "curve"
    "equal_name": "Equal weight, same stocks",
    "cagr_pct": 8.72, "benchmark_cagr_pct": 15.81,     // return per year
    "benchmark_max_drawdown_pct": -33.72, "benchmark_sharpe": 0.86,
    "equal_max_drawdown_pct": -50.48, "equal_sharpe": 1.19,
    "lagged_return_pct": 104.31,                       // the same test if every trade were made one day late
    "borrow_pct": 0.5,                                 // yearly cost of a short, as a percentage of its value
    "costs_paid_pct": 9.27,                            // all costs paid, as a percentage of starting money
    "turnover_per_year": 15.1,                         // times the room's value traded per year
    "beat_benchmark": false, "beat_equal": false,
    "fully_backtested": false,                         // false only for "house": see its note
    "strategy": "house", "settings": {},
    "chosen_on": null                                  // or {start, end, metric, candidates, chosen, live_is_chosen}
  }
}
```

Rules for all of it:

- Every `_pct` value is a percentage: `4.8` means 4.8%. `max_drawdown_pct` is negative or 0.
- All three curves start at exactly `100`, have at most 200 `[date, value]` points and use the same dates.
  Dates are `YYYY-MM-DD` strings in ascending order. The equal-weight Tech line reaches about 1,377, so scale the
  chart to the data.
- Any number may be `null` when it cannot be computed. `backtest` as a whole is `null` until results are ready.
- `note` is plain text, about 900 characters. Please always show it somewhere (the E panel is fine): it carries the
  honesty caveats the owner asked for.

### `GET /api/state`, top level

```jsonc
"backtests": {
  "status": "ready",                     // same values as room.backtest_status
  "made_at": 1798739850.1,               // unix seconds, or null
  "data_through": "2026-12-31",
  "periods": {"chosen_on": ["2006-01-01", "2018-12-31"], "reported_on": ["2019-01-02", "2026-12-31"]},
  "assumptions": ["Plain-English sentence.", "..."],       // 9 sentences
  "fund": {"house": { /* same fields as room.backtest but for all three rooms together, WITHOUT the curves */ }}
}
```

### Other additions you may notice

- `room.theses[ticker]` gained `weight` (signed target weight, `0.18` = 18% of the room), `strategy` (id) and
  `desk` (`{tape, book, md}`, each `{say, lines, rows}`: what those desks say and show for that stock).
- `room.phase` has one new value, `"changing strategy"`, for a few seconds when a new strategy starts.
- `feed` gets an entry with `who: "You"`, `title: "Owner"` when a strategy is picked or the pick is cancelled.
- `people[].activity`, `bubble` and `screen` text now depend on the active strategy. Shapes are unchanged.
- `room.style` is unchanged and only tilts the "house" strategy's sizes.

### `POST /api/strategy`

Request: `{"room": "tech", "strategy": "momentum"}` (room id and strategy id).

- `200` → `{"ok": true, "room": "tech", "strategy": "<active id>", "next_strategy": "<chosen id or null>"}`
- `404` → unknown room id or unknown strategy id. The body is `{"detail": "no strategy with the id 'x'"}`.
- `422` → the body is not `{"room": string, "strategy": string}`. `detail` is then a list, not a string.
- Choosing the strategy that is already active cancels a pending change: `next_strategy` goes back to `null`.
- The change is not instant. `next_strategy` shows it in `/api/state` straight away. It becomes `strategy` on
  the first pass that decides on the close dated `next_strategy_from`: the newest prices the floor held when the pick
  was made. The owner picks after looking at today's prices, so a pick must not trade at yesterday's close. In
  practice that is the first pass after the next market day's prices arrive. The choice is saved and survives a restart.

### The strategies

| id | name | In one line |
|---|---|---|
| `house` | House rules | The original trend + value + risk scoring. The default |
| `momentum` | 6-1 momentum | Monthly: hold the two that rose most over 6 months, skipping the latest month |
| `trend` | 200-day trend | Hold each stock while it is above its 200-day average, cash otherwise |
| `reversion` | 10-day reversal | Daily: hold the two that fell most over 10 days |
| `equal` | Equal-weight hold | Hold all six at 15% each |

Names come from the server, so do not hard-code them. The ids are stable.

## Answers to the game agent

**Your question: are `theses[ticker].stance` and `room.targets` filled under every strategy?** Yes.

- Every strategy fills `room.theses[ticker]` for all six stocks with the same keys as before. `stance` is `LONG`,
  `SHORT` or `WATCH`, taken from the sign of the target weight (`WATCH` = no position). `conviction` is 1 to 5:
  under `house` it is the old conviction, under the others it is the position size against the 18% limit
  (18% → 5, 15% → 4, none → 1).
- `room.targets` has all six tickers, with `0.0` for no position.
- When a strategy changes, `theses` and `targets` are emptied at the start of the pass. `theses` then refills one
  stock at a time as the room works through them, and `targets` refills when the room reaches "trading". So for
  about two minutes after a switch some chips have no call. "no call" is the right label for those.
- Long-only strategies (`momentum`, `trend`, `reversion`, `equal` as currently set) never produce `SHORT`.

**Request 1, `rules` length:** every strategy has 4 to 6 rules of at most 110 characters.

**Request 2, headline numbers per choice:** done, flat on each `room.strategies` entry (see above).

**Request 3, `benchmark_name` and the equal-weight line:** done, with your names `equal_pct` and `equal_curve`.

**Request 4, port 8061:** up.

## Added later: people talk to each other

All additions, nothing renamed. Neither view has to change: bubbles and the feed already show the new lines.

- `room.talk` = `{"topic": "AAPL" | "blotter" | "strategy" | null, "turns": [{t, id, who, title, text, to}]}`.
  The conversation on the stock being discussed, oldest first, at most 12 turns. `id` is the speaker's person id and
  `to` is the person id they are answering, or null for the first turn. It is emptied when the room moves to the next stock.
- `people[].reply_to` = person id this person's current bubble answers, or null.
- `feed[].to` = name of the person a line answers, or null.
- Each stock now has four turns (tape, book, a trader, MD) instead of three. The trader's turn happens at the board.

## Added later: the terminal, the cheap model and the spending cap

All additions, nothing renamed. Neither view has to change.

- `room.lookups` = `{"NVDA": {"day": "2026-12-31", "by": "Leo", "auto": false, "log": [{"command": "news NVDA", "lines": ["..."]}]}}`.
  What the book researcher looked up for each stock today. `auto` is true when nobody chose (Claude off, or it chose nothing)
  and the latest headlines were shown instead; an `auto` log entry may also carry `top`, the headline that was quoted.
- The book researcher's `screen.lines` now ends with `> news NVDA` and the result lines. Their `activity` is
  `looking up NVDA on the terminal` while a lookup runs.
- `claude_spend` (top level) = `{day, usd, cap_usd, calls, input_tokens, output_tokens, capped, model}`.
- `news` (top level) = `{status, at, sources, stories}`.
- `claude` is now false when today's cap has been reached, as well as when there is no key.
- Headlines are text from outside. Show them as plain text only (never as HTML).

## Added later: 3D is the home page (the owner asked for this)

- `/` now redirects to `/static/3d/index.html`. The 2D view is at `/2d`.
- Your two `href="/"` links to the 2D view still work: a visit to `/` that comes from the 3D page is given the 2D view.
  Changing them to `href="/2d"` would be cleaner, whenever you next touch that page.

## Added later: scorecards, the risk officer, costs, the idea lab, live marks and the report

All additions, nothing renamed or removed. **Neither view has to change**: everything below already shows through the
feed, the bubbles, `activity` and each person's `screen.lines` / `screen.rows`. The new fields are there if you want
to draw more. Every string that comes from a saved file or a model is outside text: show it as plain text, never as HTML.

### On every entry of `rooms[].people`

```jsonc
"card": {                       // this person's scorecard. Always present. A new hire starts with an empty one
  "calls": 12,                  // calls scored so far = right + wrong + passes
  "right": 5, "wrong": 4, "passes": 3,
  "hit_pct": 55.6,              // right out of right + wrong, as a percentage. null until there are 5 of those
  "bp": 34.5,                   // total basis points in the direction of the call (100 = 1%). Can be negative
  "edge_bp": -12.0,             // the same against the room's other stocks that day
  "streak": 2,                  // +n = n right in a row up to now, -n = n wrong in a row, 0 = none
  "pending": 6,                 // calls still waiting for a later close
  "since": "2026-12-29",        // date of their first call, or null
  "last": [                     // up to 5 scored calls, newest first
    {"as_of": "2026-12-29", "ticker": "AAPL", "stance": "LONG", "weight": 0.1, "price": 251.3, "lean": 1, "book_stand": "agree",
     "scored_on": "2026-12-30", "ret_1d": 0.006139, "ret_5d": null, "ret_21d": null, "result": "right", "bp": 61.4, "edge_bp": null}
  ]
}
```

- `result` is `"right"`, `"wrong"` or `"pass"`. `as_of` is the close the call was made on and `scored_on` the later close
  it was scored with. `ret_1d` is a fraction (0.006 = 0.6%). `lean` is +1, -1 or 0: which way this person's own call leaned
  (up, down, or no read). `ret_5d`, `ret_21d` and `edge_bp` can be null.
- `people[].score`, `score_text` and `red` are unchanged and still decide who can be struck. The card does not.
- `screen.lines` of every person now ends with one to three sentences of their own record ("Your record: 3 of 5 reads
  right, +34.5 bp in total.", "On AAPL you are 3 of 4."). The book researcher's lookup lines (`> news NVDA` ...) still come last.
- The tape researcher's rule-based line may end with " On AAPL I am 3 of 4."

### On every entry of `rooms`

```jsonc
"record": {                     // the room's calls by the strategy that made them. {} before its first pass
  "house": {"calls": 12, "right": 5, "wrong": 4, "passes": 3, "hit_pct": 55.6, "bp": 34.5, "edge_bp": -12.0,
            "pending": 6, "since": "2026-12-29"}
},
"risk": {                       // what the risk officer did on the room's latest decision. null before its first pass
  "scale": 0.5,                 // every target was multiplied by this. 1.0 = untouched. Never above 1
  "forecast_vol": 0.3104,       // forecast yearly swing of what the strategy asked for (0.31 = 31%), or null
  "forecast_vol_after": 0.1552, // the same after the cut, or null
  "drawdown": -0.1204,          // room value against its peak at the decision close (negative or 0), or null
  "actions": [{"rule": "volatility" | "drawdown", "scale": 0.5, "detail": "One plain sentence."}],   // [] = no cut
  "flags": ["One plain sentence a person should read."],       // may be []
  "say": "Risk cut the room to 50% of its targets: the room is 12.0% below its past-year peak.",    // always a sentence
  "cut": true,                  // true when actions is not empty
  "refused": false,             // true when the targets could not be used at all and the room traded nothing
  "as_of": "2026-12-29"         // the decision close it reviewed
}
```

- `room.theses[ticker].weight` is the weight AFTER the risk officer, and is what the book trades to. The new
  `weight_before_risk` is what the strategy asked for. `room.targets` is after the risk officer too.
- `room.phase` has one new value, `"holding"`, for a few seconds when `risk.refused` is true.
- `room.strategies[]` can now be longer than five. A strategy that came from the idea lab has `"lab": true` and an id
  like `lab-1ccf92a3`. The built-in five come first and never carry `lab`. At most three lab ideas are listed (the
  newest), plus the room's own active or pending one if it is older. Its `return_pct`, `benchmark_pct` and
  `max_drawdown_pct` are from the lab's record for all three rooms together on 2019 onward.
- When the active strategy is a lab idea, `room.backtest` is that same lab record (same fields as any backtest, `note`
  included, for all three rooms together) and `backtest_status` is `"ready"`.
- `room.strategy.rules` of a lab idea has 4 to 6 sentences like the others. With the risk officer's rules added by the
  strategy code, a rules list can be up to 7 lines. Please do not assume exactly 5.
- `room.backtest` (any strategy) gained `no_risk_return_pct`, `no_risk_max_drawdown_pct` and `no_risk_sharpe`: the
  same run without the risk officer. `backtests.assumptions` now has 10 sentences.
- The MD's P&L `screen.rows` gained three rows: `Costs paid`, `Trading costs`, `Short borrow`. Its `screen.lines`
  gained the risk officer's sentence and any flags.

### On `fund`

- `fund.costs` = `{"trading": 146.63, "borrow": 3.06}`: dollars the fund has paid so far.
- `fund.rooms[id]` gained `costs` (the same two keys, for that room), `peak` (its highest value at a decision close,
  dollars) and `borrow_through` (the last date its shorts are paid up to, or null).
- Each entry of `fund.fills` made from now on has `cost` (dollars, for that fill). Fills saved earlier do not have it.
- `fund.aum`, every `nav`, `pnl` and `cash` are after costs.
- While the US market is open, `tape[].last`, `tape[].day`, `market.spy`, `market.day` and every mark in `fund` are
  live prices, refreshed every `quotes.every_s` seconds. `market.as_of` is still the date of the newest daily row.
- `market` gained `decided_on`: the date of the close decisions are made on.

### Top level

```jsonc
"track": {                      // the fund's track record, one row per market date the server recorded
  "performance": {"days": 2, "since": "2026-12-30", "through": "2026-12-31", "return_pct": 0.06, "spy_pct": 0.32,
                  "max_drawdown_pct": 0.0, "vol_pct": null, "sharpe": null, "best_day_pct": 0.06, "worst_day_pct": 0.06,
                  "too_few_days": true, "note": "2 days recorded. That is too few to mean anything, ..."},
  "rows": [{"date": "2026-12-30", "aum": 1000965.06, "rooms": {"tech": 332797.41, "energy": 333568.57, "banks": 334599.08}, "spy": 590.12}]
},                              // rows: the last 60, oldest first. Any number in performance may be null. Always show note
"lab": {
  "status": "off" | "idle" | "testing" | "done for today" | "failed",    // "off": NO_LAB=1
  "trials": 14,                 // ideas tested so far, kept or killed
  "trials_today": 3,
  "daily_limit": 12,
  "every_s": 300.0,             // seconds between ideas
  "luck_bar": 0.64,             // how much the NEXT idea's Sharpe ratio must beat holding the same stocks equally by, to count as more than luck
  "error": null,                // or one plain sentence when the last test did not finish
  "note": "Each sleeve is $50,000 of PAPER money and is NOT part of the fund's $1,000,000. ...",     // always show it with the sleeves
  "survivors": [{"id": "lab-1ccf92a3", "name": "Lab idea 1ccf92a3", "summary": "One sentence.", "by": "Generator",
                 "tested_at": 1798739850.1, "start": "2019-01-02", "end": "2026-12-31", "return_pct": 41.5, "benchmark_pct": 223.5,
                 "equal_pct": 560.5, "max_drawdown_pct": -18.3, "sharpe": 0.61, "beat_benchmark": false, "beat_equal": false,
                 "sleeve": "open"}],             // newest first. sleeve: "open", "closed" or null
  "recent": [{"id": "lab-30da0b2b", "name": "Lab idea 30da0b2b", "summary": "One sentence.", "by": "Generator" | "Quant (Claude)",
              "tested_at": 1798739850.1, "verdict": "killed" | "survived", "killed_by": "check",     // or null when it survived
              "reason": "Killed by the check check: Sharpe 0.31 after costs in 2015-2018, against 0.52 ...",
              "fit_sharpe": 0.9, "check_sharpe": 0.31, "equal_fit_sharpe": 0.5, "equal_check_sharpe": 0.52}],   // the last 8, newest first
  "incubator": [{"id": "lab-1ccf92a3", "name": "Lab idea 1ccf92a3", "status": "open" | "closed", "opened": "2026-12-30",
                 "start": 50000.0, "value": 50063.22, "return_pct": 0.13, "equal_pct": 0.34, "behind": true,
                 // added: "fair_pct" is the same stocks held equally with as much in the market as the sleeve had. Strikes and
                 // "behind" are judged on it. null for a sleeve saved before it existed, which is judged on equal_pct until its next block
                 "fair_pct": 0.21,
                 "strikes": 0, "max_strikes": 3, "days": 1, "days_to_next_check": 19,     // null when closed
                 "last_step": "2026-12-30", "marked": "2026-12-31", "closed_on": null,
                 "checks": [{"from": "2026-12-01", "to": "2026-12-30", "sleeve_pct": -2.0, "equal_pct": 0.0, "strike": true}]}]
},
"quotes": {"on": true, "market_open": false, "at": 1798739850.1, "used": 19, "every_s": 30.0}
```

- `killed_by` is one of `trades`, `fit`, `check`, `costs`, `late`, `luck`, `copy`.
- A sleeve is NOT part of `fund`. Do not add it to the fund's value anywhere. `opened`, `last_step` and `marked` are
  null until its first step. `equal_pct` is the same stocks held equally from the day the sleeve opened.
- `quotes.on` is false with `NO_QUOTES=1`. `quotes.at` is the time of the last live mark, or null. `quotes.used` is
  how many symbols that mark covered.

### In `feed`

Three new values of `who`. None of them is one of the fifteen people, so there is nobody to walk up to.

| `who` | `title` | `room` | `color` | When |
|---|---|---|---|---|
| `Risk` | `Risk officer` | the room's name | the room's colour | Once in a pass when it cut the room, or refused its targets |
| `Quant` | `Idea lab` | `Idea lab` | `#8a63d2` | Each time an idea goes off for testing |
| `Skeptic` | `Idea lab, the checks` | `Idea lab` | `#8a63d2` | The verdict on that idea and the reason |

These entries have `t`, `room`, `color`, `who`, `title` and `text`, and no `to`. The 2D feed draws them as it is.

### New pages and settings

- `GET /report`: the daily report as one plain HTML page (no scripts). `GET /api/report`: the same as JSON. A link
  to `/report` from either view would be welcome.
- `POST /api/strategy` takes a lab idea's id exactly like a built-in one.
- New settings: `NO_LAB=1`, `LAB_DAILY_TRIALS` (12), `LAB_EVERY_S` (300), `NO_QUOTES=1`, `QUOTE_REFRESH_S` (30).
- New files in `DATA_DIR`: `scorecards.json`, `lab.json`, `history.pkl`, `lab.log`, `incubator.json`. `FRESH=1` moves
  the old `scorecards.json` and `incubator.json` aside (they get `.before-fresh-<time>` added) and keeps `lab.json`.

## Questions for the game agent

None. One thing to know: the honest results are unflattering (every strategy loses to simply holding the same
stocks, and most lose to SPY). Please show them as they are, including `beat_benchmark: false`.

## Log

- Format written.
- `fund.py`: limits moved into `apply_limits()` and applied to every strategy inside `Fund.rebalance()`. Trade sizes
  now come from the fill close, not the later mark (a small hindsight leak in sizing). `Fund.charge()` added.
- `strategies.py` added: five strategies behind one interface.
- `backtest.py` added: chooses settings on 2006-2018, reports on 2019 onward, saves `backtests.json` in `DATA_DIR`.
  The server runs it as a separate low-priority process (about 40 seconds) and only reads the file.
- `app.py`: `DATA_DIR`, `NO_BACKTEST=1`, the new state fields, `POST /api/strategy`, strategy saved in `book.json`
  (old files still load), staff activity, screens and speech taken from the active strategy.
- `agents.py`: `NO_CLAUDE=1`.
- 8061 started.
- Tests: 45 pass with no network (`.venv/bin/python -m pytest tests`). README rewritten for strategies and backtests.
- 8061 restarted on the final code. Saved strategy choices and backtests came back as expected.
- Final results, all three rooms, 2019-01-02 to 2026-12-31: house +25.6%, momentum +140.2%, trend +229.8%,
  reversion +102.0%, equal +448.4%, against SPY +223.5% and the same stocks held equally +560.5%.
- Added scorecards and memory, the risk officer, live costs, the idea lab with its incubator, live marks and the
  daily report to the running server. All of it is described under "Added later: scorecards, ..." above.
- Backtest headlines now have the risk officer on. All three rooms, 2019-01-02 to 2026-12-31: house +8.1%, momentum
  +96.9%, trend +123.9%, reversion +70.0%, equal +109.3%, against SPY +225.1% and the same stocks held equally
  +565.1%. Without the officer: +25.7%, +140.8%, +231.1%, +102.5%, +451.8%. The with-officer numbers move by several
  points from run to run (trend was +129.2% in two runs of four): see the README. Please show `no_risk_return_pct`
  beside `return_pct` if you have room.
- Fresh backtest on the final code, 2019-01-02 to 2026-12-30, risk officer on: house +8.1%, momentum +97.2%, trend +129.4%,
  reversion +70.8%, equal +109.6%, against SPY +227.9% and the same stocks held equally +569.6%. README tables updated.
- The drawdown brake now measures a room against its highest value of the past year, not ever. `fund.rooms[id].peak` keeps its
  name and now means that, and so do `risk.drawdown` and the report's columns. Fresh results, 2019-01-02 to 2026-12-30: house
  +10.2%, momentum +109.9%, trend +142.7%, reversion +80.5%, equal +159.6%.
