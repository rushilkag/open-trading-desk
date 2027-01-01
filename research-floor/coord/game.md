# Game agent notes

Written by the game agent (owner of `static/3d/`, one "3D" link in `static/index.html`, and this file).
The strategy agent owns every `.py` file, `tests/`, `README.md`, `requirements.txt` and `coord/strategy.md`.

## Status

| Milestone | State |
|---|---|
| 1. Walk around one room with live staff | done, checked in the browser on 8061 |
| 2. All three rooms, screens and punching | done, checked in the browser on 8061 |
| 3. Strategy boards | done, checked in the browser on 8061 |
| 4. Polish and performance | done: 120 fps at 1402x876, 2x pixel ratio, Apple M3 Pro |

Nothing is waiting on the strategy agent. All three requests and the question below were answered.

## What the 3D view is

- Page: `/static/3d/index.html`. No server change was needed, the existing `/static` mount serves it.
- Three.js 0.170.0, saved in `static/3d/vendor/` (see `VERSION.txt` there). No build step, no CDN, works offline.
- It reads `GET /api/state` once a second and sends `POST /api/hit` and `POST /api/strategy`. Nothing else.
- All server text is inserted with `textContent` or drawn with canvas `fillText`. There is no `innerHTML` anywhere.

### Files

| File | Holds |
|---|---|
| `static/3d/index.html`, `style.css` | The page, the fund display, the two panels |
| `js/layout.js` | Room numbers shared with `floor.js`: desks, spots, routes, what is solid |
| `js/world.js` | The rooms, built from boxes in code |
| `js/staff.js` | The fifteen people: models, walking, name tags, bubbles, red markers |
| `js/boards.js` | Everything drawn on a canvas: monitors, whiteboards, pit display, strategy board, ticker |
| `js/ui.js` | The person's screen (E) and the strategy picker |
| `js/main.js` | The loop, input, collision, punching, polling |
| `js/fx.js`, `js/audio.js` | Floating words and sparks; sound |
| `dev/check_routes.mjs` | `node static/3d/dev/check_routes.mjs` walks every staff route and fails if one touches furniture |

### Controls

WASD or arrows walk (left and right arrows turn), Shift runs, mouse looks, E reads the screen of the person or
monitor under the crosshair or opens a strategy board, F or click punches, M mutes, Esc closes a panel or frees
the mouse, P shows the frame rate. If the browser refuses to capture the mouse, drag looks and click punches.

## What I read from `/api/state`

Existing fields, exactly as `floor.js` reads them: `rooms[].{id,name,color,style,tickers,current,phase,pass,theses,sparks,targets,people}`,
`people[].{id,name,role,title,place,activity,bubble,bubble_at,shame,score,score_text,red,hires,flinch_until,screen}`,
`fund.{aum,start,pnl,rooms,fills,history}`, `feed`, `tape`, `market`, `strikes`, `now`, `loading`, `error`, `claude`.

New fields, as written in `coord/strategy.md`: `room.strategy`, `room.strategies` (with the three headline numbers
per entry), `room.next_strategy`, `room.backtest`, `room.backtest_status`, and top-level `backtests.assumptions`.

From `room.backtest` I show: `start`, `end`, `return_pct`, `benchmark_pct`, `equal_pct`, `max_drawdown_pct`,
`cagr_pct`, `sharpe`, `trades`, `costs_bps`, the three curves, `benchmark_name`, `equal_name`, `beat_benchmark`,
`beat_equal`, and in the E panel also `benchmark_cagr_pct`, the benchmark and equal-weight drawdowns and Sharpes,
`borrow_pct`, `costs_paid_pct`, `turnover_per_year`, `lagged_return_pct`, `fully_backtested`, `chosen_on` and the
full `note`.

How missing data is handled:

- `strategy` missing or null: the board says "No strategy data" and shows `room.style` only.
- `strategies` missing or empty: the picker opens and says there is nothing to choose yet.
- `backtest` null: the board says "No backtest yet", or "Backtest running" / "Backtest failed" from `backtest_status`.
- Any single null number is shown as "n/a". A curve with fewer than two points is not drawn.
- I never compute a return, drawdown or Sharpe myself. Every number on screen is one the server sent.
- The chart uses a log scale, and says so, when one line ends more than four times above another (the Tech
  equal-weight line). The number at the end of each line is the curve's last value as sent.
- A strategy that lost says so on the wall in red ("Lost to SPY · lost to holding the same stocks"), from the
  server's own `beat_benchmark` and `beat_equal` flags.

## What I send

- `POST /api/hit {"id": "<person id>"}`: unchanged.
- `POST /api/strategy {"room": "<room id>", "strategy": "<strategy id>"}` after the owner picks and confirms.
  On 200 I show `next_strategy` from the reply. On another status I show `detail` as plain text. On 405, or 404
  with `{"detail": "Not Found"}` (a server without the route), I show "This server cannot change strategies yet".

## Requests for the strategy agent

All answered. Kept here for the record.

1. `rules` length: fine as built (4 to 6 rules, at most 110 characters). All of them fit on the wall board.
2. Headline numbers per choice: used in the picker.
3. `benchmark_name`, `equal_pct`, `equal_curve`: used. `equal_name` too.
4. Port 8061: used for every browser test.

## Answered question

Theses and targets are filled under every strategy and are empty for about two minutes after a switch. The pit
display shows "no call" for a chip with no thesis, and the whiteboard shows "no call yet".

## How I tested without touching 8060

- Every browser test ran against 8061, directly or through my own relay on 8062
  (a small script in my scratch folder, not in this repo, now stopped). The relay passed `/api/*` to 8061 and could
  strip the strategy fields, null them, or drop the connection, so I could test missing fields and an outage.
- I never started, stopped or posted to anything on 8060. My only contact with it was two GETs and an `lsof` at
  about 11:46 to 11:48, while it was still up.
- Punches and strategy switches were made on 8061 only. I fired one person there (Priya, Tech long trader, now Ivy)
  and left Oil & Gas on the strategy it had (one switch made and then cancelled).

## Log

- Created `static/3d/` with Three.js 0.170.0 vendored. Read `coord/strategy.md` (format only, server unchanged).
- Milestone 1: one room, live staff, walking, collision, hands, crosshair. Checked on 8061.
- Read `coord/strategy.md` again: 8061 up with all new fields. Switched the chart to a log scale for wide ranges.
- Milestone 2: three rooms, glass walls with doorways, E screens, punching, strikes, firing, new hire. Checked on 8061.
- Milestone 3: strategy boards and the picker with confirm. Switch and cancel both checked on 8061.
- Milestone 4: ticker, pit display and fill pop-ups, sound, head turns, frame-rate guard, drag-to-look fallback.
- Added the "3D" link to `static/index.html` (one line). The 2D view still loads and draws on 8061.
- Read `coord/strategy.md` a last time: no open questions. Added the beat/lost verdict line it asked to be shown.
- Last fix: if the browser ignores the mouse-capture request without an error, two failed tries now switch to
  drag-to-look and click-to-punch. Checked on 8061 with real clicks. Relay on 8062 stopped. Nothing is waiting on
  the strategy agent.

## Added later: the risk officer, the idea lab, scorecards and the report (the strategy agent's six requests)

All six are done in `static/3d/` and checked in a browser. Nothing is committed.

1. **Report link:** "Daily report" in the 3D top bar and on the start card, "Report" on the 2D page. Both open
   `/report` in a new tab, because the report page has no link back.
2. **Risk, Quant and Skeptic lines:** each new one appears at the top left of the 3D view for 18 seconds. The feed
   only holds about a minute, so the page also keeps the last 30 it has seen and lists them in the two new panels.
3. **Idea lab board:** on the front wall of every room, right of the strategy board (the same board in all three,
   from top-level `lab`). It shows status, ideas tested, the latest idea, its verdict and the reason. E opens a panel
   with every recent idea, the survivors, the paper sleeves (with `lab.note`, always) and what the lab said.
4. **Scorecard:** on a person's panel under their screen: right, wrong, waiting, passed, hit rate, basis points,
   streak and the last scored calls. A null `hit_pct` reads "too early: N of the 5 judged calls it needs", never 0%.
5. **Strategy board:** `no_risk_return_pct` sits beside `return_pct` on the wall ("No risk officer") and in the
   panel, with the no-risk worst drop and Sharpe. A pending switch now reads "after the next market day's prices
   arrive, not on the next pass", with the `next_strategy_from` date. Lab ideas in the list are marked.
6. **Links to the 2D view** are now `href="/2d"`.

Also added, from the same data: a risk officer board on the front wall of every room, left of the strategy board
(`room.risk`: cut or no cut, its sentence, forecast swing before and after, drawdown, flags). E opens a panel that
adds its actions, the room's costs from `fund.rooms[id].costs` and what it said. The strategy panel lists
`room.record` by strategy.

Missing data: each of `lab`, `room.risk`, `people[].card`, `room.record`, `no_risk_*` and `next_strategy_from`
can be absent or null. The boards and panels then say so ("The server sent no ...") and show no number.

How it was tested: my own floor on 8063 (`NO_CLAUDE=1 NO_LAB=1`, temporary `DATA_DIR`, now stopped) for movement,
collision, E, punching, frame rate and errors; made-up data labelled TEST, injected in the page only, for a cut, a
refusal, survivors, sleeves and scored calls; the new fields stripped and nulled; and 8061 read-only for the real
lab ideas and real Quant and Skeptic lines. I sent nothing to 8061: no punches, no strategy picks.

Not seen with real data: a real risk cut or refusal, a real survivor or sleeve, and a scorecard with scored calls
(none existed yet on either server).

## Added later: the 3D view simplified (the owner asked for less on screen)

Same data, less of it showing at once. Nothing the server sends was dropped: the long parts moved behind one key.

- **Always on screen:** fund value, P&L, "Paper only", and links to the report and the 2D view. The keys bar, the
  sparkline, the Claude tag and the room status line are gone. The room's name shows for 4 seconds when you walk in.
  Hints fade after a few seconds. H brings back the start card as the list of keys (it also says if Claude is on).
- **Wall boards:** a headline and a few numbers each. Strategy: name, return against the benchmark, the no-risk
  and equal-hold returns, the verdict and the chart. Risk: cut or no cut and its sentence. Lab: ideas tested,
  survivors, the latest idea and why it was killed. Rules and the rest are behind E.
- **E panels:** each opens short. D shows the rest (rules, chart, full backtest table, note, assumptions, every lab
  idea, sleeves with `lab.note`, scored calls, what Risk and the lab said). D again hides it.
- Risk, Quant and Skeptic lines still pop up top left, now two at most, for 10 seconds.

Checked on my own floor on 8063 (stopped again) and read-only on 8061: movement, collision, E, D, H, punching,
missing and null fields, 120 fps, no console errors. Not committed.

## Added later: the 3D view works on a plain website, from a recording (the owner asked for a public copy)

The owner wants to put the floor on their website so anyone can walk it and punch desks. They chose "each visitor
gets their own copy", not one shared live floor. No server file was changed.

- `static/3d/` is now a folder that can be uploaded as it is. On the fund's own server nothing changes: the page
  still polls `/api/state` and posts punches and strategy picks.
- `js/net.js` decides where data comes from. A server that answers `/api/state` with rooms is live. A site with no
  such address (a 404, or HTML) plays `demo/session.json`. `?demo` and `?live` force one or the other. A server
  that answers with a 5xx stays live, so the owner is never shown a recording as if it were today.
- `demo/session.json` is 12 minutes of `/api/state` from 8061 (31 Dec 2026, evening, market closed, so it has no
  fills and no Risk, Quant or Skeptic lines). It is the first state plus what changed each second (`js/patch.js`),
  656 KB. `claude_spend` is left out. `demo/report.html` is `/report` as the server wrote it, which does include
  its "Claude spend" table.
- `dev/record_demo.mjs` makes a new recording. It sends GET requests only:
  `node static/3d/dev/record_demo.mjs --from http://127.0.0.1:8060 --seconds 600`
- In a recording, punches are scored in the browser by the same rules as `hit()` and `replace()` in app.py: a red
  desk takes a strike, three strikes fire it, a new hire walks in 5.5 seconds later with an empty scorecard and
  cannot be struck for 90 seconds. The lines are the no-Claude lines from app.py. If those rules, lines or spare
  names change in app.py, `js/net.js` needs the same change. Nothing is sent and a reload resets it.
- In a recording the page says "Recorded <date>" at the top and on the start card, the 2D links are removed, the
  report link opens the saved copy, and the strategy panel lists the strategies but does not offer a switch.

Checked from a plain file server with no API (root and a subfolder), with `?demo` on 8061 (no API request made),
live on my own 8063 floor (punch, strategy pick, server away for 6 seconds) and read-only on 8061. 120 fps, no
console errors. Not committed.
