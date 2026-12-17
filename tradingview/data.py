"""Candles through ccxt. Public market data only: no API key is used anywhere in this project."""
from __future__ import annotations

import os
import time

import ccxt
import pandas as pd

from signals import TF_MS

SYMBOL = os.environ.get("SYMBOL", "BTC/USDT")
# Binance first, as asked. Binance refuses some countries (HTTP 451); then the next exchange is used.
EXCHANGES = [x.strip() for x in os.environ.get("EXCHANGES", "binance,okx,gateio").split(",")]
HISTORY = {"5m": 1500, "15m": 600, "1h": 1000, "4h": 600, "1d": 500}   # candles kept per timeframe
COLS = ["time", "open", "high", "low", "close", "volume"]


class Feed:
    def __init__(self) -> None:
        self.ex, self.name = None, None
        self.candles: dict[str, pd.DataFrame] = {}
        errors = []
        for name in EXCHANGES:
            try:
                opts = {"enableRateLimit": True, "timeout": 20000}
                proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
                if proxy:
                    opts["httpsProxy"] = proxy
                ex = getattr(ccxt, name)(opts)
                ex.fetch_ohlcv(SYMBOL, "1h", limit=2)
                self.ex, self.name = ex, name
                break
            except Exception as e:  # try the next exchange
                errors.append(f"{name}: {type(e).__name__}")
        if self.ex is None:
            raise RuntimeError("No exchange reachable (" + "; ".join(errors) + ")")

    def _page(self, tf: str, since: int, limit: int = 300) -> list:
        return self.ex.fetch_ohlcv(SYMBOL, tf, since=since, limit=limit)

    def load(self, tf: str) -> None:
        """Full history for one timeframe, paged forward from the oldest candle wanted."""
        ms, want = TF_MS[tf], HISTORY[tf]
        since = (int(time.time() * 1000) // ms - want) * ms
        rows: dict[int, list] = {}
        while True:
            page = self._page(tf, since)
            if not page:
                break
            for r in page:
                rows[r[0]] = r
            nxt = page[-1][0] + ms
            if nxt <= since or nxt > time.time() * 1000:
                break
            since = nxt
        self.candles[tf] = pd.DataFrame(sorted(rows.values()), columns=COLS).astype({"time": "int64"})

    def load_all(self) -> None:
        for tf in HISTORY:
            self.load(tf)

    def refresh(self, tf: str) -> None:
        """Latest few candles: updates the forming one and appends any that closed."""
        df = self.candles[tf]
        page = self._page(tf, int(df["time"].iloc[-3]), limit=50)
        if not page:
            return
        new = pd.DataFrame(page, columns=COLS).astype({"time": "int64"})
        df = pd.concat([df[df["time"] < new["time"].iloc[0]], new]).reset_index(drop=True)
        self.candles[tf] = df.iloc[-(HISTORY[tf] + 5):].reset_index(drop=True)
