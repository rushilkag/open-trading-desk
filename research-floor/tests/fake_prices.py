"""Made-up daily prices for the tests, so none of them needs the network."""
import numpy as np
import pandas as pd

TICKERS = ["AAPL", "MSFT", "NVDA", "GOOGL", "META", "AMD", "XOM", "CVX", "COP", "SLB", "EOG", "OXY", "JPM", "BAC", "GS", "MS", "WFC", "C"]


def frames(days: int = 700, seed: int = 7, start: str = "2021-01-04") -> dict:
    """A random walk per ticker and for SPY, each with its own drift and volatility."""
    rng, idx, out = np.random.default_rng(seed), pd.bdate_range(start, periods=days), {}
    for k, t in enumerate(TICKERS + ["SPY"]):
        steps = rng.normal((k % 6 - 2.5) * 0.0004, 0.010 + 0.003 * (k % 4), days)
        out[t] = pd.DataFrame({"Close": 40.0 * (1 + k % 5) * np.exp(np.cumsum(steps)), "Volume": 1e6 * (1 + rng.random(days))}, index=idx)
    return out


def steady(drifts: dict, days: int = 420, start: str = "2021-01-04", price: float = 100.0) -> dict:
    """Each ticker moves by the same percentage every day, so every ranking is known in advance. SPY is flat."""
    idx = pd.bdate_range(start, periods=days)
    mk = lambda d: pd.DataFrame({"Close": price * (1 + d) ** np.arange(days), "Volume": 1e6}, index=idx)
    return {**{t: mk(d) for t, d in drifts.items()}, "SPY": mk(0.0)}


def changed_after(fr: dict, day, seed: int = 99) -> dict:
    """The same history up to and including `day`, and a different future after it."""
    rng, out = np.random.default_rng(seed), {}
    for t, df in fr.items():
        new, late = df.copy(), df.index > pd.Timestamp(day)
        new.loc[late, "Close"] = df.loc[late, "Close"] * np.exp(np.cumsum(rng.normal(0.002, 0.03, int(late.sum()))))
        out[t] = new
    return out
