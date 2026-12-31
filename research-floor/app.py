#!/usr/bin/env python3
"""Fund Floor: a walkable pixel-art office running a $1,000,000 paper fund.

  ./run.sh        then open http://127.0.0.1:8060

Three rooms, five people each: two researchers, a long trader, a short trader and a Managing
Director. They research the room's six stocks with real Yahoo Finance data (research.py), then
trade a paper book (fund.py). You are the owner: walk around, read their screens, hit the desks
that are losing money. Three strikes and that desk gets a new hire.

Each room runs one strategy from strategies.py. The owner can pick another (POST /api/strategy) and it
starts on the room's next pass. backtest.py tests every strategy on past prices in a separate process.

The book is saved to data/book.json after every change, so the fund keeps its track record
across restarts. FRESH=1 ./run.sh starts again at $1,000,000.

Settings (environment): PORT, PACE, FRESH=1, DATA_DIR (where book.json and backtests.json live, default ./data),
NO_CLAUDE=1 (never call the API, even with a key), NO_BACKTEST=1 (never start a backtest run).

Paper only: there is no broker, no exchange key and no order routing anywhere in this project.
"""
from __future__ import annotations

import json
import os
import random
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import agents
import backtest as BT
import fund as F
import research as R
import strategies as S

ROOT = Path(__file__).resolve().parent
PACE = float(os.environ.get("PACE", "1.0"))          # 2.0 = twice as slow, 0.5 = twice as fast
PRICE_REFRESH_S, INFO_REFRESH_S = 15 * 60, 6 * 3600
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
DATA_DIR = Path(os.environ.get("DATA_DIR") or ROOT / "data").expanduser()
STATE_FILE = DATA_DIR / "book.json"
BACKTEST_FILE = DATA_DIR / "backtests.json"
BACKTEST_MAX_AGE_S = 7 * 86400       # saved backtests older than this are redone in the background

app = FastAPI(title="Fund Floor")
app.add_middleware(GZipMiddleware, minimum_size=2000)
lock = threading.Lock()
data = {"prices": {}, "info": {}, "last": {}, "prior": {}, "day": {}, "prices_at": 0.0, "info_at": 0.0, "error": None}
feed: list[dict] = []
FUND = F.Fund(list(R.ROOMS))
rooms: dict[str, dict] = {}
for n, (rid, cfg) in enumerate(R.ROOMS.items()):
    rooms[rid] = {"id": rid, "name": cfg["name"], "color": cfg["color"], "style": cfg["style"], "tickers": cfg["tickers"],
                  "current": None, "phase": "waiting for data", "pass": 0, "theses": {}, "sparks": {}, "targets": {},
                  "strategy": S.get(S.DEFAULT).describe(), "strategies": [{**x, **BT.HEADLINE_NONE} for x in S.menu()],
                  "next_strategy": None, "backtest": None, "backtest_status": "missing",
                  "people": [{"id": f"{rid}-{role}", "name": NAMES[n * 5 + k], "role": role, "title": title, "place": "desk",
                              "activity": "waiting for data", "bubble": "", "bubble_at": 0.0, "shame": 0, "score": 0.0,
                              "flinch_until": 0.0, "hires": 0, "out_until": 0.0, "joined_at": 0.0,
                              "screen": {"title": f"{NAMES[n * 5 + k]} · {title}", "kind": "idle", "ticker": None, "chart": None,
                                         "lines": ["Waiting for market data."], "rows": []}}
                             for k, (role, title) in enumerate(ROLES)]}
money = lambda x: f"{'-' if x < 0 else '+'}${abs(x):,.2f}"


# ---- talking and moving ----
def say(room: dict, person: dict, text: str, situation: str | None = None, cache: bool = True) -> str:
    """`text` is the rule-based line. With a key set, Claude rewords it; the numbers in it stay the same."""
    if agents.enabled():
        who = f"{person['name']}, the {person['title']} in the {room['name']} room, which runs the {room['strategy']['name']} strategy"
        text = agents.line(who, situation or f"You are telling the room this, keeping every number exactly: {text}", text, cache)
    with lock:
        person["bubble"], person["bubble_at"] = text, time.time()
        feed.append({"t": time.time(), "room": room["name"], "color": room["color"], "who": person["name"],
                     "title": person["title"], "text": text})
        del feed[:-80]
    return text


def setp(person: dict, place: str, activity: str) -> None:
    with lock:
        if time.time() >= person["out_until"]:              # someone being walked out ignores the room's schedule
            person["place"], person["activity"] = place, activity


# ---- saving: the book, the equity history and each desk's name and strikes ----
def save_state() -> None:
    try:
        with lock:
            staff = {p["id"]: {"name": p["name"], "shame": p["shame"], "hires": p["hires"]} for r in rooms.values() for p in r["people"]}
            chosen = {rid: {"active": r["strategy"]["id"], "next": r["next_strategy"]} for rid, r in rooms.items()}
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = STATE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps({"version": 2, "saved_at": time.time(), "fund": FUND.to_dict(), "staff": staff, "strategies": chosen}))
        tmp.replace(STATE_FILE)
    except OSError:
        pass                                                 # a read-only folder just means no track record is kept


def load_state() -> bool:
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
        show_backtests()
    return True


def screen(person: dict, kind: str, ticker: str | None = None, chart: list | None = None, lines: list | None = None,
           rows: list | None = None) -> None:
    with lock:
        person["screen"] = {"title": f"{person['name']} · {person['title']}", "kind": kind, "ticker": ticker, "chart": chart,
                            "lines": lines or [], "rows": rows or []}


def nap(seconds: float) -> None:
    time.sleep(seconds * PACE * random.uniform(0.85, 1.2))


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
    snap = FUND.snapshot()
    book, (_, _, long_t, short_t, md) = snap["rooms"][room["id"]], room["people"]
    head = [["Room NAV", f"${book['nav']:,.2f}"], ["Cash", f"${book['cash']:,.2f}"], ["Room P&L", money(book["pnl"])]]
    for trader, sign in ((long_t, 1), (short_t, -1)):
        pos = [p for p in book["positions"] if p["qty"] * sign > 0]
        tg = [(t, w) for t, w in room["targets"].items() if w * sign > 0]
        screen(trader, "blotter", lines=[f"{'Long' if sign > 0 else 'Short'} book: {len(pos)} positions, "
                                         f"${sum(abs(p['value']) for p in pos):,.0f} gross."] if pos else
               [f"No {'long' if sign > 0 else 'short'} calls from this room, so nothing on."],
               rows=head + [[f"{p['ticker']}  {p['qty']:+,} @ {p['avg']:,.2f}", f"mark {p['mark']:,.2f}  {money(p['pnl'])}"] for p in pos]
               + [[f"Target {t}", f"{w * 100:+.1f}% of NAV"] for t, w in tg])
    screen(md, "pnl", lines=[f"{room['name']} book, running {room['strategy']['name']}. Marked at the latest close."],
           rows=head + [["Gross exposure", f"${book['gross']:,.0f}"]] + [[f"{p['ticker']}  {p['qty']:+,}", money(p["pnl"])] for p in book["positions"]])


# ---- data ----
def data_worker() -> None:
    while True:
        try:
            if time.time() - data["prices_at"] > PRICE_REFRESH_S:
                p = R.load_prices()
                if len(p) >= 12:
                    data["last"] = {t: float(d["Close"].iloc[-1]) for t, d in p.items()}
                    data["prior"] = {t: float(d["Close"].iloc[-2]) for t, d in p.items()}
                    data["day"] = {t: data["last"][t] / data["prior"][t] - 1 for t in p}
                    FUND.mark(data["last"], prev=data["prior"])
                    save_state()
                    data["prices"], data["prices_at"], data["error"] = p, time.time(), None
            if time.time() - data["info_at"] > INFO_REFRESH_S and data["prices"]:
                ts = [t for r in R.ROOMS.values() for t in r["tickers"] if t in data["prices"]]
                with ThreadPoolExecutor(4) as pool:                           # room order, so the first room starts first
                    for t, i in zip(ts, pool.map(R.load_info, ts)):
                        data["info"] = {**data["info"], t: i}
                data["info_at"] = time.time()
        except Exception as e:
            data["error"] = f"{type(e).__name__}: {str(e)[:120]}"
        time.sleep(20)


# ---- backtests: made by backtest.py in its own process, only ever read here ----
backtests = {"status": "missing", "made_at": None, "rooms": {}, "fund": {}, "assumptions": [], "periods": None, "data_through": None}


def show_backtests() -> None:
    """Put the saved results on each room: the active strategy's backtest, and headline numbers for every choice. Call with `lock` held."""
    for rid, room in rooms.items():
        per = backtests["rooms"].get(rid, {})
        room["backtest"], room["backtest_status"] = per.get(room["strategy"]["id"]), backtests["status"]
        room["strategies"] = [{**x, **BT.headline(per.get(x["id"]))} for x in S.menu()]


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
                with open(DATA_DIR / "backtest.log", "ab") as log:
                    proc = subprocess.Popen([sys.executable, str(ROOT / "backtest.py"), "--out", str(BACKTEST_FILE), "--quiet"],
                                            cwd=ROOT, stdout=log, stderr=log, preexec_fn=(lambda: os.nice(10)) if hasattr(os, "nice") else None)
                if backtests["made_at"] is None:
                    backtests["status"] = "running"
            with lock:
                show_backtests()
        except Exception:
            pass
        time.sleep(5)


# ---- one room ----
def spark_of(view: S.View, t: str) -> list[float]:
    return [round(float(x), 2) for x in view.close(t)[-40:]]


def begin_pass(room: dict) -> tuple[S.Strategy, bool]:
    """A strategy the owner picked starts here, at the top of a pass, and never in the middle of one."""
    with lock:
        nxt, room["next_strategy"] = room["next_strategy"], None
        changed = nxt in S.STRATEGIES and nxt != room["strategy"]["id"]
        if changed:
            room["strategy"] = S.get(nxt).describe()
            room["theses"], room["targets"] = {}, {}         # the old strategy's calls are not this one's
            show_backtests()
    if nxt:
        save_state()
    return S.get(room["strategy"]["id"]), changed


def run_pass(room: dict) -> None:
    """One pass of a room: research each stock, post the calls, then trade the paper book toward the strategy's targets."""
    tape, book, long_t, short_t, md = room["people"]
    prices, info, prior = data["prices"], data["info"], data["prior"]
    strat, changed = begin_pass(room)
    act = strat.activity
    # The desk decides on the PRIOR close and is marked at the latest one, so no call ever sees the move it is scored on.
    hist = {t: prices[t].iloc[:-1] for t in room["tickers"] + [R.BENCH] if t in prices}
    view = S.make_view(hist, room["tickers"], info, room["style"])
    decision = strat.decide(view)
    room["pass"] += 1
    with lock:
        room["sparks"] = {t: spark_of(view, t) for t in view.tickers}
    if changed:
        room["current"], room["phase"] = None, "changing strategy"
        for p in room["people"]:
            setp(p, "board", f"hearing the new strategy: {strat.name}")
        say(room, md, f"New strategy from this pass: {strat.name}. {strat.summary}")
        nap(4)
    for t in view.tickers:
        th = decision.theses[t]
        desk, as_of = th["desk"], [["As of close", th["as_of"]], ["Price", f"${th['price']:,.2f}"]]
        room["current"], room["phase"] = t, "researching"
        setp(tape, "desk", act["tape"][0].format(t=t))
        setp(book, "desk", act["book"][0].format(t=t))
        setp(md, "desk", act["md"].format(t=t))
        for tr in (long_t, short_t):
            setp(tr, "desk", "watching the book")
        nap(3)
        setp(tape, "desk", act["tape"][1].format(t=t))
        setp(book, "desk", act["book"][1].format(t=t))
        nap(3)
        screen(tape, "research", t, room["sparks"][t], desk["tape"]["lines"], desk["tape"]["rows"] + as_of)
        say(room, tape, desk["tape"]["say"])
        nap(2.2)
        screen(book, "research", t, room["sparks"][t], desk["book"]["lines"], desk["book"]["rows"] + as_of[:1])
        say(room, book, desk["book"]["say"])
        nap(2.2)
        room["phase"] = "debating"
        for p in room["people"]:
            setp(p, "board", act["board"].format(t=t))
        nap(4.5)
        with lock:
            room["theses"][t] = th
        screen(md, "thesis", t, room["sparks"][t], desk["md"]["lines"], desk["md"]["rows"])
        say(room, md, desk["md"]["say"])
        nap(3.5)
    # ---- trading: the strategy's target weights -> paper fills at the close the calls were made on ----
    room["current"], room["phase"] = None, "trading"
    weights = decision.weights
    with lock:
        room["targets"] = weights
    n_long, n_short = sum(w > 0 for w in weights.values()), sum(w < 0 for w in weights.values())
    setp(long_t, "pit", f"working {n_long} long {'name' if n_long == 1 else 'names'}")
    setp(short_t, "pit", f"working {n_short} short {'name' if n_short == 1 else 'names'}")
    setp(md, "desk", "signing the blotter")
    setp(tape, "desk", "filing notes")
    setp(book, "desk", "filing notes")
    nap(5)
    fills = FUND.rebalance(room["id"], weights, prior, who={"long": long_t["name"], "short": short_t["name"]})
    save_state()
    snap = FUND.snapshot()
    score_room(room, snap)
    book_screens(room)
    for trader, sign, verb in ((long_t, 1, "Bought"), (short_t, -1, "Shorted")):
        mine = [f for f in fills if f["who"] == trader["name"]]
        pos = [p for p in snap["rooms"][room["id"]]["positions"] if p["qty"] * sign > 0]
        gross = sum(abs(p["value"]) for p in pos)
        opened = [f["ticker"] for f in mine if f["side"] in ("buy", "short")]
        if opened:
            say(room, trader, f"{verb} {', '.join(opened)}. {'Long' if sign > 0 else 'Short'} book is ${gross:,.0f}.")
        elif mine:
            say(room, trader, f"Trimmed {', '.join(f['ticker'] for f in mine)}. {'Long' if sign > 0 else 'Short'} book is ${gross:,.0f}.")
        elif pos:
            say(room, trader, f"{'Long' if sign > 0 else 'Short'} book is on target at ${gross:,.0f}. No trades.")
        else:
            say(room, trader, f"{strat.name} has no {'longs' if sign > 0 else 'shorts'} for us today. Nothing to trade.")
        nap(2.2)
    say(room, md, f"Blotter signed. Room P&L is {money(snap['rooms'][room['id']]['pnl'])}.")
    nap(3)


def room_worker(room: dict) -> None:
    time.sleep(random.uniform(0, 5))
    while True:
        tickers = [t for t in room["tickers"] if t in data["prices"] and t in data["info"]]
        if R.BENCH not in data["prices"] or len(tickers) < len(room["tickers"]):
            time.sleep(2)
            continue
        seen = data["prices_at"]
        run_pass(room)
        # ---- break until fresh prices (or a couple of minutes, whichever comes first). A newly picked strategy ends it early ----
        room["phase"] = "on a break"
        until = time.time() + 55 * PACE
        while (time.time() < until or (data["prices_at"] == seen and time.time() < until + 60)) and not room["next_strategy"]:
            for p in room["people"]:
                r = random.random()
                setp(p, "coffee" if r < 0.3 else "board" if r < 0.42 else "desk",
                     "getting coffee" if r < 0.3 else "re-reading the board" if r < 0.42 else "waiting for fresh prices")
            book_screens(room)
            end = time.time() + 7 * PACE * random.uniform(0.85, 1.2)
            while time.time() < end and not room["next_strategy"]:
                time.sleep(0.25)


# ---- api ----
@app.get("/api/state")
def state() -> JSONResponse:
    snap = FUND.snapshot()
    with lock:
        for room in rooms.values():
            score_room(room, snap)
        for rid, room in rooms.items():
            snap["rooms"][rid].update(name=room["name"], color=room["color"], style=room["style"])
        spy, market = data["prices"].get(R.BENCH), None
        if spy is not None:
            c = spy["Close"]
            market = {"spy": round(float(c.iloc[-1]), 2), "day": round(float(c.iloc[-1] / c.iloc[-2] - 1), 4),
                      "as_of": str(c.index[-1].date()), "decided_on": str(c.index[-2].date())}
        tape = [{"t": t, "last": round(data["last"][t], 2), "day": round(data["day"][t], 4)}
                for t in [R.BENCH] + [x for r in R.ROOMS.values() for x in r["tickers"]] if t in data["last"]]
        return JSONResponse({"now": time.time(), "rooms": list(rooms.values()), "feed": feed[-40:], "market": market, "tape": tape,
                             "strikes": STRIKES,
                             "error": data["error"], "loading": not data["prices"], "fund": snap,
                             "claude": agents.enabled(), "owner": "You",
                             "backtests": {k: backtests[k] for k in ("status", "made_at", "data_through", "periods", "assumptions", "fund")}})


class Pick(BaseModel):
    room: str
    strategy: str


@app.post("/api/strategy")
def pick_strategy(body: Pick) -> dict:
    """The owner picks a strategy for a room. It starts on the room's next pass. Picking the active one cancels a pending change."""
    room = rooms.get(body.room)
    if room is None:
        raise HTTPException(404, f"no room with the id {body.room!r}")
    if body.strategy not in S.STRATEGIES:
        raise HTTPException(404, f"no strategy with the id {body.strategy!r}")
    with lock:
        before = room["next_strategy"]
        room["next_strategy"] = None if body.strategy == room["strategy"]["id"] else body.strategy
        if room["next_strategy"] != before:
            name = S.get(body.strategy).name
            feed.append({"t": time.time(), "room": room["name"], "color": room["color"], "who": "You", "title": "Owner",
                         "text": f"{room['name']} switches to {name} on its next pass." if room["next_strategy"] else
                                 f"{room['name']} stays on {name}. The change is cancelled."})
            del feed[:-80]
        out = {"ok": True, "room": room["id"], "strategy": room["strategy"]["id"], "next_strategy": room["next_strategy"]}
    save_state()
    return out


class Hit(BaseModel):
    id: str


def replace(room: dict, person: dict) -> None:
    """The fired person has reached the door. A new hire takes the desk; the book they inherit is unchanged."""
    with lock:
        if person["place"] != "exit":                        # already replaced
            return
        used = {p["name"] for r in rooms.values() for p in r["people"]}
        old, new = person["name"], next((n for n in SPARE_NAMES if n not in used), f"Temp {person['hires'] + 1}")
        now = time.time()
        person.update(name=new, shame=0, hires=person["hires"] + 1, place="desk", activity="first day: reading the book",
                      bubble="", joined_at=now, out_until=now + 5, flinch_until=0.0)
        person["screen"]["title"] = f"{new} · {person['title']}"
        feed.append({"t": now, "room": room["name"], "color": room["color"], "who": "HR", "title": "Front desk",
                     "text": f"{old} is out. {new} starts today as {person['title']}."})
    save_state()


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


@app.get("/")
def index() -> FileResponse:
    return FileResponse(ROOT / "static" / "index.html")


app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")

if __name__ == "__main__":
    if os.environ.get("FRESH") != "1" and load_state():
        print(f"Loaded the saved book from {STATE_FILE} (FRESH=1 starts over)")
    threading.Thread(target=data_worker, daemon=True).start()
    threading.Thread(target=backtest_worker, daemon=True).start()
    for r in rooms.values():
        threading.Thread(target=room_worker, args=(r,), daemon=True).start()
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PORT", "8060")), log_level="warning")
