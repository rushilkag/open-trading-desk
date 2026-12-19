"""Every number the page shows is computed here, from closed candles only.

Each function takes a pandas DataFrame of CLOSED candles with the columns
time (ms, candle open), open, high, low, close, volume, and returns plain Python data.

  waves()        1h   trailing ATR band, flips, trades with 3 targets
  liquidity()    5m   swing pools (smart-money-concepts), sweeps, reversal signals
  hologram()     1d   8 overlapping volume profiles, trend from the last 2 swing highs and lows
  agreement()         when all three point the same way, and which candle made each one agree
  build_state()       the one entry point: drops the forming candle, runs everything
"""
from __future__ import annotations

import contextlib
import io

import numpy as np
import pandas as pd

with contextlib.redirect_stdout(io.StringIO()):  # the library prints a banner on import
    from smartmoneyconcepts import smc

TF_MS = {"5m": 300_000, "15m": 900_000, "1h": 3_600_000, "4h": 14_400_000, "1d": 86_400_000}

# ---- settings (the numbers from the brief) ---------------------------------------------------
ATR_LEN = 14
BAND_MULT = 2.3          # band distance in ATRs
TARGET_STEP = 2.0        # targets are 2 ATR apart
N_TARGETS = 3
SWING_LEN = 5            # smc.swing_highs_lows swing_length
SWING_WINDOW = 300       # candles handed to smc each time a candle closes
REVERSAL_CANDLES = 2     # a close back inside within 2 candles after the sweep
HOLO_DAYS = 80
HOLO_PROFILES = 8
HOLO_BINS = 24
HOLO_SWING_WINDOW = 200


# ---- helpers -----------------------------------------------------------------------------------
def atr(df: pd.DataFrame, n: int = ATR_LEN) -> np.ndarray:
    """Wilder's Average True Range."""
    h, l, c = df["high"].values, df["low"].values, df["close"].values
    prev = np.roll(c, 1)
    tr = np.maximum(h - l, np.maximum(abs(h - prev), abs(l - prev)))
    tr[0] = h[0] - l[0]
    out = np.full(len(df), np.nan)
    if len(df) >= n:
        out[n - 1] = tr[:n].mean()
        for i in range(n, len(df)):
            out[i] = (out[i - 1] * (n - 1) + tr[i]) / n
    return out


_swing_cache: dict[tuple, tuple[int, float] | None] = {}


def confirmed_swings(df: pd.DataFrame, swing_length: int, window: int, key: str) -> list[dict]:
    """Swings exactly as they were known when each candle closed.

    When candle t closes, smc.swing_highs_lows is run on the `window` closed candles ending at t.
    A swing needs `swing_length` later candles, so the only new swing it can show is at t - swing_length.
    If smc marks that candle, the swing is recorded as confirmed at t. Nothing recorded is ever
    changed afterwards, so a swing can never appear, move or vanish in hindsight.
    """
    t_ms, n = df["time"].values, len(df)
    out = []
    for t in range(window - 1, n):
        ck = (key, int(t_ms[t]), swing_length, window)
        if ck not in _swing_cache:
            sub = df.iloc[t - window + 1:t + 1].reset_index(drop=True)
            res = smc.swing_highs_lows(sub, swing_length=swing_length)
            j = window - 1 - swing_length
            v = res["HighLow"].iloc[j]
            _swing_cache[ck] = None if np.isnan(v) else (int(v), float(res["Level"].iloc[j]))
        hit = _swing_cache[ck]
        if hit is not None:
            i = t - swing_length
            out.append({"i": i, "time": int(t_ms[i]), "type": "high" if hit[0] == 1 else "low", "level": hit[1],
                        "volume": float(df["volume"].iloc[i]), "confirm_i": t, "confirm_time": int(t_ms[t])})
    return out


