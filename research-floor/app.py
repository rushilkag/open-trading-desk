#!/usr/bin/env python3
"""Fund Floor: a walkable pixel-art office running a $1,000,000 paper fund.

  ./run.sh        then open http://127.0.0.1:8060  (first-person 3D view; the 2D view is at /2d, the daily report at /report)

Three rooms, five people each: two researchers, a long trader, a short trader and a Managing
Director. They research the room's six stocks with real Yahoo Finance data (research.py), then
trade a paper book (fund.py). You are the owner: walk around, read their screens, hit the desks
that are losing money. Three strikes and that desk gets a new hire.

People talk to each other: every line on a stock is added to the room's transcript (`talk`), and the next speaker
answers what was said before. With a Claude key each turn is one call that is shown the transcript; without one the
rule-based lines address the previous speaker. Talk never changes a trade: the strategy has decided before anyone speaks.

The book researcher can look things up on the floor's terminal (news.py): headlines, earnings dates, macro prices and
a price summary. Each stock is looked up once a day and the result is reused. With a Claude key the researcher chooses
what to look up; without one the latest headlines are shown. Lookups are for talk only and never reach a strategy.

Each room runs one strategy from strategies.py. The owner can pick another (POST /api/strategy). It starts with the
first decision made on the newest close the owner could have seen when picking, and never on an earlier one, so a
pick made after looking at today's prices cannot trade at yesterday's close. backtest.py tests every strategy on past
prices in a separate process.

What one pass does, in this order (run_pass): the room pays for the nights its shorts were borrowed, is valued at the
decision close, the strategy sets its targets and the risk officer (risk.py) may shrink them, the calls are written
in the scorecards (scorecards.py), the people talk, and the book trades to the targets and pays the trading cost.

  scorecards   every call is written down once per close and scored only with later closes. Each person has a card,
               and their own record is in their notes and on their monitor when they speak
  risk         the risk officer's review is on the room, in the feed when it cuts, and on the MD's monitor
  costs        the same trading cost and short borrow the backtests assume (backtest.COST_BPS, backtest.BORROW_PCT)
  idea lab     lab.py tests one new rule at a time in its own low-priority process. Code kills most of them. A survivor
               becomes a strategy the owner can pick, and gets a $50,000 paper sleeve that is NOT part of the fund
  live marks   while the US market is open the latest prices mark the book and the tape. They never reach a decision
  report       GET /report is the fund's daily report as one plain page (report.py). GET /api/report is the same as JSON

No hindsight: a decision reads data["prices"] cut at the prior close (finished(): the newest market date is cut off
every stock, by date), fills at that close, and is valued at the latest price. The scorecards, the risk officer, the
costs and the incubator are all handed that same cut. Company figures are dated when they are fetched, and a decision
reads only figures that were already fetched before its close (figures_at). The track record is written at daily
closes only, never at a live mark.

Prices are Yahoo's adjusted closes, so a split or a dividend restates every earlier close. When a finished close
changes between two downloads, the books and the open calls are put in the new series (restated): the fund is worth
what it was, and a dividend shows up as a few more shares.

The book is saved to data/book.json after every change, so the fund keeps its track record
across restarts. A book.json that is there but cannot be read is moved aside at start-up, never written over. FRESH=1 ./run.sh starts again at $1,000,000, with new scorecards and sleeves: the old scorecards.json
and incubator.json are moved aside, never deleted. The lab's list of tested ideas is kept, because its count sets the bar.

Settings (environment): PORT, PACE, FRESH=1, DATA_DIR (where every saved file lives, default ./data),
NO_CLAUDE=1 (never call the API, even with a key), NO_BACKTEST=1 (never start a backtest run), NO_NEWS=1 (never fetch news),
CLAUDE_MODEL (default claude-haiku-5-5), CLAUDE_DAILY_CAP (dollars of Claude calls a day, default 1.00, "none" for no cap),
NO_LAB=1 (never test an idea), LAB_DAILY_TRIALS (ideas a day, default 12), LAB_EVERY_S (seconds between ideas, default 300),
NO_QUOTES=1 (no live marks), QUOTE_REFRESH_S (seconds between live marks, default 30).

Claude writes speech, may choose a terminal lookup, and may propose a rule for the idea lab. It never picks a trade,
a price or a weight, and never decides whether an idea survives. Code decides all of that.

Paper only: there is no broker, no exchange key and no order routing anywhere in this project.
"""
from __future__ import annotations

import atexit
import datetime
import json
import math
import os
import random
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

import agents
import backtest as BT
import fund as F
import lab as L
import news as N
import report as REPORT
import research as R
import risk as K
import scorecards as SC
import strategies as S


def setting(name: str, default: float, least: float = 0.0) -> float:
    """A number from the environment. Anything that is not a number, or is below `least`, is the default."""
    try:
        x = float(os.environ.get(name, ""))
    except ValueError:
        return default
    return x if math.isfinite(x) and x >= least else default


ROOT = Path(__file__).resolve().parent
PACE = float(os.environ.get("PACE", "1.0"))          # 2.0 = twice as slow, 0.5 = twice as fast
PRICE_REFRESH_S, INFO_REFRESH_S = 15 * 60, 6 * 3600
QUOTE_REFRESH_S = setting("QUOTE_REFRESH_S", 30.0, least=5.0)      # live marks while the US market is open
NAMES = ["Maya", "Leo", "Priya", "Sam", "Nora", "Kai", "Iris", "Omar", "Zoe", "Ravi", "Lena", "Theo", "Ana", "Jude", "Mira"]
ROLES = [("tape", "Tape researcher"), ("book", "Book researcher"), ("long", "Long trader"), ("short", "Short trader"),
         ("md", "Managing Director")]
SHAME_LINES = ["I see the P&L. I'm back on it.", "Don't. I know. The book is wrong and that's on me.",
               "Fine. I'll redo the name from scratch.", "That one's on my screen. I'll fix the position."]
OK_LINES = ["I'm green. Hit the desk that's bleeding.", "My sheet is fine. Check the tape.", "Save it. Look at the blotter."]
FIRED_LINES = ["Three strikes. I'll clear my desk.", "Understood. My badge is on the desk.", "It was the book, not me. I'm going."]
FIRST_DAY_LINES = ["It's my first day. That book isn't mine yet.", "I just got here. Give me one pass."]
SPARE_NAMES = ["Ivy", "Max", "Noor", "Eli", "Uma", "Rex", "Gia", "Abe", "Lux", "Kit", "Roz", "Dov", "Mei", "Sol", "Tess", "Hank",
               "Bea", "Cy", "Fern", "Gus", "Lola", "Ned", "Opal", "Pax", "Quinn", "Rae", "Sid", "Tova", "Vic", "Wren"]
STRIKES, GRACE_S = 3, 90            # hits on a red desk before it is replaced; seconds a new hire cannot be shamed
DATA_DIR = Path(os.path.abspath(Path(os.environ.get("DATA_DIR") or ROOT / "data").expanduser()))   # one folder, whatever folder a helper starts in
STATE_FILE = DATA_DIR / "book.json"
BACKTEST_FILE = DATA_DIR / "backtests.json"
BACKTEST_MAX_AGE_S = 7 * 86400       # saved backtests older than this are redone in the background
LEDGER_FILE = DATA_DIR / "scorecards.json"      # every call and every day (scorecards.py). Opened in __main__ only
LAB_FILE = DATA_DIR / "lab.json"                # every idea the lab has tested. Written by lab.py's own process, only read here
LAB_HISTORY = DATA_DIR / "history.pkl"          # lab.py's price cache for the day
INCUBATOR_FILE = DATA_DIR / "incubator.json"    # the survivors' paper sleeves
TRACK_ROWS = 60                      # days of the track record sent with /api/state
BASIS_ROWS = 260                     # finished closes compared with the last download, to notice a restated price series
# Company figures fetched before this New York time may be read by a decision on that day's close. Why 13:00: it is
# the earliest the US market ever closes (its half days), so on every market day the figures were there before the close.
FIGURES_CUTOFF = datetime.time(13, 0)
KEEP_FIGURES = 10                    # dated sets of figures kept per stock, one per date. Why: a long weekend is five days
RETRY_FIRST_S = 60                   # after a price download that failed or came back short, wait this long, then twice as
RETRY_MOST_S = 15 * 60               # long each time, up to the usual quarter of an hour. Fixed, so Yahoo is never hammered
PASS_RETRY_S = 20                    # after a pass that broke, the room holds what it has for this long and tries again
HOSTS = ["127.0.0.1", "localhost"]   # the only names this server answers to. A page on another site cannot reach it by name

# ---- the idea lab's settings. The three rules of the incubator were fixed before any sleeve existed and are not tuned ----
LAB_DAILY_TRIALS = int(setting("LAB_DAILY_TRIALS", 12))      # ideas a day. Every idea tested raises the bar for the next one
LAB_EVERY_S = setting("LAB_EVERY_S", 300.0)                  # seconds from one idea's start to the next
LAB_RETRY_S = 1800                   # after a test that did not finish, wait this long, as the backtests do
LAB_SHOW, MENU_SURVIVORS = 8, 3      # trials listed in /api/state; lab survivors on a room's strategy menu, newest first
LAB_YEARS = (pd.Timestamp(L.CHECK[1]) - pd.Timestamp(L.FIT[0])).days / 365.25
LAB_ROOM, LAB_COLOR = "Idea lab", "#8a63d2"                  # where a lab line in the feed says it is from
SLEEVE_START = 50_000.00             # each survivor's paper sleeve. Why: 5% of the fund, enough for whole shares in every room
STRIKE_DAYS = 20                     # market days in one check of a sleeve. Why: about a month, the scorecards' longest horizon
SLEEVE_STRIKES = 3                   # strikes that close a sleeve. Why: the same three strikes that replace a desk
KEEP_SLEEVE_ROWS = 400
SLEEVE_NOTE = (f"Each sleeve is ${SLEEVE_START:,.0f} of PAPER money and is NOT part of the fund's ${F.START_AUM:,.0f}. A sleeve gets a strike "
               f"each time it ends a full {STRIKE_DAYS} market days behind holding the same stocks equally with as much money in the market "
               f"as the sleeve itself had (that line pays no costs), and is closed after {SLEEVE_STRIKES} strikes.")

app = FastAPI(title="Fund Floor")
app.add_middleware(GZipMiddleware, minimum_size=2000)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=HOSTS)
lock = threading.Lock()
save_lock = threading.Lock()         # one writer of book.json at a time. Take it before `lock`, never the other way
data = {"prices": {}, "info": {}, "last": {}, "prior": {}, "day": {}, "prices_at": 0.0, "info_at": 0.0, "error": None}
data_lock = threading.Lock()         # held while new prices or live quotes are put into `data`, so the two never interleave
figures: dict[str, list[dict]] = {}  # stock -> its dated sets of company figures, oldest first (take_info, figures_at)
feeds = {"fails": 0, "next_at": 0.0}     # price downloads that failed in a row, and when the next try is allowed
helpers: list[subprocess.Popen] = []     # backtest.py and lab.py processes this server started and has not seen end
feed: list[dict] = []
FUND = F.Fund(list(R.ROOMS))
LEDGER = SC.Ledger()                 # memory only until __main__ opens the one in DATA_DIR. Importing this file writes nothing
track = {"performance": LEDGER.performance(), "rows": []}
rooms: dict[str, dict] = {}
for n, (rid, cfg) in enumerate(R.ROOMS.items()):
    rooms[rid] = {"id": rid, "name": cfg["name"], "color": cfg["color"], "style": cfg["style"], "tickers": cfg["tickers"],
                  "current": None, "phase": "waiting for data", "pass": 0, "theses": {}, "sparks": {}, "targets": {},
                  "strategy": S.get(S.DEFAULT).describe(), "strategies": [{**x, **BT.HEADLINE_NONE} for x in S.menu()],
                  "next_strategy": None, "next_strategy_from": None, "backtest": None, "backtest_status": "missing",
                  "figures": {}, "error": None,
                  "talk": {"topic": None, "turns": []}, "lookups": {}, "risk": None, "record": {},
                  "people": [{"id": f"{rid}-{role}", "name": NAMES[n * 5 + k], "role": role, "title": title, "place": "desk",
                              "activity": "waiting for data", "bubble": "", "bubble_at": 0.0, "shame": 0, "score": 0.0,
                              "flinch_until": 0.0, "hires": 0, "out_until": 0.0, "joined_at": 0.0, "reply_to": None,
                              "card": LEDGER.card(NAMES[n * 5 + k], role, rid),
                              "screen": {"title": f"{NAMES[n * 5 + k]} · {title}", "kind": "idle", "ticker": None, "chart": None,
                                         "lines": ["Waiting for market data."], "rows": []}}
                             for k, (role, title) in enumerate(ROLES)]}
money = lambda x: f"{'-' if x < 0 else '+'}${abs(x):,.2f}"


# ---- talking and moving ----
STANDS = {"agree": "Agreed, {name}.", "differ": "I read it differently, {name}.", "flag": "One flag, {name}.", "clear": "No objection, {name}."}
KEEP_TURNS = 12


def open_talk(room: dict, topic: str | None) -> None:
    """Start a new conversation in a room. Whatever was said on the last topic is no longer shown to speakers."""
    with lock:
        room["talk"] = {"topic": topic, "turns": []}
        for p in room["people"]:
            p["reply_to"] = None


def announce(room: str, color: str, who: str, title: str, text: str) -> None:
    """A feed line from someone who is not one of the fifteen people: the owner, the front desk, the risk officer or
    the idea lab. Call with `lock` held."""
    feed.append({"t": time.time(), "room": room, "color": color, "who": who, "title": title, "text": text})
    del feed[:-80]


def say(room: dict, person: dict, text: str, situation: str | None = None, cache: bool = True, ask: str | None = None,
        notes: list | None = None, research=None) -> str:
    """`text` is the rule-based line. With a key set, Claude rewords it; the numbers in it stay the same.

    A line with no `situation` is a turn in the room's conversation: the speaker is shown the turns before it and
    told (`ask`) how to answer them, and the line is then added for whoever speaks next. A line with a `situation`
    is said to the owner (after a hit) and stays out of the conversation. `research`, if given, is used in place of a
    plain reply: it gets the same things and returns the line (see look_up).
    """
    with lock:
        heard = [] if situation else list(room["talk"]["turns"])
    if agents.enabled():
        who = f"{person['name']}, the {person['title']} in the {room['name']} room, which runs the {room['strategy']['name']} strategy"
        try:
            if situation:
                text = agents.line(who, situation, text, cache)
            else:
                text = (research or agents.reply)(person["role"], who, [str(n) for n in notes or []],
                                                  [(t["who"], t["title"], t["text"]) for t in heard], ask or "Tell the room this.", text, cache)
        except Exception:                                    # talk is never worth a pass: the rule-based line is said instead
            pass
    with lock:
        to = heard[-1] if heard and heard[-1]["id"] != person["id"] else None
        person["bubble"], person["bubble_at"], person["reply_to"] = text, time.time(), to and to["id"]
        if not situation:
            room["talk"]["turns"].append({"t": time.time(), "id": person["id"], "who": person["name"], "title": person["title"],
                                          "text": text, "to": to and to["id"]})
            del room["talk"]["turns"][:-KEEP_TURNS]
        feed.append({"t": time.time(), "room": room["name"], "color": room["color"], "who": person["name"],
                     "title": person["title"], "text": text, "to": to and to["who"]})
        del feed[:-80]
    return text


def setp(person: dict, place: str, activity: str) -> None:
    with lock:
        if time.time() >= person["out_until"]:              # someone being walked out ignores the room's schedule
            person["place"], person["activity"] = place, activity


# ---- saving: the book, the equity history and each desk's name and strikes ----
def save_state() -> None:
    """Write the book, the staff and the strategy choices in one step. One thread at a time (save_lock): the room
    threads, the price refresh and the owner's clicks all save, and two of them must never share the temporary file."""
    try:
        with save_lock:
            with lock:
                staff = {p["id"]: {"name": p["name"], "shame": p["shame"], "hires": p["hires"]} for r in rooms.values() for p in r["people"]}
                chosen = {rid: {"active": r["strategy"]["id"], "next": r["next_strategy"], "next_from": r.get("next_strategy_from")}
                          for rid, r in rooms.items()}
            STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
            tmp = STATE_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps({"version": 2, "saved_at": time.time(), "fund": FUND.to_dict(), "staff": staff, "strategies": chosen}))
            tmp.replace(STATE_FILE)
    except OSError:
        pass                                                 # a read-only folder just means no track record is kept


def load_state() -> bool:
    """Load the saved book, staff and strategy choices. A lab strategy named in it must already be registered
    (read_lab), or the room falls back to the default."""
    global FUND
    try:
        d = json.loads(STATE_FILE.read_text())
        FUND = F.Fund.from_dict(d["fund"], list(R.ROOMS))
    except (OSError, ValueError, KeyError, TypeError):
        return False
    for r in rooms.values():
        for p in r["people"]:
            saved = d.get("staff", {}).get(p["id"])
            if saved:
                p.update(name=str(saved["name"]), shame=int(saved["shame"]), hires=int(saved["hires"]))
                p["screen"]["title"] = f"{p['name']} · {p['title']}"
    chosen = d.get("strategies")                             # missing in books saved before strategies existed
    with lock:
        for rid, r in rooms.items():
            c = chosen.get(rid) if isinstance(chosen, dict) else None
            active, nxt = (c.get("active"), c.get("next")) if isinstance(c, dict) else (None, None)
            r["strategy"] = S.get(active if active in S.STRATEGIES else S.DEFAULT).describe()
            r["next_strategy"] = nxt if nxt in S.STRATEGIES and nxt != r["strategy"]["id"] else None
            since = c.get("next_from") if isinstance(c, dict) else None          # missing in books saved before picks were dated
            r["next_strategy_from"] = since if r["next_strategy"] and isinstance(since, str) else None
        show_backtests()
    refresh_cards()
    return True


def open_book() -> str:
    """Load the saved book at start-up. Returns "loaded", "new" when there is no file, or "set aside" when a file is
    there and cannot be read as a book: it is moved out of the way under a new name, so that the first save of the
    new fund can never write over the only copy of the old one."""
    global FUND
    if not STATE_FILE.exists():
        return "new"
    try:
        if load_state():
            return "loaded"
    except Exception:                                        # a book with a damaged staff list is as unreadable as any other
        pass
    FUND = F.Fund(list(R.ROOMS))
    moved = set_aside(STATE_FILE, "unreadable")
    print(f"{STATE_FILE} could not be read as a saved book. " + ("It was moved aside, not deleted, and the fund starts again."
                                                                 if moved else "It could not be moved aside either."))
    return "set aside"


def set_aside(path: Path, tag: str) -> bool:
    """Move a file out of the way under a name no earlier copy has, instead of deleting or overwriting it."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    for k in range(1, 100):
        to = path.with_name(f"{path.name}.{tag}-{stamp}" + (f"-{k}" if k > 1 else ""))
        if not to.exists():
            try:
                path.replace(to)
                return True
            except OSError:
                return False
    return False


def screen(person: dict, kind: str, ticker: str | None = None, chart: list | None = None, lines: list | None = None,
           rows: list | None = None) -> None:
    with lock:
        person["screen"] = {"title": f"{person['name']} · {person['title']}", "kind": kind, "ticker": ticker, "chart": chart,
                            "lines": lines or [], "rows": rows or []}


def nap(seconds: float) -> None:
    time.sleep(seconds * PACE * random.uniform(0.85, 1.2))


# ---- scorecards: who called what and whether they were right. Every figure comes from scorecards.Ledger ----
def refresh_cards() -> None:
    """Copy each person's card, each room's record and the fund's track record out of the ledger, so /api/state only
    reads them from memory. Call it after anything that changes the ledger or who sits where, without `lock` held."""
    cards = {p["id"]: LEDGER.card(p["name"], p["role"], rid) for rid, r in rooms.items() for p in r["people"]}
    records = {rid: LEDGER.room_record(rid) for rid in rooms}
    performance, rows = LEDGER.performance(), LEDGER.track()[-TRACK_ROWS:]
    with lock:
        for rid, r in rooms.items():
            r["record"] = records[rid]
            for p in r["people"]:
                p["card"] = cards[p["id"]]
        track.update(performance=performance, rows=rows)


def call_sheet(room: dict, decision: S.Decision, view: S.View) -> list[dict]:
    """The room's calls on one close as the ledger takes them, with who sat at each desk. The price is the decision
    close itself, so a call is always scored from the price it was made at."""
    who = {p["role"]: p["name"] for p in room["people"]}
    return [{"ticker": t, "stance": th["stance"], "weight": th["weight"], "price": float(view.close(t)[-1]),
             "tape_score": th["notes"]["trend"]["score"], "book_stand": th["desk"]["book"]["stand"], "risk": th["risk"], "people": who}
            for t, th in decision.theses.items()]


def memory_of(room: dict, person: dict, ticker: str) -> list[str]:
    """What this person remembers before speaking about a stock: their own record, as the ledger words it."""
    return LEDGER.memory(person["name"], person["role"], room["id"], ticker)


def record_clause(lines: list[str], ticker: str) -> str:
    """' On AAPL I am 3 of 4.' when the memory lines hold a record on the stock, and nothing when they do not.
    The two numbers are the ledger's own, moved from "you are" to "I am"."""
    start = f"On {ticker} you are "
    hit = next((x for x in lines if x.startswith(start)), None)
    return f" On {ticker} I am {hit[len(start):]}" if hit else ""


def with_record(text: str, lines: list[str], ticker: str) -> str:
    """The tape researcher's rule-based line, with their record on the stock added in a short clause when one exists."""
    clause = record_clause(lines, ticker)
    return (text if text.endswith(".") else text + ".") + clause if clause else text


def finished(prices: dict) -> dict:
    """The same prices with the newest market date cut off: every frame ends on or before SPY's second-newest date.

    This is the cut every decision, every score and every sleeve is handed. It is made by date and not by counting
    rows, so a stock whose newest row came late, or came before SPY's, is cut at the same day as all the others and
    can never show a decision a close from after its date. Without SPY's dates each frame loses its newest row."""
    spy = prices.get(R.BENCH)
    if spy is None or len(spy) < 2:
        return {t: d.iloc[:-1] for t, d in prices.items()}
    day = spy.index[-2]
    return {t: d.loc[:day] for t, d in prices.items()}


def closes_on(prices: dict, day) -> dict[str, float]:
    """Each symbol's last daily close dated on or before `day`. A symbol with no row by then is left out."""
    cut = {t: d["Close"].loc[:day] for t, d in prices.items()}
    return {t: float(c.iloc[-1]) for t, c in cut.items() if len(c)}


def day_row(prices: dict, day) -> tuple:
    """The fund at one date's daily closes, as scorecards.Ledger.record_day takes it. Rounded as the snapshot is."""
    closes = closes_on(prices, day)
    with FUND.lock:
        navs = {rid: round(FUND.value_at(rid, closes), 2) for rid in FUND.rooms}
    return str(day.date()), round(sum(navs.values()), 2), navs, closes.get(R.BENCH)


def record_today(prices: dict | None = None) -> None:
    """Write the newest row of the track record: the fund at the daily closes of SPY's newest date.

    Daily closes only, each stock's last one on or before that date. A live mark is never written, and a stock
    whose row runs a day ahead of SPY's cannot put tomorrow's price under today's date. The ledger overwrites its
    newest row until the next date appears, so a day's row ends at that day's last download. When the next date does
    appear, the day before it is first written once more at its finished closes, in case the server stopped while
    that day was still in progress. Valuation only: nothing here reaches a decision."""
    prices = data["prices"] if prices is None else prices
    spy = prices.get(R.BENCH)
    if spy is None or not len(spy):
        return
    rows = LEDGER.track()
    if len(spy) > 1 and rows and rows[-1]["date"] == str(spy.index[-2].date()):
        LEDGER.record_day(*day_row(prices, spy.index[-2]))
    LEDGER.record_day(*day_row(prices, spy.index[-1]))


def keep_score(prices: dict) -> None:
    """After a price refresh: score every call that now has a later close, and write today's row of the track record.

    Only finished closes are scored, the same cut the strategies see (finished), because the newest row can be a day
    still in progress."""
    LEDGER.score(finished(prices))
    record_today(prices)
    refresh_cards()


# ---- scores ----
def score_room(room: dict, snap: dict) -> None:
    """MD: room P&L. Traders: P&L of their side of the book. Researchers: how yesterday's calls did today, in basis points."""
    book = snap["rooms"][room["id"]]
    calls = sum((1 if th["stance"] == "LONG" else -1 if th["stance"] == "SHORT" else 0) * data["day"].get(t, 0.0)
                for t, th in room["theses"].items()) * 10_000
    side = lambda sign: sum(p["pnl"] for p in book["positions"] if p["qty"] * sign > 0)
    for p in room["people"]:
        p["score"] = round({"md": book["pnl"], "long": side(1), "short": side(-1)}.get(p["role"], calls), 2)
        p["score_text"] = money(p["score"]) if p["role"] in ("md", "long", "short") else f"{p['score']:+.0f} bp on calls"
        p["red"] = p["score"] < 0 or (book["pnl"] < 0 and p["role"] in ("md", "long", "short"))


def book_screens(room: dict) -> None:
    """The traders' blotters and the MD's P&L screen. The MD's also shows what the risk officer did and the costs paid."""
    snap = FUND.snapshot()
    book, (_, _, long_t, short_t, md) = snap["rooms"][room["id"]], room["people"]
    head = [["Room NAV", f"${book['nav']:,.2f}"], ["Cash", f"${book['cash']:,.2f}"], ["Room P&L", money(book["pnl"])]]
    for trader, sign in ((long_t, 1), (short_t, -1)):
        pos = [p for p in book["positions"] if p["qty"] * sign > 0]
        tg = [(t, w) for t, w in room["targets"].items() if w * sign > 0]
        screen(trader, "blotter", lines=([f"{'Long' if sign > 0 else 'Short'} book: {len(pos)} positions, "
                                          f"${sum(abs(p['value']) for p in pos):,.0f} gross."] if pos else
                                         [f"No {'long' if sign > 0 else 'short'} calls from this room, so nothing on."]) + memory_of(room, trader, "")[:1],
               rows=head + [[f"{p['ticker']}  {p['qty']:+,} @ {p['avg']:,.2f}", f"mark {p['mark']:,.2f}  {money(p['pnl'])}"] for p in pos]
               + [[f"Target {t}", f"{w * 100:+.1f}% of NAV"] for t, w in tg])
    risk, paid = room["risk"], book["costs"]
    screen(md, "pnl", lines=[f"{room['name']} book, running {room['strategy']['name']}. Marked at the latest close."]
           + ([risk["say"]] + risk["flags"] if risk else []) + memory_of(room, md, "")[:1],
           rows=head + [["Gross exposure", f"${book['gross']:,.0f}"], ["Costs paid", f"${paid['trading'] + paid['borrow']:,.2f}"],
                        ["Trading costs", f"${paid['trading']:,.2f}"], ["Short borrow", f"${paid['borrow']:,.2f}"]]
           + [[f"{p['ticker']}  {p['qty']:+,}", money(p["pnl"])] for p in book["positions"]])


# ---- data ----
def restated(prices: dict) -> dict[str, float]:
    """Notice a restated price series and put the books in it. Returns {ticker: factor} for what moved.

    Yahoo's closes are adjusted: after a split or a dividend every earlier close of that stock is a different number.
    A book that kept its old share count would be worth something else overnight for no reason, and a call written
    at the old price would be scored against the new ones. So each download's finished closes are compared with the
    last one's (fund.Fund.rebase). What moved is restated in the fund, in every sleeve and in the calls still open
    (scorecards.Ledger.restate), and said once in the feed. Finished closes only, so nothing here sees a new price."""
    closes = {t: {str(i.date()): float(c) for i, c in d["Close"].iloc[-BASIS_ROWS:].items()} for t, d in finished(prices).items() if len(d)}
    moved = FUND.rebase(closes)
    with inc_lock:
        for book in sleeve_funds.values():
            book.rebase(closes)
    if moved:
        LEDGER.restate(moved, R.BENCH)
        with lock:
            announce("Fund", "#8a8f98", "Back office", "Price data", f"Yahoo restated the prices of {', '.join(sorted(moved))} after a split or a "
                     "dividend. The shares held and the calls still open were put in the new prices. What the fund is worth did not change.")
    return moved


def take_prices(p: dict) -> None:
    """New daily prices from Yahoo: put the books in the new series if it was restated, mark the book at the latest
    close, save it, score the calls that now have a later close, write the day's row of the track record and step
    the incubator."""
    with data_lock:
        restated(p)
        data["last"] = {t: float(d["Close"].iloc[-1]) for t, d in p.items()}
        data["prior"] = {t: float(d["Close"].iloc[-2]) for t, d in p.items()}
        data["day"] = {t: data["last"][t] / data["prior"][t] - 1 for t in p}
        FUND.mark(data["last"], prev=data["prior"])
        save_state()
        data["prices"], data["prices_at"], data["error"] = p, time.time(), None
    keep_score(p)
    step_incubator(p)


def wait_text(seconds: float) -> str:
    return f"{seconds / 60:g} minute{'' if seconds == 60 else 's'}" if seconds >= 60 else f"{seconds:g} seconds"


def refresh_prices(now: float | None = None, load=None) -> bool:
    """One try at the daily prices, if one is due. True when new prices were taken.

    A download that fails, or comes back with too few symbols to run on, is said in plain words in data["error"]
    (shown on the page) and tried again after RETRY_FIRST_S, then twice as long each time, up to RETRY_MOST_S. A full
    answer clears the message and the count. An answer with some symbols missing is used, and says which room waits."""
    now = time.time() if now is None else now
    if now - data["prices_at"] <= PRICE_REFRESH_S or now < feeds["next_at"]:
        return False
    wanted = [t for r in R.ROOMS.values() for t in r["tickers"]] + [R.BENCH]
    try:
        p, why = (load or R.load_prices)(), None
    except Exception as e:
        p, why = {}, f"The price download failed ({type(e).__name__}: {str(e)[:120]})."
    if len(p) >= 12 and R.BENCH in p:
        take_prices(p)
        data["prices_at"] = now
        feeds.update(fails=0, next_at=0.0)
        missing = [t for t in wanted if t not in p]
        if missing:
            data["error"] = (f"Yahoo sent no prices for {', '.join(missing)}. The floor runs on the rest, and a room with a stock "
                             "missing waits for it.")
        return True
    feeds["fails"] += 1
    wait = min(RETRY_FIRST_S * 2 ** (feeds["fails"] - 1), RETRY_MOST_S)
    feeds["next_at"] = now + wait
    data["error"] = (f"{why or f'Yahoo sent prices for only {len(p)} of {len(wanted)} symbols.'} "
                     f"{'The floor keeps the prices it has' if data['prices'] else 'The floor has no prices yet'}. Trying again in {wait_text(wait)}.")
    return False


# ---- company figures: every fetch is dated, and a decision reads only what was fetched before its close ----
def usable_from(now: datetime.datetime | None = None) -> str:
    """The first decision close that may read company figures fetched at `now`, as a date.

    Fetched before FIGURES_CUTOFF New York time: that same date, because the figures were there before that day's
    close. Fetched later: the next date. Without time zone data the answer is the day after the UTC date, which is
    never too early."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    try:
        from zoneinfo import ZoneInfo
        t = now.astimezone(ZoneInfo("America/New_York"))
    except Exception:
        return str(now.astimezone(datetime.timezone.utc).date() + datetime.timedelta(days=1))
    return str(t.date() if t.time() < FIGURES_CUTOFF else t.date() + datetime.timedelta(days=1))


def take_info(ticker: str, info: dict, now: datetime.datetime | None = None) -> None:
    """Keep one fetch of a stock's company figures, dated with the first decision close that may read it.

    Yahoo's figures are today's: a price-to-earnings ratio holds today's price. So they are never handed to a
    decision made on an earlier close. One set is kept per date (a later fetch for the same date replaces it), and
    KEEP_FIGURES dates per stock. An empty answer is a failed fetch and replaces nothing."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    with lock:
        data["info"] = {**data["info"], ticker: info or data["info"].get(ticker) or {}}
        if not info:
            return
        day = usable_from(now)
        kept = [x for x in figures.get(ticker, []) if x["usable_from"] != day] + [{"usable_from": day, "fetched_at": now.timestamp(), "info": dict(info)}]
        figures[ticker] = sorted(kept, key=lambda x: x["usable_from"])[-KEEP_FIGURES:]


def figures_at(tickers: list[str], day: str) -> dict[str, dict]:
    """The company figures a decision on the close dated `day` may read: for each stock the newest set that was
    already fetched before that close, and nothing when there is none yet. The company's name is a label, not a
    figure, so a stock with no usable set still gets its name."""
    out = {}
    with lock:
        for t in tickers:
            sets = figures.get(t, [])
            ok = [x for x in sets if x["usable_from"] <= day]
            name = (sets[-1]["info"] if sets else {}).get("shortName")
            out[t] = dict(ok[-1]["info"]) if ok else {"shortName": name} if name else {}
    return out


def figures_used(tickers: list[str], day: str) -> dict[str, str | None]:
    """For each stock, the date its figures became usable, as shown on the room. None: this decision had no figures."""
    with lock:
        return {t: max((x["usable_from"] for x in figures.get(t, []) if x["usable_from"] <= day), default=None) for t in tickers}


def figures_file() -> Path:
    """Where the dated figures are kept: beside the book, wherever that is."""
    return STATE_FILE.with_name("figures.json")


def save_figures() -> None:
    try:
        with lock:
            text = json.dumps(BT._clean({"version": 1, "saved_at": time.time(), "figures": figures}))
        path = figures_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(text)
        tmp.replace(path)
    except OSError:
        pass                                                 # a read-only folder just means the figures are fetched again


def load_figures() -> int:
    """Load the dated figures saved by an earlier run. Returns how many stocks have any. A file that cannot be read
    is ignored: the figures are fetched again, and decisions run without them until a fetch is old enough to use."""
    try:
        saved = json.loads(figures_file().read_text())["figures"]
        good = {str(t): [{"usable_from": str(x["usable_from"]), "fetched_at": float(x["fetched_at"]), "info": dict(x["info"])} for x in sets]
                for t, sets in saved.items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return 0
    with lock:
        figures.clear()
        figures.update({t: sorted(sets, key=lambda x: x["usable_from"])[-KEEP_FIGURES:] for t, sets in good.items() if sets})
        data["info"] = {**{t: dict(sets[-1]["info"]) for t, sets in figures.items()}, **data["info"]}
    return len(figures)


def refresh_info(now: float | None = None, load=None) -> bool:
    """Fetch every stock's company figures when they are INFO_REFRESH_S old, date them (take_info) and save them."""
    now = time.time() if now is None else now
    if now - data["info_at"] <= INFO_REFRESH_S or not data["prices"]:
        return False
    ts = [t for r in R.ROOMS.values() for t in r["tickers"] if t in data["prices"]]
    with ThreadPoolExecutor(4) as pool:                      # room order, so the first room starts first
        for t, i in zip(ts, pool.map(load or R.load_info, ts)):
            take_info(t, i)
    data["info_at"] = now
    save_figures()
    return True


def data_worker() -> None:
    while True:
        try:
            refresh_prices()
            refresh_info()
        except Exception as e:
            data["error"] = f"{type(e).__name__}: {str(e)[:120]}"
        time.sleep(20)


# ---- live marks: the latest price of each symbol while the market is open. They value the book and never reach a decision ----
quotes = {"on": False, "market_open": False, "at": None, "used": 0, "every_s": QUOTE_REFRESH_S, "point": None, "anchor": 0.0}


def market_open(now: datetime.datetime | None = None) -> bool:
    """Is the US stock market in its regular hours: 09:30 to 16:00 New York time, Monday to Friday. Holidays are not
    known here. On one, the quotes simply come back unchanged."""
    try:
        from zoneinfo import ZoneInfo
        t = (now or datetime.datetime.now(datetime.timezone.utc)).astimezone(ZoneInfo("America/New_York"))
    except Exception:                                        # no time zone data on this machine: no live marks
        return False
    return t.weekday() < 5 and datetime.time(9, 30) <= t.time() < datetime.time(16, 0)


def load_quotes() -> dict[str, tuple[str, float]]:
    """The latest price of the 18 stocks and SPY as {ticker: (its date, price)}: today's row only. The one network call here."""
    import yfinance as yf
    tickers = [t for r in R.ROOMS.values() for t in r["tickers"]] + [R.BENCH]
    raw = yf.download(tickers, period="1d", auto_adjust=True, progress=False, group_by="ticker", threads=True)
    out = {}
    for t in tickers:
        try:
            c = raw[t]["Close"].dropna()
            if len(c):
                out[t] = (str(c.index[-1].date()), float(c.iloc[-1]))
        except (KeyError, TypeError, ValueError):
            continue
    return out


def take_quotes(got: dict[str, tuple[str, float]]) -> int:
    """Use live prices to mark the book and the tape. Returns how many were used.

    A quote is used only when it is dated the same day as the newest row the floor already holds for that stock. It
    then stands in for that row's close as the latest price, and for nothing else. data["prices"] and data["prior"]
    are not touched: a decision reads those frames cut at the prior close, so a live mark cannot reach a call."""
    with data_lock:
        prices = data["prices"]
        fresh = {t: float(px) for t, (day, px) in got.items()
                 if t in prices and t in data["prior"] and isinstance(px, (int, float)) and math.isfinite(px) and px > 0
                 and day == str(prices[t].index[-1].date())}
        if not fresh:
            return 0
        last = {**data["last"], **fresh}
        data["last"], data["day"] = last, {t: last[t] / data["prior"][t] - 1 for t in last if t in data["prior"]}
        mark_live(fresh)
        quotes.update(at=time.time(), used=len(fresh))
    return len(fresh)


def mark_live(fresh: dict[str, float]) -> None:
    """Mark the book at live prices. The fund's value line gains one point per price refresh from this, not one every
    few seconds: while the newest point is itself a live one, it is moved instead of another being added."""
    with FUND.lock:
        newest = FUND.history[-1]
        FUND.mark(fresh)
        h = FUND.history
        if h[-1] is not newest:                              # the fund's value moved, so mark() added a point
            if len(h) >= 2 and newest[0] == quotes["point"] and h[-1][0] - quotes["anchor"] < PRICE_REFRESH_S:
                del h[-2]
            else:
                quotes["anchor"] = h[-1][0]
            quotes["point"] = h[-1][0]


def quote_worker() -> None:
    """While the US market is open, fetch only the latest price of each symbol every QUOTE_REFRESH_S. A failure is
    silent: the fifteen-minute refresh in data_worker carries on either way."""
    while True:
        time.sleep(QUOTE_REFRESH_S)
        try:
            quotes["market_open"] = market_open()
            if quotes["market_open"] and data["prices"]:
                take_quotes(load_quotes())
        except Exception:
            pass


# ---- backtests: made by backtest.py in its own process, only ever read here ----
backtests = {"status": "missing", "made_at": None, "rooms": {}, "fund": {}, "assumptions": [], "periods": None, "data_through": None}
lab_ids: list[str] = []              # lab survivors registered as strategies, newest first
holdouts: dict[str, dict] = {}       # survivor id -> its holdout record from the lab, the only backtest a lab idea has


def menu_for(room: dict) -> list[dict]:
    """The strategies on a room's menu: every built-in one, then at most MENU_SURVIVORS lab survivors, newest first.
    A lab idea the room runs, or is about to run, stays on its menu however old it is. Call with `lock` held."""
    mine = [sid for sid in (room["strategy"]["id"], room["next_strategy"]) if sid in lab_ids]
    shown = (mine + [sid for sid in lab_ids if sid not in mine])[:MENU_SURVIVORS]
    built_in = [x for x in S.menu() if not isinstance(S.get(x["id"]), L.SpecStrategy)]
    return built_in + [{"id": sid, "name": S.get(sid).name, "summary": S.get(sid).summary, "lab": True} for sid in shown]


def show_backtests() -> None:
    """Put the saved results on each room: the active strategy's backtest, and headline numbers for every choice.
    A lab survivor's numbers are its holdout record from the lab, for all three rooms together. Call with `lock` held."""
    for rid, room in rooms.items():
        per, sid = backtests["rooms"].get(rid, {}), room["strategy"]["id"]
        rec = lambda x: holdouts.get(x) if x in lab_ids else per.get(x)
        room["backtest"] = rec(sid)
        room["backtest_status"] = ("ready" if sid in holdouts else "missing") if sid in lab_ids else backtests["status"]
        room["strategies"] = [{**x, **BT.headline(rec(x["id"]))} for x in menu_for(room)]


def read_backtests(code: str) -> bool:
    """Load BACKTEST_FILE if it was made by this strategy code. The fund-wide results are kept without their curves."""
    saved = BT.load(BACKTEST_FILE)
    if not saved or saved.get("code") != code:
        return False
    slim = {sid: {k: v for k, v in rec.items() if "curve" not in k} for sid, rec in saved.get("fund", {}).items()}
    with lock:
        backtests.update({k: saved.get(k, backtests[k]) for k in backtests if k not in ("status", "fund")}, status="ready", fund=slim)
        show_backtests()
    return True


def start_helper(script: str, args: list[str], log: Path) -> subprocess.Popen:
    """Start backtest.py or lab.py as a separate process and remember it, so it can be ended with the server.

    It runs at low priority through the system's `nice` where there is one, so it never competes with the floor for
    the processor. Nothing is run in the new process before the program itself: this server has many threads, and
    code run between the fork and the program can hang there."""
    nice = shutil.which("nice")
    with open(log, "ab") as out:
        proc = subprocess.Popen(([nice, "-n", "10"] if nice else []) + [sys.executable, str(ROOT / script), *args], cwd=ROOT, stdout=out, stderr=out)
    helpers[:] = [p for p in helpers if p.poll() is None] + [proc]
    return proc


def stop_helpers() -> int:
    """End every helper process that is still running. Returns how many. Called when the server exits, so a backtest
    or a lab test never carries on writing into the data folder with nobody reading it."""
    running = [p for p in helpers if p.poll() is None]
    for p in running:
        try:
            p.terminate()
        except OSError:
            pass
    helpers.clear()
    return len(running)


def backtest_worker() -> None:
    """Shows saved backtests. If they are missing, a week old or made by older strategy code, runs backtest.py as a
    separate low-priority process, so a run never holds up the floor or /api/state."""
    proc, seen, retry_at, code = None, None, 0.0, BT.fingerprint()
    while True:
        try:
            stamp = BACKTEST_FILE.stat().st_mtime if BACKTEST_FILE.exists() else None
            if stamp != seen:
                seen = stamp
                read_backtests(code)
            fresh = backtests["made_at"] is not None and time.time() - backtests["made_at"] < BACKTEST_MAX_AGE_S
            if proc is not None and proc.poll() is not None:
                proc = None
                if not fresh:                                # it failed, or wrote results for other code: wait before trying again
                    retry_at = time.time() + 1800
                    if backtests["made_at"] is None:
                        backtests["status"] = "failed"
            if proc is None and not fresh and time.time() >= retry_at and os.environ.get("NO_BACKTEST") != "1":
                DATA_DIR.mkdir(parents=True, exist_ok=True)
                proc = start_helper("backtest.py", ["--out", str(BACKTEST_FILE), "--quiet"], DATA_DIR / "backtest.log")
                if backtests["made_at"] is None:
                    backtests["status"] = "running"
            with lock:
                show_backtests()
        except Exception:
            pass
        time.sleep(5)


# ---- the idea lab: lab.py tests one idea at a time in its own process. This file proposes, starts it and reads the result ----
lab = {"status": "off", "trials": 0, "trials_today": 0, "daily_limit": LAB_DAILY_TRIALS, "every_s": LAB_EVERY_S, "luck_bar": None,
       "survivors": [], "recent": [], "incubator": [], "error": None, "note": SLEEVE_NOTE}
lab_trials: list[dict] = []          # every idea the lab has tested, oldest first, without the holdout curves
lab_run = {"proc": None, "next_at": 0.0, "day": "", "starts": 0, "asked": None, "failed": False}
incubator: dict[str, dict] = {}      # survivor id -> its sleeve
sleeve_funds: dict[str, F.Fund] = {}     # survivor id -> the sleeve's own paper book, three rooms like the fund's
inc_lock = threading.RLock()         # guards the two dicts above. Take `lock` first when both are needed, never the other way
KILLED = {"trades": "it hardly ever trades", "fit": "it did not beat holding the same stocks equally on {fit}",
          "check": "it beat holding the stocks on {fit} but not on {check}", "costs": "it only beats holding the stocks while costs stay low",
          "late": "it stops working when the trade is a day late", "luck": "it is no better than luck would be after this many ideas",
          "copy": "it is a strategy the floor already has"}


def local_day(t) -> str | None:
    """The local date of a saved time, or None when it is not a time."""
    return time.strftime("%Y-%m-%d", time.localtime(t)) if isinstance(t, (int, float)) and not isinstance(t, bool) else None


def trials_on(day: str) -> int:
    return sum(local_day(t.get("tested_at")) == day for t in lab_trials)


def _sharpe(trial: dict, key: str):
    part = trial.get(key)
    return part.get("sharpe") if isinstance(part, dict) else None


def sleeve_row(s: dict) -> dict:
    """One sleeve as /api/state and the report show it."""
    gain = lambda x: round((x / s["start"] - 1) * 100, 2)
    scaled = s.get("fair") is not None                       # sleeves opened before the comparison was scaled have no such line yet
    return {"id": s["id"], "name": s["name"], "status": s["status"], "opened": s["opened"], "start": s["start"], "value": round(s["value"], 2),
            "return_pct": gain(s["value"]), "equal_pct": gain(s["equal_value"]), "fair_pct": gain(s["fair_value"]) if scaled else None,
            "behind": s["value"] < (s["fair_value"] if scaled else s["equal_value"]),
            "strikes": s["strikes"], "max_strikes": SLEEVE_STRIKES, "days": s["days"],
            "days_to_next_check": STRIKE_DAYS - (s["block"] or {"days": 0})["days"] if s["status"] == "open" else None,
            "last_step": s["last_step"], "marked": s["marked"], "closed_on": s["closed_on"], "checks": s["checks"][-6:]}


def show_lab() -> None:
    """Refresh what /api/state says about the lab from what is in memory. Call with `lock` held."""
    years = next((t["years"] for t in reversed(lab_trials) if isinstance(t.get("years"), (int, float)) and t["years"] > 0), LAB_YEARS)
    with inc_lock:
        sleeves = [sleeve_row(s) for s in incubator.values()]
    status = {s["id"]: s["status"] for s in sleeves}
    brief = lambda t: {"id": t["id"], "name": t.get("name"), "summary": t.get("summary"), "by": t.get("proposed_by"), "tested_at": t.get("tested_at")}
    survivors = []
    for t in sorted((t for t in lab_trials if t["id"] in lab_ids), key=lambda t: lab_ids.index(t["id"])):
        h = t.get("holdout") if isinstance(t.get("holdout"), dict) else {}
        survivors.append({**brief(t), **{k: h.get(k) for k in ("start", "end", "return_pct", "benchmark_pct", "equal_pct", "max_drawdown_pct",
                                                                "sharpe", "beat_benchmark", "beat_equal")}, "sleeve": status.get(t["id"])})
    lab.update(trials=len(lab_trials), trials_today=trials_on(time.strftime("%Y-%m-%d")), daily_limit=LAB_DAILY_TRIALS,
               luck_bar=round(L.luck_bar(len(lab_trials) + 1, years), 2), survivors=survivors, incubator=sleeves,
               recent=[{**brief(t), "verdict": t.get("verdict"), "killed_by": t.get("killed_by"), "reason": t.get("reason"),
                        "fit_sharpe": _sharpe(t, "fit"), "check_sharpe": _sharpe(t, "check"),
                        "equal_fit_sharpe": _sharpe(t, "equal_fit"), "equal_check_sharpe": _sharpe(t, "equal_check")}
                       for t in lab_trials[-LAB_SHOW:][::-1]])


def read_lab() -> dict:
    """Load LAB_FILE, register every survivor as a strategy the owner can pick, open a sleeve for each, and refresh
    what /api/state shows about the lab. Returns the lab as loaded. lab.py's own process is the only writer of the
    file. A survivor stays registered for as long as the server runs. After a restart without the file it is gone,
    and a room saved on it falls back to the default (load_state)."""
    state, found = L.load(LAB_FILE), {}
    for t in state["trials"]:
        if t.get("verdict") != "survived" or t["id"] not in state["survivors"]:
            continue
        try:
            strat = L.SpecStrategy(t.get("spec"))
        except Exception:                                    # a survivor whose rule cannot be read is not something to trade
            continue
        if strat.id == t["id"]:
            found[t["id"]] = (strat, t)
    slim = lambda t: {**t, "holdout": {k: v for k, v in t["holdout"].items() if "curve" not in k}} if isinstance(t.get("holdout"), dict) else t
    with lock:
        for sid, (strat, _) in found.items():
            S.STRATEGIES.setdefault(sid, strat)
        lab_ids[:] = [sid for sid in found][::-1]            # the lab's list is oldest first
        holdouts.clear()
        holdouts.update({sid: t["holdout"] for sid, (_, t) in found.items() if isinstance(t.get("holdout"), dict)})
        lab_trials[:] = [slim(t) for t in state["trials"]]
    open_sleeves({sid: strat.name for sid, (strat, _) in found.items()})
    with lock:
        show_lab()
        show_backtests()
    return state


def pick_idea(state: dict) -> tuple[dict, str]:
    """The next idea to test and who proposed it. With Claude live the quant proposes (agents.propose): it is shown
    lab.brief(), which never holds a holdout number, and the grammar. Its answer is used only if lab.validate takes
    it and it is not a repeat. Otherwise, and whenever Claude is off or capped, the lab's own fixed walk proposes."""
    fallback = L.next_idea(state)
    if not agents.live():
        return fallback, agents.GENERATOR

    def check(raw) -> dict:
        spec = L.validate(raw)
        if L.tested_as(state, spec) is not None:
            raise ValueError("that idea was already tested")
        return spec
    return agents.propose(L.brief(state["trials"]), L.SPEC_SCHEMA, check, fallback)


def idea_line(spec: dict, by: str) -> str:
    """The quant's announcement of one idea, in plain words. Every word of the rule comes from lab.describe()."""
    name, summary, _ = L.describe(spec)
    return f"{name} goes to testing, proposed by {'Claude' if by == agents.QUANT else 'the generator'}. {summary}"


def verdict_line(trial: dict) -> str:
    """The skeptic's verdict on one tested idea and the reason. The verdict and every number are lab.py's."""
    name, gates = trial.get("name") or trial["id"], [g for g in trial.get("gates") or [] if isinstance(g, dict)]
    if trial.get("verdict") == "survived":
        h = trial.get("holdout") if isinstance(trial.get("holdout"), dict) else {}
        shown = all(isinstance(h.get(k), (int, float)) for k in ("return_pct", "benchmark_pct", "equal_pct")) and isinstance(h.get("start"), str)
        later = (f" From {h['start'][:4]} on, which no check looked at, it returned {h['return_pct']:+.1f}% against {h['benchmark_pct']:+.1f}% "
                 f"for SPY and {h['equal_pct']:+.1f}% for holding the same stocks equally." if shown else "")
        if shown and L.by_model(trial.get("proposed_by")):  # the checks never saw those years, but whoever proposed the rule did
            later += " Claude proposed this rule and was trained on text written in those years, so they are not a clean test of it."
        return (f"Survived: {name} passed all {len(gates)} checks on older prices, which is not proof it will keep working.{later} "
                f"It gets a ${SLEEVE_START:,.0f} paper sleeve outside the fund.")
    gate = trial.get("killed_by")
    detail = next((str(g.get("detail", "")) for g in gates if g.get("gate") == gate), "")
    periods = trial.get("periods") if isinstance(trial.get("periods"), dict) else {}
    try:
        why = KILLED[gate].format(fit=L.span(periods["fit"]), check=L.span(periods["check"]))
    except (KeyError, IndexError, TypeError):
        why = "it failed a check"
    return f"Killed: {name}, because {why}. {detail}".rstrip()


def lab_say(who: str, title: str, text: str, role: str) -> None:
    """A lab line in the feed. With Claude live it is reworded in that role's voice (roles/quant.md, roles/skeptic.md).
    The usual check applies: an answer with a number that is not in `text` is thrown away and `text` is used."""
    if agents.live():
        text = agents.line(f"the {who} in the fund's idea lab", f"Tell the floor this, every number and name unchanged: {text}", text, role=role)
    with lock:
        announce(LAB_ROOM, LAB_COLOR, who, title, text)


def spawn_lab(spec: dict, by: str):
    """Start lab.py on one idea as a separate low-priority process, exactly as backtest_worker starts backtest.py."""
    LAB_FILE.parent.mkdir(parents=True, exist_ok=True)
    return start_helper("lab.py", ["--spec", json.dumps(spec), "--by", by, "--state", str(LAB_FILE), "--history", str(LAB_HISTORY), "--quiet"],
                        LAB_FILE.parent / "lab.log")


def finish_idea(run: dict, code: int, now: float) -> None:
    """lab.py has ended: read the new trial and have the skeptic give the verdict. If there is none, say so once and
    wait LAB_RETRY_S before the next idea, so a test that keeps failing is never started in a tight loop.

    What counts is whether the idea asked for is on file, not the exit code: a verdict that was saved stands even if
    the process then ended badly, and an idea was only ever asked for because it was not on file before."""
    asked, state = run["asked"] or {}, read_lab()
    trial = next((t for t in state["trials"] if t["id"] == asked.get("id")), None)
    run["failed"] = trial is None
    if run["failed"]:
        run["next_at"] = max(run["next_at"], now + LAB_RETRY_S)
        lab["error"] = f"The test of {asked.get('name', 'the last idea')} did not finish (exit code {code}). See lab.log. The lab waits {LAB_RETRY_S // 60} minutes."
        lab_say("Skeptic", "Idea lab, the checks", f"No verdict on {asked.get('name', 'the last idea')}: its test did not finish. "
                f"The lab waits {LAB_RETRY_S // 60} minutes before the next idea.", "skeptic")
        return
    lab["error"] = None
    lab_say("Skeptic", "Idea lab, the checks", verdict_line(trial), "skeptic")
    if trial.get("verdict") == "survived":
        step_incubator()                                     # its sleeve starts on the close the floor already has


def lab_tick(run: dict | None = None, spawn=None, now: float | None = None) -> str:
    """One look at the idea lab, and the lab's status afterwards. At most one test runs at a time, at most
    LAB_DAILY_TRIALS ideas are started or recorded in a day, and one starts no sooner than LAB_EVERY_S after the last.
    A start that fails still uses up one of the day's ideas."""
    run, spawn, now = lab_run if run is None else run, spawn or spawn_lab, time.time() if now is None else now
    today = local_day(now)
    if run["day"] != today:
        run.update(day=today, starts=0)
    proc = run["proc"]
    if proc is not None:
        if proc.poll() is None:
            return lab_status("testing")
        run["proc"] = None
        finish_idea(run, proc.returncode, now)
    if max(run["starts"], trials_on(today)) >= LAB_DAILY_TRIALS:
        return lab_status("done for today")
    if now < run["next_at"]:
        return lab_status("failed" if run["failed"] else "idle")
    state = read_lab()
    if trials_on(today) >= LAB_DAILY_TRIALS:
        return lab_status("done for today")
    run.update(starts=run["starts"] + 1, next_at=now + LAB_EVERY_S, failed=False)      # counted before anything that can fail
    spec, by = pick_idea(state)
    run["asked"] = {"id": L.spec_id(spec), "name": L.describe(spec)[0], "by": by}
    lab_say("Quant", "Idea lab", idea_line(spec, by), "quant")
    run["proc"] = spawn(spec, by)
    return lab_status("testing")


def lab_status(status: str) -> str:
    lab["status"] = status
    return status


def lab_worker() -> None:
    """Tests ideas one at a time for as long as the server runs. Whatever goes wrong, it waits before trying again."""
    while True:
        try:
            lab_tick()
        except Exception as e:
            lab_run["next_at"] = max(lab_run["next_at"], time.time() + LAB_RETRY_S)
            lab_run["failed"], lab["error"] = True, f"{type(e).__name__}: {str(e)[:160]}"
            lab_status("failed")
        time.sleep(2)


# ---- the incubator: every survivor trades its own small paper sleeve, outside the fund, until three strikes close it ----
def new_sleeve(sid: str, name: str) -> dict:
    return {"id": sid, "name": name, "start": SLEEVE_START, "status": "open", "opened": None, "last_step": None, "marked": None,
            "closed_on": None, "strikes": 0, "days": 0, "block": None, "checks": [], "equal": None, "equal_at": None,
            "value": SLEEVE_START, "equal_value": SLEEVE_START, "rows": [],
            # added later: the comparison a strike is judged on. `net` is each room's share of its value in the market
            # (longs minus shorts) after its last trade, and `fair` is the equal holding with that same share in it
            "fair": None, "net": None, "fair_value": SLEEVE_START}


def open_sleeves(names: dict[str, str]) -> None:
    """Every survivor gets one sleeve, once: its own paper book with the fund's three rooms and SLEEVE_START in all."""
    with inc_lock:
        new = [sid for sid in names if sid not in incubator]
        for sid in new:
            incubator[sid], sleeve_funds[sid] = new_sleeve(sid, names[sid]), F.Fund(list(R.ROOMS), SLEEVE_START)
    if new:
        save_incubator()


def equal_growth(frames: dict, tickers: list[str], after: str, upto: str) -> float:
    """How much the stocks held in equal amounts, rebalanced daily and with no costs (backtest.equal_weight), grew
    from the close dated `after` to the close dated `upto`."""
    r = pd.DataFrame({t: frames[t]["Close"] for t in tickers if t in frames}).pct_change()
    r = r[(r.index > pd.Timestamp(after)) & (r.index <= pd.Timestamp(upto))]
    return float((1 + r.mean(axis=1).fillna(0.0)).prod())


def sleeve_books(fund: F.Fund, hist: dict) -> dict[str, tuple]:
    """Each room of a sleeve at the closes `hist` ends on: its view, those closes, and its value and peak there, after
    the borrow for the nights since the last decision is paid. The same first two steps a room of the fund takes."""
    out = {}
    for rid, cfg in R.ROOMS.items():
        frames = {t: hist[t] for t in cfg["tickers"] + [R.BENCH] if t in hist}
        view = S.make_view(frames, cfg["tickers"], None, cfg["style"])         # no company figures: a lab idea uses prices only
        closes = {t: float(frames[t]["Close"].iloc[-1]) for t in cfg["tickers"] if t in frames}
        fund.accrue_borrow(rid, view.date, BT.BORROW_PCT, closes)
        out[rid] = (view, closes, fund.book_at(rid, closes, view.date))
    return out


def close_day(sleeve: dict, day: str, nav: float) -> None:
    """Write one finished day of a sleeve down, and judge it when a block of STRIKE_DAYS market days is full: behind
    the comparison over the block is a strike, and SLEEVE_STRIKES strikes close the sleeve for good.

    The comparison is holding the same stocks equally with as much money in the market as the sleeve had (`fair`,
    see step_sleeve). A sleeve the risk officer keeps under fully invested, or one that is long and short in equal
    amounts, is then not struck just because the market rose, and not spared just because it fell. A block that
    began before that line existed is judged the old way, against the fully invested holding (`equal`). Both lines
    start with the same money on the same close and pay no costs. A day the server did not run is not counted.
    `nav` is the sleeve's value at that day's close, before that day's trades."""
    equal = sum(sleeve["equal"].values())
    fair = sum(sleeve["fair"].values()) if sleeve.get("fair") else None
    scaled = {} if fair is None else {"fair": fair}
    sleeve["rows"].append({"date": day, "nav": round(nav, 2), "equal": round(equal, 2), **{k: round(v, 2) for k, v in scaled.items()}})
    del sleeve["rows"][:-KEEP_SLEEVE_ROWS]
    sleeve["last_step"] = day
    if sleeve["opened"] is None:
        sleeve.update(opened=day, block={"from": day, "nav": nav, "equal": equal, "days": 0, **scaled})
        return
    block = sleeve["block"]
    sleeve["days"], block["days"] = sleeve["days"] + 1, block["days"] + 1
    if block["days"] < STRIKE_DAYS:
        return
    mine, theirs = nav / block["nav"] - 1, equal / block["equal"] - 1
    judged = fair is not None and block.get("fair")          # the whole block has the scaled line
    against = fair / block["fair"] - 1 if judged else theirs
    sleeve["checks"].append({"from": block["from"], "to": day, "sleeve_pct": round(mine * 100, 2), "equal_pct": round(theirs * 100, 2),
                             **({"fair_pct": round(against * 100, 2)} if judged else {}),
                             "strike": bool(mine < against)})                   # level is not behind
    sleeve["strikes"] += mine < against
    sleeve["block"] = {"from": day, "nav": nav, "equal": equal, "days": 0, **scaled}
    if sleeve["strikes"] >= SLEEVE_STRIKES:
        sleeve.update(status="closed", closed_on=day, value=round(nav, 2), equal_value=round(equal, 2), marked=day)


def step_sleeve(sleeve: dict, fund: F.Fund, strat: S.Strategy, prices: dict) -> bool:
    """One step of one sleeve on the floor's prices. True when it was a new market date.

    As on the floor: the decision is made on the prior close (finished: the newest market date cut off every frame)
    and filled at it, with the same trading cost, short borrow and risk officer, and the sleeve is then valued at the
    latest close. Once per date: a second call for the same decision close only values the sleeve again. A closed
    sleeve is left alone.

    The line a strike is judged on (`fair`) grows, in each room, by the equal holding's move times the share of the
    room's value the sleeve had in the market over those same days. That share (`net`) is read off the book straight
    after the trades at a decision close, so it is known before the move it is applied to."""
    if sleeve["status"] != "open":
        return False
    hist = finished(prices)
    day = str(hist[R.BENCH].index[-1].date())
    new = sleeve["last_step"] is None or day > sleeve["last_step"]
    if new:
        books = sleeve_books(fund, hist)
        if sleeve["equal"] is None:                          # the comparison starts with the same money on the same close
            sleeve["equal"] = {rid: SLEEVE_START / len(R.ROOMS) for rid in R.ROOMS}
            sleeve["fair"] = dict(sleeve["equal"])
        else:
            grew = {rid: equal_growth(hist, R.ROOMS[rid]["tickers"], sleeve["equal_at"], day) for rid in sleeve["equal"]}
            if sleeve.get("fair") is None:                   # a sleeve from before the scaled line: it starts here, level with the old one
                sleeve["fair"] = {rid: v * grew[rid] for rid, v in sleeve["equal"].items()}
            else:
                net = sleeve.get("net") or {}
                sleeve["fair"] = {rid: v * (1 + net.get(rid, 1.0) * (grew.get(rid, 1.0) - 1)) for rid, v in sleeve["fair"].items()}
            sleeve["equal"] = {rid: v * grew[rid] for rid, v in sleeve["equal"].items()}
        sleeve["equal_at"] = day
        close_day(sleeve, day, sum(book["nav"] for _, _, book in books.values()))
        for rid, (view, closes, book) in books.items() if sleeve["status"] == "open" else []:
            try:
                weights = strat.decide(view, explain=False, book=book).weights
            except S.Refused:                                # targets that are not numbers: this room holds what it has
                continue
            fund.rebalance(rid, weights, closes, cost_bps=BT.COST_BPS)
        sleeve["net"] = {rid: net_share(fund, rid, closes) for rid, (_, closes, _) in books.items()}
    if sleeve["status"] == "open":
        latest = str(prices[R.BENCH].index[-1].date())
        fund.mark({t: float(d["Close"].iloc[-1]) for t, d in prices.items()})
        grew = {rid: equal_growth(prices, R.ROOMS[rid]["tickers"], sleeve["equal_at"], latest) for rid in sleeve["equal"]}
        net = sleeve.get("net") or {}
        sleeve.update(value=fund.snapshot()["aum"], marked=latest, equal_value=round(sum(v * grew[rid] for rid, v in sleeve["equal"].items()), 2))
        if sleeve.get("fair"):
            sleeve["fair_value"] = round(sum(v * (1 + net.get(rid, 1.0) * (grew.get(rid, 1.0) - 1)) for rid, v in sleeve["fair"].items()), 2)
    return new


def net_share(fund: F.Fund, rid: str, closes: dict[str, float]) -> float:
    """The share of a room's value that is in the market at these closes: longs minus shorts, over what the room is
    worth. 0 for a room holding only cash or one that is long and short in equal amounts, about 0.9 for a full long book."""
    with fund.lock:
        nav = fund.value_at(rid, closes)
        held = sum(p["qty"] * closes.get(t, fund.marks.get(t, p["avg"])) for t, p in fund.rooms[rid]["positions"].items())
    return held / nav if nav > 0 else 0.0


def step_incubator(prices: dict | None = None) -> int:
    """Step every open sleeve on the floor's prices and save them. Returns how many traded on a new market date."""
    prices = data["prices"] if prices is None else prices
    if R.BENCH not in prices:
        return 0
    stepped = 0
    with inc_lock:
        for sid, sleeve in incubator.items():
            strat = S.STRATEGIES.get(sid)
            if strat is not None and sid in sleeve_funds:
                try:
                    stepped += step_sleeve(sleeve, sleeve_funds[sid], strat, prices)
                except Exception:                            # one sleeve that cannot be stepped must not stop the others
                    continue
        if incubator:
            save_incubator()
    with lock:
        show_lab()
    return stepped


def save_incubator() -> None:
    """Write the sleeves in one step. The file is written with inc_lock still held, so two threads saving at once
    (the price refresh and the lab) cannot share the temporary file or put an older copy over a newer one."""
    try:
        with inc_lock:
            text = json.dumps(BT._clean({"version": 1, "saved_at": time.time(), "note": SLEEVE_NOTE,
                                         "sleeves": [{**s, "fund": sleeve_funds[sid].to_dict()} for sid, s in incubator.items()]}))
            INCUBATOR_FILE.parent.mkdir(parents=True, exist_ok=True)
            tmp = INCUBATOR_FILE.with_name(INCUBATOR_FILE.name + ".tmp")
            tmp.write_text(text)
            tmp.replace(INCUBATOR_FILE)
    except OSError:
        pass                                                 # a read-only folder just means the sleeves are not kept


def load_incubator() -> int:
    """Load the saved sleeves. Returns how many. A file that cannot be read as sleeves is moved aside, never written over."""
    try:
        raw = INCUBATOR_FILE.read_text()
    except OSError:
        return 0
    got, books = {}, {}
    try:
        for s in json.loads(raw)["sleeves"]:
            base = new_sleeve(str(s["id"]), str(s["name"]))
            got[base["id"]] = {**base, **{k: s[k] for k in base if k in s}}
            books[base["id"]] = F.Fund.from_dict(s["fund"], list(R.ROOMS))
    except (ValueError, KeyError, TypeError, AttributeError):
        set_aside(INCUBATOR_FILE, "unreadable")
        return 0
    with inc_lock:
        incubator.clear(); incubator.update(got)
        sleeve_funds.clear(); sleeve_funds.update(books)
    return len(got)


# ---- one room ----
def book_turn(room: dict, ticker: str) -> tuple[dict, str, list[str]] | None:
    """The trader who holds the stock (or has nothing in it) and what they can tell the room: what the book holds, what it paid,
    and whether it is up or down. Which way it is about to trade is the MD's to announce, so that is not in here."""
    _, _, long_t, short_t, _ = room["people"]
    pos = next((p for p in FUND.snapshot()["rooms"][room["id"]]["positions"] if p["ticker"] == ticker), None)
    if pos is None:
        return long_t, f"Nothing on in {ticker} right now. I'm ready if it's a call.", [f"The room holds no {ticker}"]
    trader = long_t if pos["qty"] > 0 else short_t
    line = (f"We {'hold' if pos['qty'] > 0 else 'are short'} {abs(pos['qty']):,} {ticker} at an average of ${pos['avg']:,.2f}, "
            f"and we're {'up' if pos['pnl'] >= 0 else 'down'} on it.")
    return trader, line, [line]


# ---- the terminal: one lookup per stock per day, reused by everyone after that ----
def terminal(view: S.View, name: str, ticker: str | None) -> list[str]:
    """Answer one lookup from what the floor already holds. Never the network, and never the latest close."""
    return {"news": lambda: N.headlines(ticker), "earnings": lambda: N.earnings(ticker), "macro": N.macro,
            "chart": lambda: N.chart(ticker, view.close(ticker))}[name]()


def looked_up(room: dict, ticker: str) -> dict | None:
    with lock:
        found = room["lookups"].get(ticker)
    return found if found and found["day"] == time.strftime("%Y-%m-%d") else None


def book_research(room: dict, book: dict, view: S.View, ticker: str, line: str, notes: list[str], ask: str) -> dict:
    """The book researcher's turn on one stock. The first time in a day they look it up; after that the room reuses what was found.

    With Claude on, the researcher chooses the lookups (at most two). Otherwise, or if they chose none, the latest
    headlines are shown without anyone choosing. Either way this is talk: the call on the stock is already made.
    """
    found = looked_up(room, ticker)
    if found is None and agents.live():
        log = []
        def look(role, who, notes, said, ask, text, cache):
            out, got = agents.research(role, who, notes, said, ask, text, room["tickers"], lambda name, t: terminal(view, name, t), cache=cache)
            log.extend(got)
            return out
        setp(book, "desk", f"looking up {ticker} on the terminal")
        say(room, book, line, notes=notes, ask=ask, research=look)
        found = {"day": time.strftime("%Y-%m-%d"), "by": book["name"], "auto": not log, "log": log}
        spoken = True
    else:
        spoken = False
    if found is None or not found["log"]:
        top = N.stories(ticker, 3)
        auto = [{"command": f"news {ticker}", "lines": N.headlines(ticker, 3), "top": top[0]["title"] if top else None}]
        found = {"day": time.strftime("%Y-%m-%d"), "by": book["name"], "auto": True, "log": auto}
    with lock:
        room["lookups"][ticker] = found
    if not spoken:
        top = next((x.get("top") for x in found["log"] if x.get("top")), None)
        seen = [f"{x['command']}: {y}" for x in found["log"] for y in x["lines"]] if top or not found["auto"] else []
        say(room, book, line + (f' In the news: "{top}".' if top else ""), notes=notes + seen, ask=ask)
    return found


def spark_of(view: S.View, t: str) -> list[float]:
    return [round(float(x), 2) for x in view.close(t)[-40:]]


def newest_day() -> str | None:
    """The date of the newest row of prices the floor holds: the newest price the owner can have seen here."""
    spy = data["prices"].get(R.BENCH)
    return str(spy.index[-1].date()) if spy is not None and len(spy) else None


def decision_day() -> str | None:
    """The date of the close the next pass decides on: SPY's second-newest date."""
    spy = data["prices"].get(R.BENCH)
    return str(spy.index[-2].date()) if spy is not None and len(spy) > 1 else None


def pick_due(room: dict) -> bool:
    """Is the strategy the owner picked allowed to start on the next pass? Only once that pass decides on the close
    the pick was dated with (room["next_strategy_from"]) or a later one."""
    day = decision_day()
    with lock:
        since = room.get("next_strategy_from")
        return bool(room["next_strategy"]) and since is not None and day is not None and day >= since


def pick_waits(room: dict, day: str) -> bool:
    """Must the strategy the owner picked wait, on a pass that decides on the close dated `day`? True when it must.

    A pick starts only once the decision close is the newest one the owner could have seen when picking
    (next_strategy_from) or a later one: the owner looks at today's prices, so a pick must not trade at yesterday's
    close. A pick with no date (made before any prices were in, or saved by an older version) is dated here with the
    newest prices held now, and waits like any other."""
    stamped = False
    with lock:
        if not room["next_strategy"]:
            return False
        since = room.get("next_strategy_from")
        if since is None:
            since = room["next_strategy_from"] = newest_day() or day
            stamped = True
    if stamped:
        save_state()
    return stamped or day < since


def begin_pass(room: dict) -> tuple[S.Strategy, bool]:
    """A strategy the owner picked starts here, at the top of a pass, and never in the middle of one. run_pass calls
    this only when the pick is allowed to start (pick_waits)."""
    with lock:
        nxt, room["next_strategy"], room["next_strategy_from"] = room["next_strategy"], None, None
        changed = nxt in S.STRATEGIES and nxt != room["strategy"]["id"]
        if changed:
            room["strategy"] = S.get(nxt).describe()
            room["theses"], room["targets"] = {}, {}         # the old strategy's calls are not this one's
            show_backtests()
    if nxt:
        save_state()
    return S.get(room["strategy"]["id"]), changed


def risk_state(review: K.Review | None, as_of: str, refused: str | None = None) -> dict | None:
    """What the risk officer did on one decision, as /api/state shows it on the room. None while it is switched off.
    `refused` is why the strategy's targets could not be used at all, when that is what happened."""
    if refused:
        return {"scale": 1.0, "forecast_vol": None, "forecast_vol_after": None, "drawdown": None, "actions": [], "flags": [refused],
                "say": f"No trade this pass: the room keeps what it holds. {refused}", "cut": False, "refused": True, "as_of": as_of}
    if review is None:
        return None
    r4 = lambda x: None if x is None else round(float(x), 4)
    return {"scale": r4(review.scale), "forecast_vol": r4(review.forecast_vol), "forecast_vol_after": r4(review.forecast_vol_after),
            "drawdown": r4(review.drawdown), "actions": [{"rule": a["rule"], "scale": r4(a["scale"]), "detail": a["detail"]} for a in review.actions],
            "flags": list(review.flags), "say": K.say(review), "cut": bool(review.actions), "refused": False, "as_of": as_of}


def decide(room: dict, strat: S.Strategy, view: S.View, closes: dict[str, float]) -> S.Decision | None:
    """The room's decision on one close, in the order fund.py asks for: pay for the nights the shorts were borrowed,
    value the room at the decision closes, then let the strategy set its targets and the risk officer review them.
    `closes` are the closes the view ends on, never a later price. None when the targets were refused: nothing trades."""
    FUND.accrue_borrow(room["id"], view.date, BT.BORROW_PCT, closes)
    book = FUND.book_at(room["id"], closes, view.date)
    as_of = str(view.date.date())
    try:
        decision = strat.decide(view, book=book)
    except S.Refused as e:
        with lock:
            room["risk"] = risk_state(None, as_of, refused=str(e))
            announce(room["name"], room["color"], "Risk", "Risk officer", room["risk"]["say"])
        return None
    with lock:
        room["risk"] = risk_state(decision.risk, as_of)
    return decision


def run_pass(room: dict) -> None:
    """One pass of a room: decide, write the calls down, research each stock out loud, then trade the paper book
    toward the targets the strategy and the risk officer settled on before anyone spoke."""
    tape, book, long_t, short_t, md = room["people"]
    prices = data["prices"]
    # The desk decides on the PRIOR close and is marked at the latest one, so no call ever sees the move it is scored on.
    cut = finished(prices)
    hist = {t: cut[t] for t in room["tickers"] + [R.BENCH] if t in cut and len(cut[t])}
    prior = {t: float(d["Close"].iloc[-1]) for t, d in hist.items()}        # the closes the decision is made on and filled at
    day = str(hist[R.BENCH].index[-1].date())
    strat, changed = (S.get(room["strategy"]["id"]), False) if pick_waits(room, day) else begin_pass(room)
    act = strat.activity
    info = figures_at(room["tickers"], day)                 # only figures that were already fetched before this close
    room["figures"] = figures_used(room["tickers"], day)    # shown on the room: the date each stock's figures became usable
    view = S.make_view(hist, room["tickers"], info, room["style"])
    decision = decide(room, strat, view, prior)
    room["pass"] += 1
    if decision is None:                                     # the targets could not be used: hold, and try again next pass
        room["current"], room["phase"] = None, "holding"
        book_screens(room)
        nap(5)
        return
    LEDGER.record_calls(room["id"], strat.id, str(view.date.date()), call_sheet(room, decision, view))
    refresh_cards()
    with lock:
        room["sparks"] = {t: spark_of(view, t) for t in view.tickers}
    if changed:
        room["current"], room["phase"] = None, "changing strategy"
        for p in room["people"]:
            setp(p, "board", f"hearing the new strategy: {strat.name}")
        open_talk(room, "strategy")
        say(room, md, f"New strategy from this pass: {strat.name}. {strat.summary}",
            ask="You are telling the whole room that the owner has changed its strategy.", notes=strat.rules())
        nap(4)
    for t in view.tickers:
        th = decision.theses[t]
        desk, as_of = th["desk"], [["As of close", th["as_of"]], ["Price", f"${th['price']:,.2f}"]]
        mine = {p["id"]: memory_of(room, p, t) for p in room["people"]}       # each speaker's own record, from the ledger
        room["current"], room["phase"] = t, "researching"
        open_talk(room, t)                                   # a fresh conversation for each stock
        setp(tape, "desk", act["tape"][0].format(t=t))
        setp(book, "desk", act["book"][0].format(t=t))
        setp(md, "desk", act["md"].format(t=t))
        for tr in (long_t, short_t):
            setp(tr, "desk", "watching the book")
        nap(3)
        setp(tape, "desk", act["tape"][1].format(t=t))
        setp(book, "desk", act["book"][1].format(t=t))
        nap(3)
        screen(tape, "research", t, room["sparks"][t], desk["tape"]["lines"] + mine[tape["id"]], desk["tape"]["rows"] + as_of)
        say(room, tape, with_record(desk["tape"]["say"], mine[tape["id"]], t), notes=desk["tape"]["lines"] + mine[tape["id"]],
            ask=f"You open the discussion of {t}. Give the room your read.")
        nap(2.2)
        screen(book, "research", t, room["sparks"][t], desk["book"]["lines"] + mine[book["id"]], desk["book"]["rows"] + as_of[:1])
        found = book_research(room, book, view, t, f"{STANDS[desk['book']['stand']].format(name=tape['name'])} {desk['book']['say']}",
                              desk["book"]["lines"] + mine[book["id"]],
                              f"Answer {tape['name']}. Say plainly whether your notes back that read of {t} or cut against it.")
        screen(book, "research", t, room["sparks"][t],
               desk["book"]["lines"] + mine[book["id"]] + [y for x in found["log"] for y in [f"> {x['command']}"] + x["lines"]],
               desk["book"]["rows"] + as_of[:1])
        nap(2.2)
        room["phase"] = "debating"
        for p in room["people"]:
            setp(p, "board", act["board"].format(t=t))
        nap(2.3)
        trader, line, facts = book_turn(room, t)
        say(room, trader, line, notes=facts + mine[trader["id"]],
            ask=f"Tell the room what the book holds in {t}, and say whether that puts you with {tape['name']} or with {book['name']}.")
        nap(2.2)
        with lock:
            room["theses"][t] = th
        screen(md, "thesis", t, room["sparks"][t], desk["md"]["lines"] + mine[md["id"]], desk["md"]["rows"])
        say(room, md, desk["md"]["say"], notes=desk["md"]["lines"] + [f"{a}: {b}" for a, b in desk["md"]["rows"]] + mine[md["id"]],
            ask=f"Announce the call on {t}. It is set by the strategy and you cannot change it. If someone raised a point against it, "
                "answer that point by name in a few words first.")
        nap(3.5)
    # ---- trading: the final target weights -> paper fills at the close the calls were made on, and the cost of each fill ----
    room["current"], room["phase"] = None, "trading"
    weights = decision.weights
    with lock:
        room["targets"] = weights
        if decision.risk is not None and decision.risk.actions:              # the officer cut the room: say so once, before the pit
            announce(room["name"], room["color"], "Risk", "Risk officer", room["risk"]["say"])
    n_long, n_short = sum(w > 0 for w in weights.values()), sum(w < 0 for w in weights.values())
    setp(long_t, "pit", f"working {n_long} long {'name' if n_long == 1 else 'names'}")
    setp(short_t, "pit", f"working {n_short} short {'name' if n_short == 1 else 'names'}")
    setp(md, "desk", "signing the blotter")
    setp(tape, "desk", "filing notes")
    setp(book, "desk", "filing notes")
    nap(5)
    fills = FUND.rebalance(room["id"], weights, prior, who={"long": long_t["name"], "short": short_t["name"]}, cost_bps=BT.COST_BPS)
    save_state()
    record_today()                                           # the day's row follows the book, not only the price refresh
    refresh_cards()
    snap = FUND.snapshot()
    score_room(room, snap)
    book_screens(room)
    open_talk(room, "blotter")
    report = f"Report to {md['name']} what you just did in the pit."
    for trader, sign, verb in ((long_t, 1, "Bought"), (short_t, -1, "Shorted")):
        mine = [f for f in fills if f["who"] == trader["name"]]
        pos = [p for p in snap["rooms"][room["id"]]["positions"] if p["qty"] * sign > 0]
        gross = sum(abs(p["value"]) for p in pos)
        opened = [f["ticker"] for f in mine if f["side"] in ("buy", "short")]
        if opened:
            say(room, trader, f"{verb} {', '.join(opened)}. {'Long' if sign > 0 else 'Short'} book is ${gross:,.0f}.", ask=report)
        elif mine:
            say(room, trader, f"Trimmed {', '.join(f['ticker'] for f in mine)}. {'Long' if sign > 0 else 'Short'} book is ${gross:,.0f}.", ask=report)
        elif pos:
            say(room, trader, f"{'Long' if sign > 0 else 'Short'} book is on target at ${gross:,.0f}. No trades.", ask=report)
        else:
            say(room, trader, f"{strat.name} has no {'longs' if sign > 0 else 'shorts'} for us today. Nothing to trade.", ask=report)
        nap(2.2)
    say(room, md, f"Blotter signed. Room P&L is {money(snap['rooms'][room['id']]['pnl'])}.",
        ask=f"Sign off the blotter. Answer {long_t['name']} and {short_t['name']} in a few words first.")
    nap(3)


def room_turn(room: dict) -> str:
    """One turn of a room: "waiting" while its prices or figures are not all in, "done" after a pass, and "failed"
    when the pass broke. A pass that breaks never ends the room's thread: what went wrong is put on the room
    (room["error"]) and said once in the feed, the room holds what it has, and the next turn tries again."""
    tickers = [t for t in room["tickers"] if t in data["prices"] and t in data["info"]]
    if R.BENCH not in data["prices"] or len(data["prices"][R.BENCH]) < 2 or len(tickers) < len(room["tickers"]):
        room["phase"] = "waiting for data"
        return "waiting"
    try:
        run_pass(room)
    except Exception as e:
        why = f"{type(e).__name__}: {str(e)[:160]}"
        with lock:
            if room.get("error") != why:
                announce(room["name"], room["color"], "Front desk", "Front desk",
                         f"The {room['name']} room could not finish its pass and holds what it has. It tries again shortly. ({why})")
            room["error"], room["current"], room["phase"] = why, None, "holding"
        return "failed"
    room["error"] = None
    return "done"


def room_worker(room: dict) -> None:
    time.sleep(random.uniform(0, 5))
    while True:
        seen = data["prices_at"]
        turn = room_turn(room)
        if turn != "done":
            time.sleep(2 if turn == "waiting" else PASS_RETRY_S)
            continue
        # ---- break until fresh prices (or a couple of minutes, whichever comes first). A picked strategy that may start ends it early ----
        room["phase"] = "on a break"
        until = time.time() + 55 * PACE
        while (time.time() < until or (data["prices_at"] == seen and time.time() < until + 60)) and not pick_due(room):
            for p in room["people"]:
                r = random.random()
                setp(p, "coffee" if r < 0.3 else "board" if r < 0.42 else "desk",
                     "getting coffee" if r < 0.3 else "re-reading the board" if r < 0.42 else "waiting for fresh prices")
            book_screens(room)
            end = time.time() + 7 * PACE * random.uniform(0.85, 1.2)
            while time.time() < end and not pick_due(room):
                time.sleep(0.25)


# ---- api ----
def market_now() -> dict | None:
    """SPY's latest price and day move, the date of the newest row, and the date decisions are made on. Call with `lock` held."""
    spy = data["prices"].get(R.BENCH)
    if spy is None:
        return None
    c = spy["Close"]
    last = data["last"].get(R.BENCH, float(c.iloc[-1]))      # a live mark, when there is one
    return {"spy": round(last, 2), "day": round(last / float(c.iloc[-2]) - 1, 4), "as_of": str(c.index[-1].date()),
            "decided_on": str(c.index[-2].date())}


@app.get("/api/state")
def state() -> JSONResponse:
    snap = FUND.snapshot()
    with lock:
        for room in rooms.values():
            score_room(room, snap)
        for rid, room in rooms.items():
            snap["rooms"][rid].update(name=room["name"], color=room["color"], style=room["style"])
        tape = [{"t": t, "last": round(data["last"][t], 2), "day": round(data["day"][t], 4)}
                for t in [R.BENCH] + [x for r in R.ROOMS.values() for x in r["tickers"]] if t in data["last"]]
        return JSONResponse({"now": time.time(), "rooms": list(rooms.values()), "feed": feed[-40:], "market": market_now(), "tape": tape,
                             "strikes": STRIKES,
                             "error": data["error"], "loading": not data["prices"], "fund": snap,
                             "claude": agents.live(), "owner": "You", "claude_spend": agents.spend_state(), "news": N.status(),
                             "backtests": {k: backtests[k] for k in ("status", "made_at", "data_through", "periods", "assumptions", "fund")},
                             "track": track, "lab": lab,
                             "quotes": {k: quotes[k] for k in ("on", "market_open", "at", "used", "every_s")}})


FLOOR_ASSUMPTIONS = [
    "Paper only. There is no broker and no real order anywhere. A fill is a line in a list.",
    "A decision uses closes up to the prior close, fills at that close and is valued at the latest price. A real order could not get that fill.",
    "Company figures (valuation, growth, margins) are Yahoo's figures on the day they were fetched. A decision reads only figures fetched "
    "before its close, so on the first day after a start with no saved figures the rooms decide on prices alone.",
    "A strategy the owner picks starts with the first decision made on the newest close the owner could have seen, never on an earlier one.",
    "Prices are Yahoo's adjusted closes. When a split or a dividend restates them, the shares held and the calls still open are put in the new "
    f"prices, which is how the paper fund is paid a dividend: as a few more shares. A change under {F.RESTATED * 10_000:g} basis point is not "
    "noticed, and neither is one that happened while a book saved by an older version was not running.",
    "The track record is the fund at daily closes. A live mark moves what the page shows and is never written into the record.",
    f"The live floor pays what the backtests assume: {BT.COST_BPS:g} basis points of every trade, and {BT.BORROW_PCT:g}% a year on shorts. Cash earns nothing.",
    "The track record starts on the first day this server recorded, not on the day the fund started. Days the server did not run are folded into the next step.",
    "A call is judged on the move from its decision close to the next close. WATCH and an exactly flat close are passes, not right or wrong.",
    f"A hit rate is shown only after {SC.MIN_JUDGED} right-or-wrong calls, and a Sharpe ratio only after {SC.MIN_DAYS_FOR_SHARPE} recorded days.",
    "The idea lab's verdicts are reached by code on 2006 to 2018 only. A survivor's later numbers were run once and decided nothing.",
    "When Claude proposed the rule, those later years are still not a clean test: Claude was trained on text written during them, and may have "
    "proposed what it had read worked. The checks cannot see that. Only the sleeve, which trades prices nobody has seen, can.",
    SLEEVE_NOTE,
    "Claude, when a key is set, writes speech, may choose a terminal lookup and may propose a rule for the lab. It never picks a trade, a price or a weight.",
]


def report_now() -> dict:
    """Today's report, built by report.py from what the floor holds in memory. Nothing is computed here."""
    snap = FUND.snapshot()
    with lock:
        for room in rooms.values():
            score_room(room, snap)
        return REPORT.build(fund=snap, rooms=list(rooms.values()), track=track, lab=lab, trials=lab_trials[-REPORT.SHOW_TRIALS:],
                            spend=agents.spend_state(), assumptions=FLOOR_ASSUMPTIONS + list(BT.ASSUMPTIONS), market=market_now(),
                            made_at=time.time(), claude_live=agents.live())


@app.get("/api/report")
def report_json() -> JSONResponse:
    return JSONResponse(report_now())


@app.get("/report")
def report_page() -> HTMLResponse:
    return HTMLResponse(REPORT.html(report_now()))


class Pick(BaseModel):
    room: str
    strategy: str


@app.post("/api/strategy")
def pick_strategy(body: Pick) -> dict:
    """The owner picks a strategy for a room. It is dated with the newest prices the floor holds and starts with the
    first decision made on that close (pick_waits). Picking the active one cancels a pending change."""
    room = rooms.get(body.room)
    if room is None:
        raise HTTPException(404, f"no room with the id {body.room!r}")
    if body.strategy not in S.STRATEGIES:
        raise HTTPException(404, f"no strategy with the id {body.strategy!r}")
    with lock:
        before = room["next_strategy"]
        room["next_strategy"] = None if body.strategy == room["strategy"]["id"] else body.strategy
        if room["next_strategy"] != before:
            name, seen = S.get(body.strategy).name, newest_day()
            room["next_strategy_from"] = seen if room["next_strategy"] else None
            when = f"with its first decision on the close of {seen}" if seen else "with its first decision on a close you have not seen past"
            announce(room["name"], room["color"], "You", "Owner", f"{room['name']} switches to {name} {when}. A pick never trades at an earlier close."
                     if room["next_strategy"] else f"{room['name']} stays on {name}. The change is cancelled.")
            show_backtests()                                 # a lab idea the room is about to run stays on its menu
        out = {"ok": True, "room": room["id"], "strategy": room["strategy"]["id"], "next_strategy": room["next_strategy"]}
    save_state()
    return out


class Hit(BaseModel):
    id: str


def replace(room: dict, person: dict) -> None:
    """The fired person has reached the door. A new hire takes the desk; the book they inherit is unchanged. The new
    name is one nobody on the floor has and no card in the ledger has, so a new hire never starts with someone else's record."""
    taken = LEDGER.names()
    with lock:
        if person["place"] != "exit":                        # already replaced
            return
        used = {p["name"] for r in rooms.values() for p in r["people"]} | taken
        old, k = person["name"], person["hires"] + 1
        new = next((n for n in SPARE_NAMES if n not in used), None)
        while new is None or new in used:                    # the spare names ran out
            new, k = f"Temp {k}", k + 1
        now = time.time()
        person.update(name=new, shame=0, hires=person["hires"] + 1, place="desk", activity="first day: reading the book",
                      bubble="", joined_at=now, out_until=now + 5, flinch_until=0.0)
        person["screen"]["title"] = f"{new} · {person['title']}"
        announce(room["name"], room["color"], "HR", "Front desk", f"{old} is out. {new} starts today as {person['title']}.")
    save_state()
    refresh_cards()


@app.post("/api/hit")
def hit(body: Hit) -> dict:
    found = next(((r, p) for r in rooms.values() for p in r["people"] if p["id"] == body.id), None)
    if not found:
        raise HTTPException(404, "nobody by that id on the floor")
    room, person = found
    snap, now = FUND.snapshot(), time.time()
    with lock:
        if person["place"] == "exit":                        # already on the way out
            return {"ok": True, "shamed": False, "fired": False, "line": "", "id": person["id"], "shame": person["shame"]}
        score_room(room, snap)
        new_hire = now - person["joined_at"] < GRACE_S
        shamed = bool(person["red"]) and not new_hire
        person["flinch_until"] = now + 1.4
        fired = False
        if shamed:
            person["shame"] += 1
            fired = person["shame"] >= STRIKES
            person["place"], person["activity"] = ("exit", "clearing out the desk") if fired else ("desk", "back at the desk after a talking-to")
            if fired:
                person["out_until"] = now + 60               # nothing moves them until replace() runs
    pnl = money(snap["rooms"][room["id"]]["pnl"])
    situation = (f"The owner of the fund just walked up and hit you. Your score is {person['score_text']} and the room P&L is {pnl}. "
                 + ("That was your third strike: you are fired. Say one parting line." if fired else
                    "You are underperforming and you know it. Own it and go back to work." if shamed else
                    "You were hired minutes ago and inherited this book. Say so." if new_hire else
                    "Your numbers are fine. Defend yourself and point the owner at whoever is losing money."))
    text = say(room, person, random.choice(FIRED_LINES if fired else SHAME_LINES if shamed else FIRST_DAY_LINES if new_hire else OK_LINES),
               situation, cache=False)
    if fired:
        t = threading.Timer(5.5, replace, args=(room, person))   # time to walk to the door
        t.daemon = True
        t.start()
    save_state()
    return {"ok": True, "shamed": shamed, "fired": fired, "line": text, "id": person["id"], "shame": person["shame"]}


VIEW_3D = "/static/3d/index.html"


@app.get("/2d")
def flat() -> FileResponse:
    return FileResponse(ROOT / "static" / "index.html")


@app.get("/")
def index(request: Request):
    """The first-person view is the home page. The 3D page's own "2D view" links point at `/`, so a visit that comes
    from that page gets the 2D view; anyone else can reach it at /2d."""
    if VIEW_3D in (request.headers.get("referer") or ""):
        return flat()
    return RedirectResponse(VIEW_3D, status_code=307)


app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")

if __name__ == "__main__":
    fresh = os.environ.get("FRESH") == "1"
    if fresh:                                                # a new fund gets new scorecards and sleeves. The old files are kept beside them
        for old in (LEDGER_FILE, INCUBATOR_FILE):
            if old.exists():
                set_aside(old, "before-fresh")
    LEDGER = SC.Ledger(LEDGER_FILE)
    load_incubator()
    read_lab()                                               # survivors become strategies before the book is loaded, so a room saved on one comes back on it
    if not fresh and open_book() == "loaded":
        print(f"Loaded the saved book from {STATE_FILE} (FRESH=1 starts over)")
    load_figures()
    refresh_cards()
    atexit.register(stop_helpers)                            # a backtest or lab test this server started ends with it
    threading.Thread(target=data_worker, daemon=True).start()
    threading.Thread(target=backtest_worker, daemon=True).start()
    agents.SPEND_FILE = DATA_DIR / "claude_spend.json"
    agents.load_spend()
    if os.environ.get("NO_NEWS") != "1":
        threading.Thread(target=N.worker, args=([t for r in R.ROOMS.values() for t in r["tickers"]],), daemon=True).start()
    if os.environ.get("NO_QUOTES") != "1":
        quotes["on"] = True
        threading.Thread(target=quote_worker, daemon=True).start()
    if os.environ.get("NO_LAB") != "1":
        lab["status"] = "idle"
        threading.Thread(target=lab_worker, daemon=True).start()
    for r in rooms.values():
        threading.Thread(target=room_worker, args=(r,), daemon=True).start()
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PORT", "8060")), log_level="warning")
