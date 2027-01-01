"""What the floor's terminal can show: headlines, earnings dates and three macro prices.

Staff use this for talk only. Nothing in here reaches a strategy, a weight, a price or a fill, and it could
not be used that way without breaking the no-hindsight rule: news is live, calls are made on the prior close.

  headlines(ticker)   latest stories that name the company
  earnings(ticker)    next earnings date and what analysts expect
  macro()             gold, oil and the 10-year yield
  chart(ticker, closes)   where the price sits against its own past (from prices the floor already has)

Sources: Yahoo Finance per stock (through yfinance), plus the RSS feeds and macro quotes of the Bloomberg-style
terminal in ../bloomberg-terminal (its feeds.py is loaded as a library when that folder and `feedparser` are present;
without them only Yahoo is used).

One background thread (worker) does every network call and fills `store`. The functions above only read `store`,
so a room never waits on the network, and tests never touch it. Headlines are outside text: they are shown and
quoted, never obeyed.
"""
from __future__ import annotations

import importlib.util
import re
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

TERMINAL = Path(__file__).resolve().parent.parent / "bloomberg-terminal" / "feeds.py"
REFRESH_S, EARNINGS_REFRESH_S = 10 * 60, 6 * 3600
MACRO_ROWS = {"GC1": "Gold", "CL1": "Oil (WTI)", "USGG10YR": "US 10-year yield"}
# A story counts for a stock only if its headline uses one of these words (or the ticker itself).
NAMES = {"AAPL": ["apple", "iphone"], "MSFT": ["microsoft"], "NVDA": ["nvidia"], "GOOGL": ["google", "alphabet"],
         "META": ["Meta", "facebook", "instagram", "zuckerberg"], "AMD": ["advanced micro"],
         "XOM": ["exxon"], "CVX": ["chevron"], "COP": ["conocophillips", "conoco"], "SLB": ["schlumberger"],
         "EOG": ["eog resources"], "OXY": ["occidental"],
         "JPM": ["jpmorgan", "jp morgan", "dimon"], "BAC": ["bank of america", "bofa"], "GS": ["goldman"],
         "MS": ["morgan stanley"], "WFC": ["wells fargo"], "C": ["citigroup", "Citi"]}

store = {"stories": {}, "earnings": {}, "macro": [], "at": 0.0, "earnings_at": 0.0, "status": "not loaded", "sources": []}
_lock = threading.Lock()
_feeds = None


def clean(text, limit: int = 150) -> str:
    """One line of plain text, cut to `limit` characters."""
    s = " ".join(str(text or "").split())
    return s if len(s) <= limit else s[:limit - 1].rstrip() + "…"


def about(ticker: str, text: str) -> bool:
    """Does this text name the company? A name written with a capital must match as a whole word, capitals included
    ("Meta", "Citi"); one in lower case matches anywhere. Tickers of three letters or more also count, in capitals."""
    low = text.lower()
    words = ([ticker] if len(ticker) >= 3 else []) + [n for n in NAMES.get(ticker, []) if n != n.lower()]
    return any(re.search(rf"(?<![A-Za-z]){re.escape(w)}(?![A-Za-z])", text) for w in words) \
        or any(n in low for n in NAMES.get(ticker, []) if n == n.lower())


def _age(t: float, now: float | None = None) -> str:
    s = max(0.0, (now or time.time()) - t)
    return f"{int(s // 60)}m ago" if s < 3600 else f"{int(s // 3600)}h ago" if s < 86400 else f"{int(s // 86400)}d ago"


# ---- reading the store (never the network) ----
def stories(ticker: str, limit: int = 4) -> list[dict]:
    with _lock:
        return [dict(s) for s in store["stories"].get(ticker, [])[:limit]]


def headlines(ticker: str, limit: int = 4) -> list[str]:
    got = stories(ticker, limit)
    return [f"{s['title']} ({s['source']}, {_age(s['t'])})" for s in got] or [f"No recent headlines that name {ticker}."]


def earnings(ticker: str) -> list[str]:
    with _lock:
        e = dict(store["earnings"].get(ticker) or {})
    if not e.get("date"):
        return [f"No earnings date on file for {ticker}."]
    out = [f"{ticker} next reports earnings on {e['date']} (an estimate until the company confirms it)."]
    if e.get("eps") is not None:
        span = f", range {e['eps_low']:.2f} to {e['eps_high']:.2f}" if e.get("eps_low") is not None and e.get("eps_high") is not None else ""
        out.append(f"Analysts expect earnings per share of {e['eps']:.2f}{span}.")
    return out


def macro() -> list[str]:
    with _lock:
        rows = list(store["macro"])
    return [f"{r['name']}: {r['last']:,.2f}" + (f" ({r['pct']:+.2f}% today)" if r.get("pct") is not None else "") for r in rows] \
        or ["No macro prices loaded yet."]


def chart(ticker: str, closes) -> list[str]:
    """Where the price sits against its own past. `closes` are the daily closes the room is allowed to see, oldest first."""
    c = [float(x) for x in closes]
    if len(c) < 30:
        return [f"Not enough price history for {ticker}."]
    back = lambda n: f"{(c[-1] / c[-1 - n] - 1) * 100:+.1f}%" if len(c) > n else "n/a"
    year = c[-252:]
    out = [f"{ticker} closed at {c[-1]:,.2f}. Change over 5 days {back(5)}, 21 days {back(21)}, 63 days {back(63)}.",
           f"One-year range {min(year):,.2f} to {max(year):,.2f}; the close is {(c[-1] / max(year) - 1) * 100:+.1f}% from the high."]
    if len(c) >= 200:
        out.append(f"50-day average {sum(c[-50:]) / 50:,.2f}, 200-day average {sum(c[-200:]) / 200:,.2f}.")
    return out


def status() -> dict:
    with _lock:
        return {"status": store["status"], "at": store["at"] or None, "sources": list(store["sources"]),
                "stories": sum(len(v) for v in store["stories"].values())}


# ---- filling the store (network; only ever called from worker) ----
def terminal_feeds():
    """The terminal's feeds.py as a module, or None when the folder or one of its libraries is missing."""
    global _feeds
    if _feeds is None:
        try:
            import feedparser  # noqa: F401  (feeds.news needs it; fail here, not on every refresh)
            spec = importlib.util.spec_from_file_location("terminal_feeds", TERMINAL)
            mod = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = mod                     # its dataclasses look themselves up here while loading
            spec.loader.exec_module(mod)
            _feeds = mod
        except Exception:
            _feeds = False
    return _feeds or None


def yahoo_stories(ticker: str, raw: list) -> list[dict]:
    """Yahoo's stories for one stock, newest first, keeping only those that name the company."""
    out = []
    for item in raw or []:
        c = item.get("content") if isinstance(item, dict) else None
        if not isinstance(c, dict) or not c.get("title"):
            continue
        title = clean(c["title"])
        if not about(ticker, title):                         # the summary names too many other companies to count
            continue
        try:
            t = datetime.fromisoformat(str(c.get("pubDate")).replace("Z", "+00:00")).timestamp()
        except ValueError:
            continue
        out.append({"t": t, "source": clean((c.get("provider") or {}).get("displayName") or "Yahoo", 30), "title": title})
    return sorted(out, key=lambda s: -s["t"])


def refresh(tickers: list[str]) -> None:
    import yfinance as yf
    found, sources, feeds = {t: [] for t in tickers}, [], terminal_feeds()
    for t in tickers:
        try:
            found[t] = yahoo_stories(t, yf.Ticker(t).news)
        except Exception:
            pass
    if any(found.values()):
        sources.append("Yahoo Finance")
    macro_rows = []
    if feeds is not None:
        try:
            wire, _ = feeds.news(200)
            for s in wire:
                for t in tickers:
                    if about(t, s.title):
                        found[t].append({"t": s.time.timestamp(), "source": clean(s.source, 30), "title": clean(s.title)})
            sources.append("terminal news feeds")
        except Exception:
            pass
        try:
            for q in feeds.macro():
                if q.ticker in MACRO_ROWS and q.last is not None:
                    macro_rows.append({"name": MACRO_ROWS[q.ticker], "last": float(q.last), "pct": None if q.pct is None else float(q.pct)})
            if macro_rows:
                sources.append("terminal macro quotes")
        except Exception:
            pass
    for t, items in found.items():
        seen, uniq = set(), []
        for s in sorted(items, key=lambda s: -s["t"]):
            k = s["title"].lower()[:60]
            if k not in seen:
                seen.add(k)
                uniq.append(s)
        found[t] = uniq[:8]
    cal = None
    if time.time() - store["earnings_at"] > EARNINGS_REFRESH_S:
        cal = {}
        for t in tickers:
            try:
                c = yf.Ticker(t).calendar or {}
                today = datetime.now(timezone.utc).date()
                dates = [d for d in c.get("Earnings Date") or [] if d >= today]
                num = lambda k: float(c[k]) if c.get(k) is not None else None
                if dates:
                    cal[t] = {"date": str(min(dates)), "eps": num("Earnings Average"), "eps_low": num("Earnings Low"), "eps_high": num("Earnings High")}
            except Exception:
                pass
    with _lock:
        for t, items in found.items():
            if items or t not in store["stories"]:           # a failed fetch keeps the stories already held
                store["stories"][t] = items
        if macro_rows:
            store["macro"] = macro_rows
        if cal:
            store["earnings"], store["earnings_at"] = cal, time.time()
        store["at"], store["sources"] = time.time(), sources
        store["status"] = "ready" if sources else "no source reachable"


def worker(tickers: list[str]) -> None:
    while True:
        try:
            refresh(tickers)
        except Exception as e:
            store["status"] = f"{type(e).__name__}: {str(e)[:80]}"
        time.sleep(REFRESH_S)
