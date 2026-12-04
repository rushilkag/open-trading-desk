"""Call every feed once and print: panel, source, symbol, last value, time.  Run: python check_feeds.py
Add --kronos to also run the forecast model (slow on a CPU)."""
from __future__ import annotations

import sys
import time

import feeds

rows: list[tuple[str, str, str, str, str]] = []
fails: list[str] = []


def add(panel, source, symbol, value, when):
    rows.append((panel, source, symbol, value, when))


def quotes(panel, fn):
    t0 = time.time()
    try:
        for q in fn():
            if q.last is None:
                if q.error == "pending":
                    continue
                add(panel, q.source, q.symbol, "FAIL " + q.error, "")
                fails.append(f"{panel} {q.ticker}")
            else:
                add(panel, q.source, f"{q.ticker} ({q.symbol})", f"{q.last:,.4f}", f"{q.time:%Y-%m-%d %H:%M} UTC")
    except Exception as e:
        add(panel, "", "", f"FAIL {type(e).__name__}: {str(e)[:70]}", "")
        fails.append(panel)
    print(f"  {panel}: {time.time() - t0:.1f}s", file=sys.stderr)


def main():
    feeds.load_env()
    quotes("Indices", feeds.indices)
    quotes("Stocks", feeds.stocks)
    quotes("Macro", feeds.macro)
    quotes("Macro (crypto)", feeds.crypto_quotes)
    try:
        m = feeds.country_moves()
        miss = [iso for iso in feeds.COUNTRY_INDEX if iso not in m]
        add("World map", "Yahoo", f"{len(m)}/{len(feeds.COUNTRY_INDEX)} country indices",
            "missing: " + (" ".join(miss) or "none"), "latest session")
        if len(m) < 20:
            fails.append("World map")
    except Exception as e:
        add("World map", "Yahoo", "", f"FAIL {type(e).__name__}: {str(e)[:70]}", ""); fails.append("World map")
    candles = None
    try:
        candles = feeds.crypto_candles("BTC", "5m", 401)
        add("BTC intraday", feeds._EX["name"], f"BTC/{feeds._EX['quote']} 5m x{len(candles)}",
            f"{candles['close'].iloc[-1]:,.2f}", f"{candles['timestamps'].iloc[-1]:%Y-%m-%d %H:%M} UTC")
    except Exception as e:
        add("BTC intraday", "ccxt", "", f"FAIL {type(e).__name__}: {str(e)[:70]}", ""); fails.append("BTC intraday")
    try:
        stories, st = feeds.news()
        for name, s in st.items():
            newest = next((x for x in stories if x.source == name), None)
            add("News", "RSS", name, s if not newest else f"{s} · {newest.title[:48]}",
                f"{newest.time:%Y-%m-%d %H:%M} UTC" if newest else "")
            if not s.startswith("ok"):
                fails.append(f"News {name}")
    except Exception as e:
        add("News", "RSS", "", f"FAIL {type(e).__name__}: {str(e)[:70]}", ""); fails.append("News")
    try:
        df = feeds.history("NVDA")
        add("GP chart", "OpenBB (Yahoo)", f"NVDA daily x{len(df)}", f"{df['close'].iloc[-1]:,.2f}", f"{df.index[-1]:%Y-%m-%d}")
    except Exception as e:
        add("GP chart", "OpenBB", "NVDA", f"FAIL {type(e).__name__}: {str(e)[:70]}", ""); fails.append("GP chart")
    if "--kronos" in sys.argv and candles is not None:
        try:
            import kronos_paths
            t0 = time.time()
            ts, arr = kronos_paths.paths(candles.iloc[:-1])
            add("Forecast", "Kronos-small", f"{arr.shape[0]} paths x {arr.shape[1]} steps",
                f"median end {float(__import__('numpy').median(arr[:, -1])):,.0f} "
                f"(min {arr[:, -1].min():,.0f} max {arr[:, -1].max():,.0f})", f"{time.time() - t0:.0f}s to compute")
        except Exception as e:
            add("Forecast", "Kronos", "", f"FAIL {type(e).__name__}: {str(e)[:70]}", ""); fails.append("Forecast")

    w = [max(len(r[i]) for r in rows + [("Panel", "Source", "Symbol", "Last value", "Time")]) for i in range(5)]
    line = lambda r: "  ".join(c.ljust(w[i]) for i, c in enumerate(r))
    print(line(("Panel", "Source", "Symbol", "Last value", "Time")))
    print("  ".join("-" * x for x in w))
    for r in rows:
        print(line(r))
    print(f"\n{len(rows)} rows, {len(fails)} failures" + (": " + ", ".join(fails) if fails else ""))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
