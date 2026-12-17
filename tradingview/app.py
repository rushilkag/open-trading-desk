#!/usr/bin/env python3
"""Local web app: 3 indicator charts and a signal log. Signals only: this never places an order.

  python app.py            then open http://127.0.0.1:8050
"""
from __future__ import annotations

import os
import threading
import time
from pathlib import Path

import uvicorn
from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

import signals as S
from data import SYMBOL, Feed

ROOT = Path(__file__).resolve().parent
REFRESH_S = int(os.environ.get("REFRESH_S", "10"))
app = FastAPI(title="3 indicators")
box: dict = {"state": None, "error": "loading candles...", "version": 0}


def worker() -> None:
    feed = None
    while True:
        try:
            if feed is None:
                feed = Feed()
                feed.load_all()
            else:
                for tf in feed.candles:
                    feed.refresh(tf)
            now = int(time.time() * 1000)
            st = S.build_state(feed.candles, now)
            st["meta"] = {
                "symbol": SYMBOL, "exchange": feed.name, "server_time": now,
                "settings": {"atr_len": S.ATR_LEN, "band_mult": S.BAND_MULT, "target_step": S.TARGET_STEP,
                             "swing_len": S.SWING_LEN, "reversal_candles": S.REVERSAL_CANDLES,
                             "holo_days": S.HOLO_DAYS, "holo_profiles": S.HOLO_PROFILES}}
            box.update(state=st, error=None, version=box["version"] + 1)
        except Exception as e:  # keep the last good state on screen and say what went wrong
            box["error"] = f"{type(e).__name__}: {str(e)[:160]}"
            if box["state"] is None:
                feed = None
        time.sleep(REFRESH_S)


@app.get("/api/state")
def state() -> JSONResponse:
    if box["state"] is None:
        return JSONResponse({"loading": True, "error": box["error"]})
    return JSONResponse({**box["state"], "version": box["version"], "error": box["error"]})


@app.get("/")
def index() -> FileResponse:
    return FileResponse(ROOT / "static" / "index.html")


app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")

if __name__ == "__main__":
    threading.Thread(target=worker, daemon=True).start()
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PORT", "8050")), log_level="warning")
