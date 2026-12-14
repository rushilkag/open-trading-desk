#!/usr/bin/env python3
"""Download fresh daily prices for today's S&P 500 members and store them in qlib's format.

  python scanner/update_data.py

Source: Yahoo Finance (free, no key). The member list comes from the public
"datasets/s-and-p-500-companies" file on GitHub. Everything is downloaded again on each run, so
splits and dividends are always applied to the whole history.
"""
from __future__ import annotations

import io
import shutil
import subprocess
import sys
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import yfinance as yf

ROOT = Path(__file__).resolve().parent.parent
LIVE = ROOT / "live_data"
CSV = LIVE / "csv"
QLIB_DIR = LIVE / "qlib_us_live"
START = "2012-01-01"
MEMBERS_URL = "https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv"


def members() -> pd.DataFrame:
    with urllib.request.urlopen(MEMBERS_URL, timeout=30) as r:
        df = pd.read_csv(io.BytesIO(r.read()))
    df["yahoo"] = df["Symbol"].str.replace(".", "-", regex=False)
    LIVE.mkdir(exist_ok=True)
    df.to_csv(LIVE / "sp500_members.csv", index=False)
    return df


def download(tickers: list[str]) -> dict[str, pd.DataFrame]:
    out: dict[str, pd.DataFrame] = {}
    for i in range(0, len(tickers), 100):
        chunk = tickers[i:i + 100]
        raw = yf.download(chunk, start=START, auto_adjust=False, group_by="ticker", threads=True, progress=False)
        for t in chunk:
            try:
                d = raw[t].dropna(subset=["Close"])
            except KeyError:
                continue
            if len(d) < 300:
                continue
            f = d["Adj Close"] / d["Close"]  # qlib's "factor": adjusted price / raw price
            out[t] = pd.DataFrame({
                "date": d.index.strftime("%Y-%m-%d"), "symbol": t.replace("-", "_"),
                "open": (d["Open"] * f).values, "high": (d["High"] * f).values, "low": (d["Low"] * f).values,
                "close": d["Adj Close"].values, "volume": (d["Volume"] / f).values, "factor": f.values,
            })
        print(f"  downloaded {min(i + 100, len(tickers))}/{len(tickers)}", flush=True)
    return out


def repair_recent_days(data: dict[str, pd.DataFrame]) -> int:
    """Yahoo's daily feed sometimes leaves out a recent day (seen while the market is open: the
    day before the live one is missing). Rebuild such days from Yahoo's hourly bars. The rebuilt
    volume is lower than the official one because hourly bars leave out the auctions."""
    tickers = list(data)
    fixed = 0
    for i in range(0, len(tickers), 100):
        chunk = tickers[i:i + 100]
        raw = yf.download(chunk, period="5d", interval="1h", auto_adjust=False, group_by="ticker",
                          threads=True, progress=False)
        for t in chunk:
            try:
                h = raw[t].dropna(subset=["Close"])
            except KeyError:
                continue
            if h.empty:
                continue
            days = h.groupby(h.index.tz_convert("America/New_York").strftime("%Y-%m-%d")).agg(
                open=("Open", "first"), high=("High", "max"), low=("Low", "min"), close=("Close", "last"),
                volume=("Volume", "sum"), bars=("Close", "size"))
            d = data[t]
            have = set(d["date"])
            add = days[(~days.index.isin(have)) & (days["bars"] >= 6) & (days.index > d["date"].iloc[-20])]
            if add.empty:
                continue
            f = d["factor"].iloc[-1]
            new = pd.DataFrame({"date": add.index, "symbol": d["symbol"].iloc[0], "open": add["open"] * f,
                                "high": add["high"] * f, "low": add["low"] * f, "close": add["close"] * f,
                                "volume": add["volume"] / f, "factor": f})
            data[t] = pd.concat([d, new]).sort_values("date").reset_index(drop=True)
            fixed += len(add)
    return fixed


def last_finished_day() -> str:
    """Today's bar counts only after the US close; before that the latest finished day is yesterday or earlier."""
    now = datetime.now(ZoneInfo("America/New_York"))
    if now.hour * 60 + now.minute >= 16 * 60 + 20:
        return now.strftime("%Y-%m-%d")
    return (now - pd.Timedelta(days=1)).strftime("%Y-%m-%d")


def main() -> None:
    m = members()
    tickers = sorted(m["yahoo"].unique())
    print(f"{len(tickers)} S&P 500 members, downloading from {START}")
    data = download(tickers + ["^GSPC"])
    missing = [t for t in tickers if t not in data]
    if len(data) < 0.95 * len(tickers):
        sys.exit(f"Only {len(data)} of {len(tickers)} tickers downloaded. Not updating. Try again later.")
    fixed = repair_recent_days(data)
    if fixed:
        print(f"  rebuilt {fixed} missing daily bars from hourly bars")
    # keep finished sessions only, and stop at the last day most stocks have
    cut = last_finished_day()
    last = pd.Series([d.loc[d["date"] <= cut, "date"].iloc[-1] for d in data.values()])
    day = last.mode().iloc[0]
    if CSV.exists():
        shutil.rmtree(CSV)
    CSV.mkdir(parents=True)
    for t, d in data.items():
        d = d[d["date"] <= day]
        name = "GSPC_INDEX" if t == "^GSPC" else t.replace("-", "_")
        d.assign(symbol=name).to_csv(CSV / f"{name}.csv", index=False)
    if QLIB_DIR.exists():
        shutil.rmtree(QLIB_DIR)
    subprocess.run([sys.executable, str(ROOT / "qlib" / "scripts" / "dump_bin.py"), "dump_all",
                    "--data_path", str(CSV), "--qlib_dir", str(QLIB_DIR), "--max_workers", "4",
                    "--include_fields", "open,high,low,close,volume,factor"], check=True, capture_output=True)
    # the stock universe the scanner uses (the index itself is kept out of it)
    inst = QLIB_DIR / "instruments"
    rows = [r for r in (inst / "all.txt").read_text().splitlines() if not r.startswith("GSPC_INDEX")]
    (inst / "sp500.txt").write_text("\n".join(rows) + "\n")
    print(f"Saved {len(rows)} stocks up to {day}." + (f" Missing from Yahoo: {', '.join(missing)}" if missing else ""))


if __name__ == "__main__":
    main()
