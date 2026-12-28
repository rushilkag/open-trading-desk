#!/usr/bin/env python3
"""Fund Floor: a walkable pixel-art office running a $1,000,000 paper fund.

  ./run.sh        then open http://127.0.0.1:8060

Three rooms, five people each: two researchers, a long trader, a short trader and a Managing
Director. They research the room's six stocks with real Yahoo Finance data (research.py), then
trade a paper book (fund.py). You are the owner: walk around, read their screens, hit the desks
that are losing money.

Paper only: there is no broker, no exchange key and no order routing anywhere in this project.
"""
from __future__ import annotations

import os
import random
import threading
import time
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import agents
import fund as F
import research as R

ROOT = Path(__file__).resolve().parent
PACE = float(os.environ.get("PACE", "1.0"))          # 2.0 = twice as slow, 0.5 = twice as fast
PRICE_REFRESH_S, INFO_REFRESH_S = 15 * 60, 6 * 3600
NAMES = ["Maya", "Leo", "Priya", "Sam", "Nora", "Kai", "Iris", "Omar", "Zoe", "Ravi", "Lena", "Theo", "Ana", "Jude", "Mira"]
ROLES = [("tape", "Tape researcher"), ("book", "Book researcher"), ("long", "Long trader"), ("short", "Short trader"),
         ("md", "Managing Director")]
SHAME_LINES = ["I see the P&L. I'm back on it.", "Don't. I know. The book is wrong and that's on me.",
               "Fine. I'll redo the name from scratch.", "That one's on my screen. I'll fix the position."]
OK_LINES = ["I'm green. Hit the desk that's bleeding.", "My sheet is fine. Check the tape.", "Save it. Look at the blotter."]

app = FastAPI(title="Fund Floor")
lock = threading.Lock()
data = {"prices": {}, "info": {}, "last": {}, "prior": {}, "day": {}, "prices_at": 0.0, "info_at": 0.0, "error": None}
feed: list[dict] = []
FUND = F.Fund(list(R.ROOMS))
rooms: dict[str, dict] = {}
for n, (rid, cfg) in enumerate(R.ROOMS.items()):
    rooms[rid] = {"id": rid, "name": cfg["name"], "color": cfg["color"], "style": cfg["style"], "tickers": cfg["tickers"],
                  "current": None, "phase": "waiting for data", "pass": 0, "theses": {}, "sparks": {}, "targets": {},
                  "people": [{"id": f"{rid}-{role}", "name": NAMES[n * 5 + k], "role": role, "title": title, "place": "desk",
                              "activity": "waiting for data", "bubble": "", "bubble_at": 0.0, "shame": 0, "score": 0.0,
                              "flinch_until": 0.0,
                              "screen": {"title": f"{NAMES[n * 5 + k]} · {title}", "kind": "idle", "ticker": None, "chart": None,
                                         "lines": ["Waiting for market data."], "rows": []}}
                             for k, (role, title) in enumerate(ROLES)]}
money = lambda x: f"{'-' if x < 0 else '+'}${abs(x):,.2f}"


# ---- talking and moving ----
def say(room: dict, person: dict, text: str, situation: str | None = None, cache: bool = True) -> str:
    """`text` is the rule-based line. With a key set, Claude rewords it; the numbers in it stay the same."""
    if agents.enabled():
        who = f"{person['name']}, the {person['title']} in the {room['name']} room"
        text = agents.line(who, situation or f"You are telling the room this, keeping every number exactly: {text}", text, cache)
    with lock:
        person["bubble"], person["bubble_at"] = text, time.time()
        feed.append({"t": time.time(), "room": room["name"], "color": room["color"], "who": person["name"],
                     "title": person["title"], "text": text})
        del feed[:-80]
    return text


def setp(person: dict, place: str, activity: str) -> None:
    with lock:
        person["place"], person["activity"] = place, activity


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
    screen(md, "pnl", lines=[f"{room['name']} book, {room['style']} style. Marked at the latest close."],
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
                    data["prices"], data["prices_at"], data["error"] = p, time.time(), None
            if time.time() - data["info_at"] > INFO_REFRESH_S and data["prices"]:
                for t in data["prices"]:
                    if t != R.BENCH:
                        data["info"] = {**data["info"], t: R.load_info(t)}       # rooms can start before all are in
                data["info_at"] = time.time()
        except Exception as e:
            data["error"] = f"{type(e).__name__}: {str(e)[:120]}"
        time.sleep(20)


# ---- one room ----
def room_worker(room: dict) -> None:
    tape, book, long_t, short_t, md = room["people"]
    time.sleep(random.uniform(0, 5))
    while True:
        tickers = [t for t in room["tickers"] if t in data["prices"] and t in data["info"]]
        if R.BENCH not in data["prices"] or len(tickers) < len(room["tickers"]):
            time.sleep(2)
            continue
        prices, info, prior, seen = data["prices"], data["info"], data["prior"], data["prices_at"]
        # The desk decides on the PRIOR close and is marked at the latest one, so no call ever sees the move it is scored on.
        hist = {t: prices[t].iloc[:-1] for t in tickers + [R.BENCH]}
        m = {t: R.metrics(hist[t], hist[R.BENCH]) for t in tickers}
        room["pass"] += 1
        with lock:
            room["sparks"] = {t: m[t]["spark"] for t in tickers}
        for t in tickers:
            room["current"], room["phase"] = t, "researching"
            setp(tape, "desk", f"pulling the {t} tape")
            setp(book, "desk", f"pulling {t} filings")
            setp(md, "desk", f"reading up on {t}")
            for tr in (long_t, short_t):
                setp(tr, "desk", "watching the book")
            nap(3)
            setp(tape, "desk", f"charting {t} against its averages")
            setp(book, "desk", f"checking {t} valuation and risk")
            nap(3)
            trend = R.trend_note(t, m[t], m)
            value = R.value_note(t, m[t], info[t], {k: info[k] for k in tickers})
            risk = R.risk_note(t, m[t])
            screen(tape, "research", t, m[t]["spark"], trend["points"], [["Trend score", f"{trend['score']:+.2f}"],
                   ["As of close", m[t]["date"]], ["Price", f"${m[t]['price']:,.2f}"]])
            say(room, tape, trend["say"])
            nap(2.2)
            screen(book, "research", t, m[t]["spark"], value["points"] + risk["points"],
                   [["Value score", f"{value['score']:+.2f}"], ["Risk", risk["level"]], ["As of close", m[t]["date"]]])
            say(room, book, f"{value['say']}. Risk is {risk['level']}.")
            nap(2.2)
            room["phase"] = "debating"
            for p in room["people"]:
                setp(p, "board", f"debating {t} at the board")
            nap(4.5)
            th = R.thesis(t, m[t], info[t], trend, value, risk)
            with lock:
                room["theses"][t] = th
            screen(md, "thesis", t, m[t]["spark"], [th["headline"], f"Wrong if: {th['wrong_if']}", f"Risk: {th['risk']}"],
                   [["Call", th["stance"]], ["Conviction", f"{th['conviction']}/5"], ["Score", f"{th['score']:+.2f}"]])
            say(room, md, f"{th['stance']} {t}, conviction {th['conviction']}/5. "
                + (lambda h: h[:1].upper() + h[1:])(th["headline"].split(": ", 1)[-1]) + ".")
            nap(3.5)
        # ---- trading: theses -> target weights -> paper fills at the close the calls were made on ----
        room["current"], room["phase"] = None, "trading"
        weights = F.room_weights(room["theses"], room["style"])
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
                say(room, trader, f"No {'long' if sign > 0 else 'short'} calls from research. Nothing to trade.")
            nap(2.2)
        say(room, md, f"Blotter signed. Room P&L is {money(snap['rooms'][room['id']]['pnl'])}.")
        nap(3)
        # ---- break until fresh prices (or a couple of minutes, whichever comes first) ----
        room["phase"] = "on a break"
        until = time.time() + 55 * PACE
        while time.time() < until or (data["prices_at"] == seen and time.time() < until + 60):
            for p in room["people"]:
                r = random.random()
                setp(p, "coffee" if r < 0.3 else "board" if r < 0.42 else "desk",
                     "getting coffee" if r < 0.3 else "re-reading the board" if r < 0.42 else "waiting for fresh prices")
            book_screens(room)
            nap(7)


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
        return JSONResponse({"now": time.time(), "rooms": list(rooms.values()), "feed": feed[-40:], "market": market,
                             "error": data["error"], "loading": not data["prices"], "fund": snap,
                             "claude": agents.enabled(), "owner": "You"})


class Hit(BaseModel):
    id: str


@app.post("/api/hit")
def hit(body: Hit) -> dict:
    found = next(((r, p) for r in rooms.values() for p in r["people"] if p["id"] == body.id), None)
    if not found:
        raise HTTPException(404, "nobody by that id on the floor")
    room, person = found
    snap = FUND.snapshot()
    with lock:
        score_room(room, snap)
        shamed = bool(person["red"])
        person["flinch_until"] = time.time() + 1.4
        if shamed:
            person["shame"] += 1
            person["place"], person["activity"] = "desk", "back at the desk after a talking-to"
    pnl = money(snap["rooms"][room["id"]]["pnl"])
    situation = (f"The owner of the fund just walked up and hit you. Your score is {person['score_text']} and the room P&L is {pnl}. "
                 + ("You are underperforming and you know it. Own it and go back to work." if shamed else
                    "Your numbers are fine. Defend yourself and point the owner at whoever is losing money."))
    text = say(room, person, random.choice(SHAME_LINES if shamed else OK_LINES), situation, cache=False)
    return {"ok": True, "shamed": shamed, "line": text, "id": person["id"], "shame": person["shame"]}


@app.get("/")
def index() -> FileResponse:
    return FileResponse(ROOT / "static" / "index.html")


app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")

if __name__ == "__main__":
    threading.Thread(target=data_worker, daemon=True).start()
    for r in rooms.values():
        threading.Thread(target=room_worker, args=(r,), daemon=True).start()
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PORT", "8060")), log_level="warning")
