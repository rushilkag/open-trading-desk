"""The research itself. Every number a researcher says comes from a function in this file,
computed from Yahoo Finance prices and company figures. Nothing in this file trades.

Three analysts look at each stock, then the room lead weighs them into one thesis:
  trend_note()       momentum and moving averages
  value_note()       valuation, growth and how stretched the price is
  risk_note()        volatility, beta and drawdown
  thesis()           the lead's call: LONG idea, SHORT idea or WATCH, with what would prove it wrong
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import yfinance as yf

# Each room runs one book. "style" tilts its position sizes (see fund.room_weights).
ROOMS = {
    "tech":   {"name": "Tech",      "color": "#3b6cff", "style": "momentum", "tickers": ["AAPL", "MSFT", "NVDA", "GOOGL", "META", "AMD"]},
    "energy": {"name": "Oil & Gas", "color": "#d9822b", "style": "trend",    "tickers": ["XOM", "CVX", "COP", "SLB", "EOG", "OXY"]},
    "banks":  {"name": "Banks",     "color": "#2fa36b", "style": "value",    "tickers": ["JPM", "BAC", "GS", "MS", "WFC", "C"]},
}
BENCH = "SPY"
INFO_KEYS = ["shortName", "trailingPE", "forwardPE", "revenueGrowth", "earningsGrowth", "profitMargins", "marketCap"]


# ---- data -------------------------------------------------------------------------------------
def load_prices() -> dict[str, pd.DataFrame]:
    tickers = [t for r in ROOMS.values() for t in r["tickers"]] + [BENCH]
    raw = yf.download(tickers, period="2y", auto_adjust=True, progress=False, group_by="ticker", threads=True)
    out = {}
    for t in tickers:
        try:
            d = raw[t].dropna(subset=["Close"])
        except KeyError:
            continue
        if len(d) >= 260:
            out[t] = d
    return out


def clean_info(raw) -> dict:
    """The company figures the floor uses, out of whatever Yahoo sent. A figure is kept only as a finite number and a
    name only as text: Yahoo sometimes sends "Infinity", NaN or a word where a number belongs, and one of those in a
    comparison would break a room's pass. Missing and unusable ones are simply left out."""
    out = {}
    for k in INFO_KEYS if isinstance(raw, dict) else ():
        x = raw.get(k)
        if k == "shortName":
            if isinstance(x, str) and x.strip():
                out[k] = x.strip()[:80]
        elif isinstance(x, (int, float)) and not isinstance(x, bool) and np.isfinite(x):
            out[k] = float(x) if isinstance(x, float) else x
    return out


def load_info(ticker: str) -> dict:
    """Company figures from Yahoo (clean_info). Missing ones are simply left out."""
    try:
        return clean_info(yf.Ticker(ticker).info)
    except Exception:
        return {}


# ---- numbers -----------------------------------------------------------------------------------
def rsi(close: pd.Series, n: int = 14) -> float:
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return float(100 - 100 / (1 + up.iloc[-1] / max(dn.iloc[-1], 1e-12)))


def metrics(df: pd.DataFrame, bench: pd.DataFrame) -> dict:
    c, v = df["Close"], df["Volume"]
    ret = lambda n: float(c.iloc[-1] / c.iloc[-1 - n] - 1)
    b = bench["Close"]
    r, rb = c.pct_change().iloc[-252:], b.pct_change().reindex(c.index).iloc[-252:]
    ok = r.notna() & rb.notna()
    hi, lo = float(c.iloc[-252:].max()), float(c.iloc[-252:].min())
    ma50, ma200 = float(c.iloc[-50:].mean()), float(c.iloc[-200:].mean())
    return {
        "price": float(c.iloc[-1]), "date": str(c.index[-1].date()),
        "ret_1m": ret(21), "ret_3m": ret(63), "ret_6m": ret(126), "ret_12m": ret(252),
        "mom_12_1": float(c.iloc[-22] / c.iloc[-253] - 1),               # 12 months, skipping the latest month
        "rel_3m": ret(63) - float(b.iloc[-1] / b.iloc[-64] - 1),         # against the S&P 500 ETF
        "ma50": ma50, "ma200": ma200, "vs_ma50": float(c.iloc[-1] / ma50 - 1), "vs_ma200": float(c.iloc[-1] / ma200 - 1),
        "rsi": rsi(c), "vol": float(c.pct_change().iloc[-30:].std() * np.sqrt(252)),
        "beta": float(np.cov(r[ok], rb[ok])[0, 1] / np.var(rb[ok], ddof=1)),
        "high_52w": hi, "low_52w": lo, "from_high": float(c.iloc[-1] / hi - 1),
        "max_dd_1y": float((c.iloc[-252:] / c.iloc[-252:].cummax() - 1).min()),
        "volume_ratio": float(v.iloc[-20:].mean() / max(v.iloc[-60:].mean(), 1)),
        "spark": [round(float(x), 2) for x in c.iloc[-40:]],
    }


def pct(x: float, signed: bool = True) -> str:
    return f"{x * 100:+.1f}%" if signed else f"{x * 100:.1f}%"


def clamp(x: float) -> float:
    return float(max(-1.0, min(1.0, x)))


# ---- the three analysts -------------------------------------------------------------------------
def trend_note(t: str, m: dict, peers: dict[str, dict]) -> dict:
    """Momentum: 12-month return skipping the last month, the moving averages, strength against the index and the room."""
    rank = sorted(peers, key=lambda k: peers[k]["ret_3m"], reverse=True).index(t) + 1
    stack = (m["price"] > m["ma50"]) + (m["ma50"] > m["ma200"]) + (m["price"] > m["ma200"])
    score = clamp(0.45 * np.tanh(m["mom_12_1"] / 0.30) + 0.30 * (stack - 1.5) / 1.5 + 0.25 * np.tanh(m["rel_3m"] / 0.12))
    pts = [f"12-month momentum (skipping the last month) is {pct(m['mom_12_1'])}",
           f"price is {pct(m['vs_ma50'])} vs its 50-day average and {pct(m['vs_ma200'])} vs its 200-day",
           f"3-month return {pct(m['ret_3m'])}, which is {pct(m['rel_3m'])} against the S&P 500 and #{rank} of {len(peers)} in this room"]
    say = (f"{t} trend is up: {pct(m['mom_12_1'])} momentum, above both averages" if score > 0.3 else
           f"{t} trend is down: {pct(m['ret_3m'])} in 3 months, under its 200-day" if score < -0.3 else
           f"{t} has no clear trend: {pct(m['ret_3m'])} in 3 months")
    return {"role": "trend", "score": round(score, 2), "points": pts, "say": say}


def value_note(t: str, m: dict, info: dict, peers_info: dict[str, dict]) -> dict:
    """Valuation against the room, growth, and how stretched the price is (RSI, distance from the 52-week high)."""
    pts, parts = [], []
    pe = info.get("forwardPE") or info.get("trailingPE")
    room_pes = [i.get("forwardPE") or i.get("trailingPE") for i in peers_info.values()]
    room_pes = [x for x in room_pes if x and 0 < x < 200]
    if pe and 0 < pe < 200 and len(room_pes) >= 3:
        med = float(np.median(room_pes))
        parts.append(clamp((med - pe) / med))
        pts.append(f"P/E {pe:.1f} against a room median of {med:.1f}")
    g = info.get("revenueGrowth")
    if g is not None:
        parts.append(clamp(g / 0.20))
        pts.append(f"revenue growth {pct(g)} year on year" + (f", profit margin {pct(info['profitMargins'], False)}" if info.get("profitMargins") is not None else ""))
    stretch = clamp((50 - m["rsi"]) / 30)               # oversold is a plus, overbought a minus
    parts.append(0.6 * stretch)
    pts.append(f"RSI 14 is {m['rsi']:.0f} and price is {pct(m['from_high'])} from its 52-week high")
    score = clamp(float(np.mean(parts)))
    say = (f"{t} looks cheap for this room" + (f" at {pe:.0f}x earnings" if pe else "") if score > 0.25 else
           f"{t} looks stretched: RSI {m['rsi']:.0f}" + (f", {pe:.0f}x earnings" if pe else "") if score < -0.25 else
           f"{t} is fairly priced, nothing stands out")
    return {"role": "value", "score": round(score, 2), "points": pts, "say": say}


def risk_note(t: str, m: dict) -> dict:
    """How rough the ride is. Risk never makes an idea, it only shrinks it."""
    penalty = float(min(1.0, max(0.0, (m["vol"] - 0.25) / 0.45) * 0.6 + max(0.0, (m["beta"] - 1.2) / 1.5) * 0.2
                        + max(0.0, (-m["max_dd_1y"] - 0.25) / 0.5) * 0.2))
    level = "high" if penalty > 0.45 else "medium" if penalty > 0.15 else "low"
    pts = [f"30-day volatility {pct(m['vol'], False)} a year, beta {m['beta']:.2f} to the S&P 500",
           f"worst drop in the last year {pct(m['max_dd_1y'])}",
           f"recent volume is {m['volume_ratio']:.2f}x its 3-month average"]
    say = f"{t} risk is {level}: {pct(m['vol'], False)} volatility, worst drop {pct(m['max_dd_1y'])}"
    return {"role": "risk", "score": round(-penalty, 2), "level": level, "points": pts, "say": say}


# ---- the lead -----------------------------------------------------------------------------------
def thesis(t: str, m: dict, info: dict, tr: dict, va: dict, ri: dict) -> dict:
    """Weighs the three notes. Trend counts 55%, value 45%, and risk scales the result down."""
    raw = 0.55 * tr["score"] + 0.45 * va["score"]
    score = raw * (1 - 0.5 * -ri["score"])
    stance = "LONG" if score >= 0.22 else "SHORT" if score <= -0.22 else "WATCH"
    conviction = int(min(5, max(1, round(abs(score) * 6))))
    agree = (tr["score"] > 0) == (va["score"] > 0)
    name = info.get("shortName", t)
    if stance == "LONG":
        head = f"{name}: trend and value both point up" if agree else (
            f"{name}: strong trend outweighs a full price" if tr["score"] > va["score"] else f"{name}: cheap enough to buy against a weak trend")
        wrong = f"a daily close under the 200-day average ({m['ma200']:,.2f})" if m["price"] > m["ma200"] else f"a new 52-week low under {m['low_52w']:,.2f}"
    elif stance == "SHORT":
        head = f"{name}: weak trend and no value support" if agree else (
            f"{name}: falling and not yet cheap" if tr["score"] < va["score"] else f"{name}: too stretched for the trend to carry")
        wrong = f"a daily close back over the 50-day average ({m['ma50']:,.2f})" if m["price"] < m["ma50"] else f"a new 52-week high over {m['high_52w']:,.2f}"
    else:
        head = f"{name}: the analysts disagree, no call" if not agree else f"{name}: signals too weak for a call"
        wrong = f"revisit on a close above {max(m['ma50'], m['ma200']):,.2f} or below the 52-week low {m['low_52w']:,.2f}"
    notes = {"trend": tr, "value": va, "risk": ri}
    bull = [p for n in (tr, va) if n["score"] > 0 for p in n["points"][:2]]
    bear = [p for n in (tr, va) if n["score"] <= 0 for p in n["points"][:2]] + ([ri["points"][0]] if ri["level"] != "low" else [])
    return {"ticker": t, "name": name, "stance": stance, "score": round(score, 2), "conviction": conviction,
            "headline": head, "for": bull, "against": bear, "wrong_if": wrong, "risk": ri["level"],
            "price": round(m["price"], 2), "as_of": m["date"], "ret_3m": round(m["ret_3m"], 4), "notes": notes,
            "market_cap": info.get("marketCap")}
