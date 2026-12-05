"""100 separate BTC price paths from Kronos-small (github.com/shiyu-coder/Kronos, MIT).

Input: the last 400 closed five-minute candles. Output: 44 candles ahead, one row per path.
The paths are samples from a model, not a prediction you can trade on.
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).parent
_STATE: dict = {}

LOOKBACK, PRED_LEN, N_PATHS = 400, 44, 100


def _predictor():
    if "p" not in _STATE:
        sys.path.insert(0, str(HERE / "vendor" / "Kronos"))
        import torch
        from model import Kronos, KronosPredictor, KronosTokenizer
        torch.set_grad_enabled(False)
        import os
        # leave one core for the screen itself
        torch.set_num_threads(max(1, (os.cpu_count() or 2) - 1))
        tok = KronosTokenizer.from_pretrained("NeoQuasar/Kronos-Tokenizer-base")
        model = Kronos.from_pretrained("NeoQuasar/Kronos-small")
        device = "cuda:0" if torch.cuda.is_available() else "cpu"
        _STATE["p"] = KronosPredictor(model, tok, device=device, max_context=512)
    return _STATE["p"]


def paths(candles, n_paths: int = N_PATHS, pred_len: int = PRED_LEN, lookback: int = LOOKBACK):
    """candles: DataFrame with timestamps, open, high, low, close, volume (closed candles only).
    Returns (future_timestamps, closes) where closes has shape (n_paths, pred_len)."""
    import numpy as np
    import pandas as pd
    sys.path.insert(0, str(HERE / "vendor" / "Kronos"))
    from model.kronos import calc_time_stamps

    p = _predictor()
    df = candles.tail(lookback).reset_index(drop=True).copy()
    if len(df) < lookback:
        raise ValueError(f"need {lookback} candles, got {len(df)}")
    df["amount"] = df["volume"] * df[["open", "high", "low", "close"]].mean(axis=1)
    step = df["timestamps"].iloc[-1] - df["timestamps"].iloc[-2]
    y_ts = pd.Series([df["timestamps"].iloc[-1] + step * (i + 1) for i in range(pred_len)])

    x = df[["open", "high", "low", "close", "volume", "amount"]].values.astype(np.float32)
    mean, std = x.mean(axis=0), x.std(axis=0)
    xn = np.clip((x - mean) / (std + 1e-5), -p.clip, p.clip)
    xs = calc_time_stamps(df["timestamps"]).values.astype(np.float32)
    ys = calc_time_stamps(y_ts).values.astype(np.float32)

    # the same history n_paths times, one sample each: every row is its own path (not averaged)
    rep = lambda a: np.repeat(a[np.newaxis, :], n_paths, axis=0)
    preds = p.generate(rep(xn), rep(xs), rep(ys), pred_len, T=1.0, top_k=0, top_p=0.9,
                       sample_count=1, verbose=False)
    closes = preds[:, :, 3] * (std[3] + 1e-5) + mean[3]
    return list(y_ts), np.asarray(closes, dtype=float)
