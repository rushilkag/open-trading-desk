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


