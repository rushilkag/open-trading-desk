"""Live data feeds for the terminal. Every number on screen comes from a call in this file.

Sources
  quotes (indices, stocks, FX, futures) ... Yahoo Finance via OpenBB / yfinance
  US 10Y yield ............................ FRED series DGS10 via OpenBB (needs FRED_API_KEY)
  crypto quotes + BTC candles ............. public exchange API via ccxt, no key
  news .................................... public RSS via feedparser
  forecast ................................ Kronos-small (see kronos_paths.py)

No function here places an order or needs an exchange key.
"""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).parent
UTC = timezone.utc

# ---------------------------------------------------------------- universe
# (display ticker, name, Yahoo symbol, ISO-2 country)
INDICES = [
    ("SPX", "S&P 500", "^GSPC", "US"),
    ("CCMP", "Nasdaq Composite", "^IXIC", "US"),
    ("NDX", "Nasdaq 100", "^NDX", "US"),
    ("INDU", "Dow Jones Industrial Avg", "^DJI", "US"),
    ("RTY", "Russell 2000", "^RUT", "US"),
    ("VIX", "CBOE Volatility Index", "^VIX", "US"),
    ("DAX", "DAX", "^GDAXI", "DE"),
    ("UKX", "FTSE 100", "^FTSE", "GB"),
    ("N225", "Nikkei 225", "^N225", "JP"),
    ("HSI", "Hang Seng", "^HSI", "HK"),
    ("KOSPI", "KOSPI Composite", "^KS11", "KR"),
]

STOCKS = [
    ("NVDA", "NVIDIA Corp"), ("TSLA", "Tesla Inc"), ("PLTR", "Palantir Tech Inc"),
    ("AMD", "Adv Micro Devices"), ("AAPL", "Apple Inc"), ("MSFT", "Microsoft Corp"),
    ("META", "Meta Platforms"), ("GOOGL", "Alphabet Inc"), ("AMZN", "Amazon.com Inc"),
    ("AVGO", "Broadcom Inc"), ("MSTR", "Strategy Inc"), ("COIN", "Coinbase Global"),
]

# (display ticker, name, source, source symbol)
MACRO = [
    ("BTCUSD", "Bitcoin (USD)", "crypto", "BTC"),
    ("ETHUSD", "Ethereum (USD)", "crypto", "ETH"),
    ("SOLUSD", "Solana (USD)", "crypto", "SOL"),
    ("XRPUSD", "XRP (USD)", "crypto", "XRP"),
    ("GC1", "Gold Fut (USD/oz)", "yahoo", "GC=F"),
    ("CL1", "WTI Crude (USD/bbl)", "yahoo", "CL=F"),
    ("USGG10YR", "US 10Y Treasury Yield", "fred", "DGS10"),
    ("DXY", "US Dollar Index", "yahoo", "DX-Y.NYB"),
    ("EURUSD", "EUR / USD", "yahoo", "EURUSD=X"),
    ("USDJPY", "USD / JPY", "yahoo", "JPY=X"),
    ("SI1", "Silver Fut (USD/oz)", "yahoo", "SI=F"),
]

# ISO-3 country -> Yahoo symbol of its main equity index (world map colours)
COUNTRY_INDEX = {
    "USA": "^GSPC", "CAN": "^GSPTSE", "MEX": "^MXX", "BRA": "^BVSP",     "GBR": "^FTSE", "DEU": "^GDAXI", "FRA": "^FCHI", "ESP": "^IBEX",
    "ITA": "FTSEMIB.MI", "NLD": "^AEX", "CHE": "^SSMI", "SWE": "^OMX", "BEL": "^BFX",
    "AUT": "^ATX", "NOR": "OSEBX.OL", "DNK": "^OMXC25", "FIN": "^OMXH25",     "PRT": "PSI20.LS", "GRC": "GD.AT", "IRL": "^ISEQ", "TUR": "XU100.IS", "ISR": "^TA125.TA",
    "ZAF": "^J203.JO", "IND": "^BSESN", "CHN": "000001.SS",
    "JPN": "^N225", "KOR": "^KS11", "TWN": "^TWII", "IDN": "^JKSE", "MYS": "^KLSE",
    "SGP": "^STI", "AUS": "^AXJO", "NZL": "^NZ50",     }

# what the command line accepts in front of GP, beyond raw Yahoo symbols
ALIASES = {t: y for t, _, y, _ in INDICES}
ALIASES.update({t: s for t, _, src, s in MACRO if src == "yahoo"})
ALIASES.update({"BTCUSD": "BTC-USD", "ETHUSD": "ETH-USD", "SOLUSD": "SOL-USD", "XRPUSD": "XRP-USD",
                "BTC": "BTC-USD", "ETH": "ETH-USD", "SOL": "SOL-USD", "XRP": "XRP-USD",
                "USGG10YR": "^TNX", "GOLD": "GC=F", "OIL": "CL=F"})


@dataclass
class Quote:
    ticker: str
    name: str
    last: float | None = None
    chg: float | None = None
    pct: float | None = None
    time: datetime | None = None
    source: str = ""
    symbol: str = ""
    country: str = ""
    error: str = ""
    dated_only: bool = False  # True when the source only gives a date (daily bar), not a trade time


def now_utc() -> datetime:
    return datetime.now(UTC)


def _to_utc(ts) -> datetime:
    import pandas as pd
    ts = pd.Timestamp(ts)
    if ts.tzinfo is None:
        ts = ts.tz_localize("UTC")
    return ts.tz_convert("UTC").to_pydatetime()


# ---------------------------------------------------------------- Yahoo
def _frame_for(df, sym):
    """One ticker's columns out of a yfinance download, whatever its shape."""
    import pandas as pd
    if df is None or len(df) == 0:
        return None
    if isinstance(df.columns, pd.MultiIndex):
        lvl0 = df.columns.get_level_values(0)
        if sym in lvl0:
            return df[sym]
        lvl1 = df.columns.get_level_values(1)
        if sym in lvl1:
            return df.xs(sym, axis=1, level=1)
        return None
    return df


# exchange timezone per Yahoo symbol (default New York). Used to find which daily bar is "yesterday".
SYMBOL_TZ = {"^GDAXI": "Europe/Berlin", "^FTSE": "Europe/London", "^N225": "Asia/Tokyo",
             "^HSI": "Asia/Hong_Kong", "^KS11": "Asia/Seoul", "EURUSD=X": "Europe/London",
             "JPY=X": "Europe/London"}


def yahoo_quotes(symbols: list[str], intraday: bool = True) -> dict[str, dict]:
    """symbol -> {last, prev, time}. last = latest 1-minute close of the current session,
    prev = the latest daily close dated before that session (dates in the exchange's timezone)."""
    import pandas as pd
    import yfinance as yf
    symbols = list(dict.fromkeys(symbols))
    out: dict[str, dict] = {}
    daily = yf.download(symbols, period="7d", interval="1d", group_by="ticker",
                        progress=False, threads=True, auto_adjust=False)
    intra = None
    if intraday:
        try:
            intra = yf.download(symbols, period="1d", interval="1m", group_by="ticker",
                                progress=False, threads=True, auto_adjust=False)
        except Exception:
            intra = None
    for s in symbols:
        try:
            d = _frame_for(daily, s)
            closes = d["Close"].dropna() if d is not None else []
            if len(closes) == 0:
                out[s] = {"error": "no data"}
                continue
            last, t = float(closes.iloc[-1]), _to_utc(closes.index[-1])
            dated_only = True
            prev = float(closes.iloc[-2]) if len(closes) > 1 else None
            i = _frame_for(intra, s) if intra is not None else None
            if i is not None:
                ic = i["Close"].dropna()
                if len(ic):
                    last, t, dated_only = float(ic.iloc[-1]), _to_utc(ic.index[-1]), False
                    session = pd.Timestamp(t).tz_convert(SYMBOL_TZ.get(s, "America/New_York")).date()
                    days = pd.DatetimeIndex(closes.index).tz_localize(None).date
                    before = closes[[d < session for d in days]]
                    prev = float(before.iloc[-1]) if len(before) else None
            out[s] = {"last": last, "prev": prev, "time": t, "dated_only": dated_only}
        except Exception as e:  # one bad symbol must not blank the panel
            out[s] = {"error": f"{type(e).__name__}: {e}"[:80]}
    return out


def _quote(ticker, name, sym, raw, source, country="") -> Quote:
    r = raw.get(sym) or {"error": "no data"}
    if "error" in r:
        return Quote(ticker, name, source=source, symbol=sym, country=country, error=r["error"])
    last, prev = r["last"], r.get("prev")
    chg = last - prev if prev else None
    pct = chg / prev * 100 if prev else None
    return Quote(ticker, name, last, chg, pct, r.get("time"), source, sym, country,
                 dated_only=r.get("dated_only", False))


def indices() -> list[Quote]:
    raw = yahoo_quotes([y for _, _, y, _ in INDICES])
    return [_quote(t, n, y, raw, "Yahoo", c) for t, n, y, c in INDICES]


def stocks() -> list[Quote]:
    raw = yahoo_quotes([t for t, _ in STOCKS])
    return [_quote(t, n, t, raw, "Yahoo", "US") for t, n in STOCKS]


def country_moves() -> dict[str, float]:
    """ISO-3 -> % change of the country's index over its latest session."""
    raw = yahoo_quotes(list(COUNTRY_INDEX.values()), intraday=False)
    out = {}
    for iso, sym in COUNTRY_INDEX.items():
        r = raw.get(sym, {})
        if r.get("last") and r.get("prev"):
            out[iso] = (r["last"] - r["prev"]) / r["prev"] * 100
    return out


def history(symbol: str, years: float = 2.0, warmup_days: int = 300):
    """Daily candles through OpenBB (Yahoo provider). Returns a DataFrame with
    open/high/low/close/volume and a DatetimeIndex, including warm-up for the 200-day average."""
    import pandas as pd
    start = (now_utc() - timedelta(days=int(365 * years) + warmup_days)).date().isoformat()
    try:
        from openbb import obb
        df = obb.yfinance.equity.price.historical(symbol, start_date=start).to_dataframe()
        df.index = pd.to_datetime(df.index)
        df = df.rename(columns=str.lower)
    except Exception:
        import yfinance as yf
        df = yf.Ticker(symbol).history(start=start, interval="1d", auto_adjust=False)
        df = df.rename(columns=str.lower)
        if getattr(df.index, "tz", None) is not None:
            df.index = df.index.tz_localize(None)
    df = df[["open", "high", "low", "close", "volume"]].dropna(subset=["close"])
    if df.empty:
        raise ValueError(f"no daily candles for {symbol}")
    return df


# ---------------------------------------------------------------- FRED
def us10y() -> Quote:
    """US 10Y from FRED (DGS10) with the user's key. Without a key, Yahoo's ^TNX, labelled as such."""
    tkr, name = "USGG10YR", "US 10Y Treasury Yield"
    key = os.environ.get("FRED_API_KEY", "").strip()
    if key:
        try:
            from openbb import obb
            obb.user.credentials.fred_api_key = key
            start = (now_utc() - timedelta(days=21)).date().isoformat()
            df = obb.fred.economy.fred_series("DGS10", start_date=start).to_dataframe()
            col = "DGS10" if "DGS10" in df.columns else df.columns[-1]
            s = df[col].dropna()
            last, prev = float(s.iloc[-1]), float(s.iloc[-2])
            q = Quote(tkr, name, last, last - prev, (last - prev) / prev * 100,
                      _to_utc(s.index[-1]), "FRED", "DGS10", "US")
            q.dated_only = True  # FRED is daily
            return q
        except Exception as e:
            err = f"FRED {type(e).__name__}"
    else:
        err = "no FRED_API_KEY"
    raw = yahoo_quotes(["^TNX"])
    q = _quote(tkr, name, "^TNX", raw, "Yahoo ^TNX (" + err + ")", "US")
    return q


# ---------------------------------------------------------------- crypto (ccxt, public endpoints only)
_EX = {}
# tried in order; the first that answers is kept. Override with CRYPTO_EXCHANGE=kraken etc.
EXCHANGE_CHAIN = ["binance", "kraken", "coinbase"]


def _exchange():
    import ccxt
    if "ex" in _EX:
        return _EX["ex"]
    chain = [os.environ["CRYPTO_EXCHANGE"]] if os.environ.get("CRYPTO_EXCHANGE") else EXCHANGE_CHAIN
    errors = []
    for name in chain:
        try:
            cfg = {"enableRateLimit": True, "timeout": 10000}
            proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
            if proxy:  # ccxt ignores the system proxy unless told
                cfg["httpsProxy"] = proxy
            if name == "binance":
                cfg["options"] = {"fetchMarkets": ["spot"]}
            ex = getattr(ccxt, name)(cfg)
            quote = "USDT" if name in ("binance", "bybit", "okx") else "USD"
            ex.fetch_ticker(f"BTC/{quote}")
            _EX.update(ex=ex, quote=quote, name=name)
            return ex
        except Exception as e:
            errors.append(f"{name}: {type(e).__name__}")
    raise RuntimeError("no crypto exchange reachable (" + "; ".join(errors) + ")")


def crypto_quotes() -> list[Quote]:
    ex = _exchange()
    q, src = _EX["quote"], _EX["name"].capitalize()
    rows = [(t, n, s) for t, n, kind, s in MACRO if kind == "crypto"]
    syms = [f"{s}/{q}" for _, _, s in rows]
    try:
        tick = ex.fetch_tickers(syms)
    except Exception:
        tick = {s: ex.fetch_ticker(s) for s in syms}
    out = []
    for (t, n, s), sym in zip(rows, syms):
        k = tick.get(sym)
        if not k or k.get("last") is None:
            out.append(Quote(t, n, source=src, symbol=sym, error="no data"))
            continue
        last = float(k["last"])
        pct = k.get("percentage")
        chg = k.get("change")
        if pct is None and k.get("open"):
            pct = (last - k["open"]) / k["open"] * 100
        if chg is None and pct is not None:
            chg = last - last / (1 + pct / 100)
        ts = datetime.fromtimestamp(k["timestamp"] / 1000, UTC) if k.get("timestamp") else now_utc()
        out.append(Quote(t, n, last, chg, pct, ts, src, sym))
    return out


def crypto_candles(base: str = "BTC", timeframe: str = "5m", limit: int = 400):
    """Closed + forming candles as a DataFrame: timestamps, open, high, low, close, volume."""
    import pandas as pd
    ex = _exchange()
    rows = ex.fetch_ohlcv(f"{base}/{_EX['quote']}", timeframe, limit=limit)
    df = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "volume"])
    df["timestamps"] = pd.to_datetime(df["ts"], unit="ms")
    return df.drop(columns="ts")


def macro() -> list[Quote]:
    """Crypto rows are filled by crypto_quotes() on a faster timer; this fills the rest."""
    ysyms = [s for _, _, kind, s in MACRO if kind == "yahoo"]
    raw = yahoo_quotes(ysyms)
    out = []
    for t, n, kind, s in MACRO:
        if kind == "yahoo":
            out.append(_quote(t, n, s, raw, "Yahoo"))
        elif kind == "fred":
            out.append(us10y())
        else:
            out.append(Quote(t, n, source="crypto", symbol=s, error="pending"))
    return out


# ---------------------------------------------------------------- news (public RSS)
RSS_FEEDS = [
    ("MarketWatch", "https://feeds.content.dowjones.io/public/rss/mw_topstories", "equities"),
    ("MarketWatch Pulse", "https://feeds.content.dowjones.io/public/rss/mw_marketpulse", "equities"),
    ("WSJ Markets", "https://feeds.content.dowjones.io/public/rss/RSSMarketsMain", "equities"),
    ("BBC Business", "https://feeds.bbci.co.uk/news/business/rss.xml", "macro"),
    ("CoinDesk", "https://www.coindesk.com/arc/outboundfeeds/rss/", "crypto"),
    ("Cointelegraph", "https://cointelegraph.com/rss", "crypto"),
]
RSS_AGENTS = ["Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36",
              "feedparser/6.0"]

# headline pattern -> tickers it can move (display tickers from the panels above)
TAG_RULES = [
    (r"\bnvidia\b|\bnvda\b|jensen huang", ["NVDA", "NDX"]),
    (r"\btesla\b|\btsla\b|\bmusk\b", ["TSLA", "NDX"]),
    (r"\bpalantir\b|\bpltr\b", ["PLTR"]),
    (r"\bamd\b|advanced micro", ["AMD", "NDX"]),
    (r"\bapple\b|\baapl\b|\biphone\b", ["AAPL", "NDX"]),
    (r"\bmicrosoft\b|\bmsft\b|\bazure\b", ["MSFT", "NDX"]),
    (r"\bmeta\b|\bfacebook\b|\binstagram\b|zuckerberg", ["META", "NDX"]),
    (r"\balphabet\b|\bgoogle\b|\bgoogl\b|\bwaymo\b", ["GOOGL", "NDX"]),
    (r"\bamazon\b|\bamzn\b|\baws\b", ["AMZN", "NDX"]),
    (r"\bbroadcom\b|\bavgo\b", ["AVGO", "NDX"]),
    (r"microstrategy|\bmstr\b|\bsaylor\b", ["MSTR", "BTC"]),
    (r"\bcoinbase\b", ["COIN", "BTC"]),
    (r"\bbitcoin\b|\bbtc\b", ["BTC"]),
    (r"\bethereum\b|\bether\b|\beth\b", ["ETH"]),
    (r"\bsolana\b|\bsol\b", ["SOL"]),
    (r"\bxrp\b|\bripple\b", ["XRP"]),
    (r"\bcrypto|stablecoin|\bdefi\b|\baltcoin", ["BTC", "ETH"]),
    (r"\bgold\b|\bbullion\b", ["GC1"]),
    (r"\bsilver\b", ["SI1"]),
    (r"\boil\b|\bcrude\b|\bopec\b|\bbrent\b", ["CL1"]),
    (r"\bfed\b|federal reserve|\bpowell\b|rate cut|rate hike|interest rate|\btreasur|bond yield|\binflation\b|\bcpi\b", ["USGG10YR", "SPX"]),
    (r"\bdollar\b|\bgreenback\b", ["DXY"]),
    (r"\beuro\b|\becb\b|eurozone", ["EURUSD", "DAX"]),
    (r"\byen\b|bank of japan|\bboj\b", ["USDJPY", "N225"]),
    (r"\bjapan|\bnikkei\b|\btokyo\b", ["N225", "USDJPY"]),
    (r"\bchina\b|\bchinese\b|hong kong|\balibaba\b|\btencent\b", ["HSI"]),
    (r"\bkorea|\bsamsung\b|\bkospi\b|sk hynix", ["KOSPI"]),
    (r"\bgerman|\bdax\b", ["DAX"]),
    (r"\buk\b|\bbritain\b|\bbritish\b|\bftse\b|bank of england", ["UKX"]),
    (r"\bnasdaq\b|tech stocks|\bchip|semiconductor|\bai (stocks?|chips?|boom|bubble|spending|trade|rally)", ["NDX"]),
    (r"\bdow\b", ["INDU"]),
    (r"small.cap|russell 2000", ["RTY"]),
    (r"volatility|\bvix\b", ["VIX"]),
    (r"wall street|\bs&p\b|stock market|\bstocks\b|\bequities\b|\brally\b|\bsell-?off\b|\btariff", ["SPX", "INDU"]),
]
_TAG_RE = [(re.compile(p, re.I), t) for p, t in TAG_RULES]
CRYPTO_T = {"BTC", "ETH", "SOL", "XRP"}
COMMOD_T = {"GC1", "SI1", "CL1"}
MACRO_T = {"USGG10YR", "DXY", "EURUSD", "USDJPY"}


@dataclass
class Story:
    time: datetime
    source: str
    title: str
    link: str = ""
    tags: list[str] = field(default_factory=list)
    category: str = "equities"


def tag_headline(title: str) -> list[str]:
    tags: list[str] = []
    for rx, ts in _TAG_RE:
        if rx.search(title):
            for t in ts:
                if t not in tags:
                    tags.append(t)
    return tags[:3]


def _category(tags, default):
    if not tags:
        return default
    t = tags[0]
    if t in CRYPTO_T:
        return "crypto"
    if t in COMMOD_T:
        return "commodities"
    if t in MACRO_T:
        return "macro"
    return "equities"


def news(limit: int = 80) -> tuple[list[Story], dict[str, str]]:
    """Newest first. Second value: feed name -> 'ok n' or the error."""
    import calendar
    import feedparser
    from concurrent.futures import ThreadPoolExecutor
    import urllib.request

    def one(feed):
        name, url, default = feed
        try:
            body = None
            for n, agent in enumerate(RSS_AGENTS):  # some sites refuse one kind of client and accept the other
                try:
                    req = urllib.request.Request(url, headers={"User-Agent": agent})
                    body = urllib.request.urlopen(req, timeout=12).read()
                    break
                except Exception:
                    if n == len(RSS_AGENTS) - 1:
                        raise
            d = feedparser.parse(body)
            items = []
            for e in d.entries[:40]:
                st = e.get("published_parsed") or e.get("updated_parsed")
                if not st or not e.get("title"):
                    continue
                t = datetime.fromtimestamp(calendar.timegm(st), UTC)
                title = re.sub(r"\s+", " ", e.title).strip()
                tags = tag_headline(title)
                if not tags and default == "crypto":
                    tags = ["BTC"]
                items.append(Story(t, name, title, e.get("link", ""), tags, _category(tags, default)))
            return name, items, f"ok {len(items)}"
        except Exception as ex:
            return name, [], f"{type(ex).__name__}: {ex}"[:70]

    stories, status = [], {}
    with ThreadPoolExecutor(8) as pool:
        for name, items, st in pool.map(one, RSS_FEEDS):
            stories += items
            status[name] = st
    cutoff = now_utc() + timedelta(minutes=5)
    seen, uniq = set(), []
    for s in sorted((s for s in stories if s.time <= cutoff), key=lambda s: s.time, reverse=True):
        k = s.title.lower()[:60]
        if k not in seen:
            seen.add(k)
            uniq.append(s)
    return uniq[:limit], status


# ---------------------------------------------------------------- world map geometry
@lru_cache(maxsize=1)
def _countries():
    from shapely.geometry import shape
    g = json.loads((HERE / "data" / "countries.geojson").read_text())
    out = []
    for f in g["features"]:
        iso = f["properties"].get("ADM0_A3") or f["properties"].get("ISO_A3")
        if iso == "ATA":
            continue
        out.append((iso, shape(f["geometry"])))
    return out


@lru_cache(maxsize=8)
def world_grid(width: int, height: int) -> list[list[str | None]]:
    """height x width grid of ISO-3 codes (None = sea), equirectangular, lon -168..190, lat 80..-56."""
    import numpy as np
    import shapely
    lon0, lon1, lat0, lat1 = -168.0, 190.0, 80.0, -56.0
    xs = lon0 + (np.arange(width) + 0.5) * (lon1 - lon0) / width
    xs = np.where(xs > 180, xs - 360, xs)
    ys = lat0 + (np.arange(height) + 0.5) * (lat1 - lat0) / height
    X, Y = np.meshgrid(xs, ys)
    grid = np.full((height, width), None, dtype=object)
    for iso, geom in _countries():
        minx, miny, maxx, maxy = geom.bounds
        box = (X >= minx) & (X <= maxx) & (Y >= miny) & (Y <= maxy)
        if not box.any():
            continue
        hit = np.zeros_like(box)
        hit[box] = shapely.contains_xy(geom, X[box], Y[box])
        grid[hit] = iso
    return grid.tolist()


def load_env(path: Path | None = None) -> None:
    """Read KEY=value lines from .env into the process environment. Values are never printed."""
    p = path or HERE / ".env"
    if not p.exists():
        return
    for line in p.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
