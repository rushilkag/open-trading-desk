#!/usr/bin/env python3
"""Research Floor: a pixel-art office where analysts research real stocks, room by room.

  python app.py        then open http://127.0.0.1:8060

Each room has three analysts (trend, value, risk) and a lead. They work through the room's stocks
one at a time with real Yahoo Finance data; what they say is the output of research.py.
Research only: nothing here places an order.
"""
from __future__ import annotations

import os
import random
import threading
import time
from pathlib import Path

import uvicorn
from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

import research as R

ROOT = Path(__file__).resolve().parent
PACE = float(os.environ.get("PACE", "1.0"))          # 2.0 = twice as slow, 0.5 = twice as fast
PRICE_REFRESH_S, INFO_REFRESH_S = 15 * 60, 6 * 3600
NAMES = ["Maya", "Leo", "Priya", "Sam", "Nora", "Kai", "Iris", "Omar", "Zoe", "Ravi", "Lena", "Theo",
         "Ana", "Jude", "Mira", "Finn", "Tara", "Hugo", "Elif", "Noah", "Sana", "Luca", "Yuki", "Dara"]
ROLES = [("trend", "Trend analyst"), ("value", "Value analyst"), ("risk", "Risk analyst"), ("lead", "Room lead")]

app = FastAPI(title="Research Floor")
lock = threading.Lock()
data = {"prices": {}, "info": {}, "prices_at": 0.0, "info_at": 0.0, "error": None}
feed: list[dict] = []
rooms: dict[str, dict] = {}
for n, (rid, cfg) in enumerate(R.ROOMS.items()):
    rooms[rid] = {"id": rid, "name": cfg["name"], "color": cfg["color"], "tickers": cfg["tickers"], "current": None,
                  "phase": "waiting for data", "pass": 0, "theses": {}, "sparks": {},
                  "people": [{"id": f"{rid}-{role}", "name": NAMES[n * 4 + k], "role": role, "title": title, "place": "desk",
                              "activity": "waiting for data", "bubble": "", "bubble_at": 0.0}
                             for k, (role, title) in enumerate(ROLES)]}


def say(room: dict, person: dict, text: str) -> None:
    with lock:
        person["bubble"], person["bubble_at"] = text, time.time()
        feed.append({"t": time.time(), "room": room["name"], "color": room["color"], "who": person["name"],
                     "title": person["title"], "text": text})
        del feed[:-80]


def setp(person: dict, place: str, activity: str) -> None:
    with lock:
        person["place"], person["activity"] = place, activity


def nap(seconds: float) -> None:
    time.sleep(seconds * PACE * random.uniform(0.85, 1.2))


def data_worker() -> None:
    while True:
        try:
            if time.time() - data["prices_at"] > PRICE_REFRESH_S:
                p = R.load_prices()
                if len(p) >= 30:
                    data["prices"], data["prices_at"], data["error"] = p, time.time(), None
            if time.time() - data["info_at"] > INFO_REFRESH_S and data["prices"]:
                info = {}
                for t in data["prices"]:
                    if t != R.BENCH:
                        info[t] = R.load_info(t)
                        data["info"] = {**data["info"], t: info[t]}       # rooms can start before all are in
                data["info_at"] = time.time()
        except Exception as e:
            data["error"] = f"{type(e).__name__}: {str(e)[:120]}"
        time.sleep(20)


def room_worker(room: dict) -> None:
    trend, value, risk, lead = room["people"]
    analysts = [trend, value, risk]
    time.sleep(random.uniform(0, 6))
    while True:
        tickers = [t for t in room["tickers"] if t in data["prices"] and t in data["info"]]
        if R.BENCH not in data["prices"] or len(tickers) < len(room["tickers"]):
            time.sleep(2)
            continue
        prices, info = data["prices"], data["info"]
        room["pass"] += 1
        m = {t: R.metrics(prices[t], prices[R.BENCH]) for t in tickers}
        with lock:
            room["sparks"] = {t: m[t]["spark"] for t in tickers}
        for t in tickers:
            room["current"], room["phase"] = t, "researching"
            for a in analysts:
                setp(a, "desk", f"pulling {t} data")
            setp(lead, "desk", f"reading up on {t}")
            nap(3)
            setp(trend, "desk", f"charting {t} against its averages")
            setp(value, "desk", f"checking {t} valuation against the room")
            setp(risk, "desk", f"measuring {t} volatility and drawdown")
            nap(3)
            notes = {"trend": R.trend_note(t, m[t], m),
                     "value": R.value_note(t, m[t], info[t], {k: info[k] for k in tickers}),
                     "risk": R.risk_note(t, m[t])}
            for a in analysts:
                say(room, a, notes[a["role"]]["say"])
                setp(a, "desk", f"writing up {t}")
                nap(2.2)
            room["phase"] = "debating"
            for a in analysts + [lead]:
                setp(a, "board", f"debating {t} at the board")
            nap(4.5)
            th = R.thesis(t, m[t], info[t], notes["trend"], notes["value"], notes["risk"])
            with lock:
                room["theses"][t] = th
            say(room, lead, f"{th['stance']} {t}, conviction {th['conviction']}/5. " + (lambda h: h[:1].upper() + h[1:])(th["headline"].split(": ", 1)[-1]) + ".")
            nap(3.5)
        room["current"], room["phase"] = None, "on a break"
        seen = data["prices_at"]
        until = time.time() + 75 * PACE
        while time.time() < until or data["prices_at"] == seen and time.time() < until + 60:
            for a in analysts + [lead]:
                r = random.random()
                setp(a, "coffee" if r < 0.3 else "board" if r < 0.42 else "desk",
                     "getting coffee" if r < 0.3 else "re-reading the board" if r < 0.42 else "waiting for fresh prices")
            nap(7)


@app.get("/api/state")
def state() -> JSONResponse:
    with lock:
        spy = data["prices"].get(R.BENCH)
        market = None
        if spy is not None:
            c = spy["Close"]
            market = {"spy": round(float(c.iloc[-1]), 2), "day": round(float(c.iloc[-1] / c.iloc[-2] - 1), 4),
                      "as_of": str(c.index[-1].date())}
        return JSONResponse({"now": time.time(), "rooms": list(rooms.values()), "feed": feed[-40:], "market": market,
                             "error": data["error"], "loading": not data["prices"]})


@app.get("/")
def index() -> FileResponse:
    return FileResponse(ROOT / "static" / "index.html")


app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")

if __name__ == "__main__":
    threading.Thread(target=data_worker, daemon=True).start()
    for r in rooms.values():
        threading.Thread(target=room_worker, args=(r,), daemon=True).start()
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PORT", "8060")), log_level="warning")
