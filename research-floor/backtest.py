#!/usr/bin/env python3
"""Backtests: every strategy in strategies.py, run over past prices with the same code the live floor uses.

  python backtest.py              run everything, print the tables, save backtests.json in DATA_DIR (default ./data)
  python backtest.py --select     also print how each candidate setting did on the earlier period

How a day goes, the same as on the live floor: the strategy sees closes up to day D (strategies.make_view), the paper
book (fund.Fund) trades to its target weights at D's close under the same limits, and the result is valued at D+1's close.

What is assumed, and reported with every result (ASSUMPTIONS below):
  - Settings are chosen on TRAIN only, from each strategy's short `grid`, by Sharpe ratio after costs. Results are
    reported on TEST, which starts after TRAIN ends and has no say in the choice.
  - Costs: COST_BPS of every trade's value, BORROW_PCT a year on the value of shorts, nothing earned on cash.
  - Company figures (P/E, growth) are today's values, so they are never used here. The default strategy is tested
    in a price-only form, which is not the same thing as the live default.
  - The 18 stocks were picked by hand today, knowing how they did. That flatters every result.

The app starts this file as a separate low-priority process and only reads the JSON it writes, so a run never slows
the floor. Paper only: there is no broker anywhere in this project.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

import fund as F
import research as R
import strategies as S

ROOT = Path(__file__).resolve().parent
VERSION = 1
HISTORY_START = "2004-06-01"                      # two years before TRAIN, so signals that need a year are ready
TRAIN = ("2006-01-01", "2018-12-31")              # settings are chosen here
TEST_START = "2019-01-01"                         # results are reported from here to the latest close
COST_BPS = 5.0                                    # of each trade's value: half the spread plus slippage on large US stocks
BORROW_PCT = 0.5                                  # a year, on the value of short positions (easy-to-borrow large caps)
ROOM_START = round(F.START_AUM / len(R.ROOMS), 2)
CURVE_POINTS = 200
HEADLINE_NONE = {"return_pct": None, "benchmark_pct": None, "max_drawdown_pct": None}
ASSUMPTIONS = [
    f"Settings were chosen on {TRAIN[0][:4]}-{TRAIN[1][:4]} only. Results are for {TEST_START[:4]} onward, which was not used to choose them.",
    f"Each trade costs {COST_BPS:g} basis points of its value. Shorts pay {BORROW_PCT:g}% a year to borrow. Cash earns nothing.",
    "Trades fill at the same daily close the decision was made on, as on the live floor. A real order would fill a little later.",
    "Prices are Yahoo's adjusted closes, so dividends are included for the strategies and for both comparisons.",
    "SPY and the equal-weight comparison pay no costs. Equal weight means the room's six stocks, 100% invested, rebalanced daily.",
    "Company figures (P/E, growth) are today's values and are left out, so the default strategy is tested in a price-only form.",
    "The 18 stocks were picked by hand in 2026, knowing how they had done. That flatters every result here.",
    "Trades counts every paper fill, including the small daily trims that bring a holding back to its target size.",
    "The Sharpe ratio is yearly return over yearly swing, with no risk-free rate taken off.",
]


# ---- data -------------------------------------------------------------------------------------------
def load_history(start: str = HISTORY_START) -> dict[str, pd.DataFrame]:
    """Daily adjusted Close and Volume per ticker from Yahoo Finance. The only network call in this file."""
    import yfinance as yf
    tickers = [t for r in R.ROOMS.values() for t in r["tickers"]] + [R.BENCH]
    raw = yf.download(tickers, start=start, auto_adjust=True, progress=False, group_by="ticker", threads=True)
    out = {}
    for t in tickers:
        try:
            out[t] = raw[t][["Close", "Volume"]].dropna(subset=["Close"])
        except KeyError:
            continue
    if R.BENCH not in out or len(out) < len(tickers):
        raise RuntimeError(f"Yahoo returned prices for only {len(out)} of {len(tickers)} tickers")
    return out


# ---- one room, many strategies, day by day ------------------------------------------------------------
@dataclass
class Run:
    strategy: S.Strategy
    nav: list = field(default_factory=list)          # room value at each close, before that day's trades
    dates: list = field(default_factory=list)
    trades: int = 0
    traded: float = 0.0                              # dollars traded
    costs: float = 0.0                               # trading costs paid
    borrow: float = 0.0                              # short borrow paid
    fills: list = field(default_factory=list)        # (date, ticker, qty, price), kept only when asked for
    targets: list = field(default_factory=list)      # (date, weights), kept only when asked for

    def series(self) -> pd.Series:
        return pd.Series(self.nav, index=pd.DatetimeIndex(self.dates))


def simulate(strats: list[S.Strategy], tickers: list[str], style: str, frames: dict[str, pd.DataFrame], start: str, end: str | None = None,
             cost_bps: float = COST_BPS, borrow_pct: float = BORROW_PCT, lag: int = 0, keep: bool = False,
             cash: float = ROOM_START) -> list[Run]:
    """Run each strategy on one room from `start` to `end`. They share the same views of history, one per day.

    `lag` makes every decision on data that is `lag` days old while still filling at today's close: a check on how
    much a result depends on trading the very close it was decided on.
    """
    cal = frames[R.BENCH].index
    i0 = int(cal.searchsorted(pd.Timestamp(start)))
    i1 = (len(cal) if end is None else int(cal.searchsorted(pd.Timestamp(end), side="right"))) - 1
    names = [t for t in tickers if t in frames]
    upto = {t: frames[t].index.searchsorted(cal, side="right") for t in names + [R.BENCH]}       # rows of t dated on or before each day
    close = {t: frames[t]["Close"].to_numpy() for t in names}
    runs, books = [Run(s) for s in strats], [F.Fund(["room"], cash) for _ in strats]
    for i in range(i0, i1 + 1):
        day = cal[i]
        px = {t: float(close[t][upto[t][i] - 1]) for t in names if upto[t][i] and frames[t].index[upto[t][i] - 1] == day}
        for run, book in zip(runs, books):
            if i > i0 and borrow_pct:                      # borrow for the nights since the last close, on the last marks
                short = sum(-p["qty"] * book.marks[t] for t, p in book.rooms["room"]["positions"].items() if p["qty"] < 0)
                fee = short * borrow_pct / 100 * (day - cal[i - 1]).days / 365
                book.charge("room", fee)
                run.borrow += fee
            book.mark(px)
            run.nav.append(book.room_nav("room"))
            run.dates.append(day)
        j = i - lag
        if i == i1 or j < 0 or upto[R.BENCH][j] < S.MIN_ROWS:
            continue
        hist = {t: frames[t].iloc[max(0, upto[t][j] - S.LOOKBACK):upto[t][j]] for t in names + [R.BENCH] if upto[t][j]}
        view = S.make_view(hist, names, None, style)        # no company figures: today's P/E on a past date would be hindsight
        for run, book in zip(runs, books):
            w = run.strategy.decide(view, explain=False).weights
            fills = book.rebalance("room", {t: x for t, x in w.items() if t in px}, px)
            value = sum(abs(f["qty"] * f["price"]) for f in fills)
            book.charge("room", value * cost_bps / 10_000)
            run.trades, run.traded, run.costs = run.trades + len(fills), run.traded + value, run.costs + value * cost_bps / 10_000
            if keep:
                run.fills += [(day, f["ticker"], f["qty"], f["price"]) for f in fills]
                run.targets.append((day, w))
    return runs


# ---- numbers ----------------------------------------------------------------------------------------
def stats(nav: pd.Series) -> dict:
    """Total return, yearly return, worst drop and Sharpe ratio (no risk-free rate taken off) of a value series."""
    r = nav.pct_change().dropna()
    years = max((nav.index[-1] - nav.index[0]).days / 365.25, 1e-9)
    total = float(nav.iloc[-1] / nav.iloc[0] - 1)
    sd = float(r.std()) if len(r) > 1 else 0.0
    return {"return_pct": round(total * 100, 2),
            "cagr_pct": round(((1 + total) ** (1 / years) - 1) * 100, 2) if total > -1 else -100.0,
            "max_drawdown_pct": round(float((nav / nav.cummax() - 1).min()) * 100, 2),
            "sharpe": round(float(r.mean() / sd * np.sqrt(252)), 2) if sd > 0 else None}


def curve(nav: pd.Series) -> list[list]:
    """At most CURVE_POINTS [date, value] points, starting at exactly 100."""
    pick = np.unique(np.linspace(0, len(nav) - 1, min(len(nav), CURVE_POINTS)).round().astype(int))
    return [[str(nav.index[i].date()), round(float(nav.iloc[i] / nav.iloc[0] * 100), 2)] for i in pick]


def equal_weight(frames: dict[str, pd.DataFrame], tickers: list[str], dates: pd.DatetimeIndex) -> pd.Series:
    """The room's stocks held in equal amounts, 100% invested, rebalanced every day, no costs. A stock joins once it trades."""
    r = pd.DataFrame({t: frames[t]["Close"].reindex(dates) for t in tickers if t in frames}).pct_change()
    return (1 + r.mean(axis=1).fillna(0.0)).cumprod()


def record(strat: S.Strategy, nav: pd.Series, trades: int, traded: float, costs: float, borrow: float, spy: pd.Series, equal: pd.Series,
           lagged: pd.Series | None, chosen: dict | None, where: str) -> dict:
    """One backtest in the shape /api/state serves. Every _pct is a percentage; max_drawdown_pct is zero or negative."""
    st, b, e = stats(nav), stats(spy), stats(equal)
    years = max((nav.index[-1] - nav.index[0]).days / 365.25, 1e-9)
    gap = lambda x: f"{'beat' if st['return_pct'] >= x else 'lost to'}"
    note = [f"{strat.name} in {where}, {nav.index[0].date()} to {nav.index[-1].date()}: {st['return_pct']:+.1f}% after costs. "
            f"It {gap(b['return_pct'])} SPY ({b['return_pct']:+.1f}%) and {gap(e['return_pct'])} simply holding the same stocks "
            f"equally ({e['return_pct']:+.1f}%)."]
    if chosen:
        note.append(f"Its settings were chosen on {TRAIN[0][:4]}-{TRAIN[1][:4]} from {chosen['candidates']} candidates. This later period had no say.")
    else:
        note.append("It has no settings chosen from a list. This period was not used to adjust it.")
    note.append(f"Costs: {COST_BPS:g} bp of every trade, {BORROW_PCT:g}% a year on shorts, no interest on cash. SPY and the equal-weight line pay no costs.")
    if lagged is not None:
        note.append(f"Trading one day later than decided would have returned {stats(lagged)['return_pct']:+.1f}%.")
    if strat.uses_company_figures:
        note.append("This is a price-only version. The live default also uses today's P/E and revenue growth from Yahoo. Using today's "
                    "figures on past dates would be hindsight, so they are left out and the live default cannot be fully backtested.")
    else:
        note.append("Company figures (P/E, growth) are not used.")
    note.append("The 18 stocks were picked by hand in 2026, knowing how they had done, which flatters this result. Paper only, and the past is not a forecast.")
    return {"start": str(nav.index[0].date()), "end": str(nav.index[-1].date()), "return_pct": st["return_pct"],
            "benchmark_pct": b["return_pct"], "max_drawdown_pct": st["max_drawdown_pct"], "sharpe": st["sharpe"], "trades": int(trades),
            "costs_bps": COST_BPS, "curve": curve(nav), "benchmark_curve": curve(spy), "note": " ".join(note),
            # additions to the agreed format
            "benchmark_name": R.BENCH, "equal_pct": e["return_pct"], "equal_curve": curve(equal), "equal_name": "Equal weight, same stocks",
            "cagr_pct": st["cagr_pct"], "benchmark_cagr_pct": b["cagr_pct"], "benchmark_max_drawdown_pct": b["max_drawdown_pct"],
            "benchmark_sharpe": b["sharpe"], "equal_max_drawdown_pct": e["max_drawdown_pct"], "equal_sharpe": e["sharpe"],
            "borrow_pct": BORROW_PCT, "costs_paid_pct": round((costs + borrow) / float(nav.iloc[0]) * 100, 2),
            "turnover_per_year": round(traded / float(nav.mean()) / years, 2),
            "lagged_return_pct": stats(lagged)["return_pct"] if lagged is not None else None,
            "beat_benchmark": bool(st["return_pct"] >= b["return_pct"]), "beat_equal": bool(st["return_pct"] >= e["return_pct"]),
            "fully_backtested": not strat.uses_company_figures, "strategy": strat.id, "settings": dict(strat.s),
            "chosen_on": chosen}


def headline(rec: dict | None) -> dict:
    """The few numbers shown beside each choice in a room's `strategies` list."""
    return {k: rec.get(k) for k in HEADLINE_NONE} if rec else dict(HEADLINE_NONE)


# ---- the whole job ------------------------------------------------------------------------------------
def candidates() -> list[S.Strategy]:
    return [type(s)(**g) for s in S.STRATEGIES.values() for g in s.grid]


def _train(args) -> list[tuple]:
    rid, frames = args
    cfg = R.ROOMS[rid]
    return [(r.strategy.id, r.strategy.s, r.series()) for r in simulate(candidates(), cfg["tickers"], cfg["style"], frames, *TRAIN)]


def _test(args) -> dict:
    rid, frames, lag = args
    cfg = R.ROOMS[rid]
    return {r.strategy.id: r for r in simulate(list(S.STRATEGIES.values()), cfg["tickers"], cfg["style"], frames, TEST_START, lag=lag)}


def select(frames: dict[str, pd.DataFrame], pool=map) -> dict[str, dict]:
    """For each strategy with a grid: run every candidate on TRAIN in all rooms and keep the best Sharpe ratio of the three rooms together."""
    total: dict[tuple, pd.Series] = {}
    for rows in pool(_train, [(rid, frames) for rid in R.ROOMS]):
        for sid, settings, nav in rows:
            key = (sid, json.dumps(settings, sort_keys=True))
            total[key] = nav if key not in total else total[key] + nav
    out = {}
    for s in S.STRATEGIES.values():
        table = []
        for g in s.grid:
            nav = total[(s.id, json.dumps(g, sort_keys=True))]
            table.append({"settings": g, **{k: v for k, v in stats(nav).items() if k != "cagr_pct"}})
        if table:
            best = max(table, key=lambda x: -9e9 if x["sharpe"] is None else x["sharpe"])       # ties: the first in the grid
            out[s.id] = {"start": TRAIN[0], "end": TRAIN[1], "metric": "sharpe", "candidates": len(table), "table": table,
                         "chosen": best["settings"], "live": dict(s.s), "live_is_chosen": best["settings"] == s.s}
    return out


def run_all(frames: dict[str, pd.DataFrame] | None = None, workers: int = 3) -> dict:
    """Choose on TRAIN, report on TEST, for every room and for the three rooms together. Returns what is saved to backtests.json."""
    frames = frames or load_history()
    with ProcessPoolExecutor(workers) if workers > 1 else _Inline() as ex:
        selection = select(frames, ex.map)
        tests = dict(zip(R.ROOMS, ex.map(_test, [(rid, frames, 0) for rid in R.ROOMS])))
        late = dict(zip(R.ROOMS, ex.map(_test, [(rid, frames, 1) for rid in R.ROOMS])))
    dates = next(iter(tests["tech"].values())).series().index
    spy = frames[R.BENCH]["Close"].reindex(dates)
    equal = {rid: equal_weight(frames, cfg["tickers"], dates) for rid, cfg in R.ROOMS.items()}
    rooms, fund = {rid: {} for rid in R.ROOMS}, {}
    for sid, strat in S.STRATEGIES.items():
        chosen = {k: selection[sid][k] for k in ("start", "end", "metric", "candidates", "chosen", "live_is_chosen")} if sid in selection else None
        for rid, cfg in R.ROOMS.items():
            r = tests[rid][sid]
            rooms[rid][sid] = record(strat, r.series(), r.trades, r.traded, r.costs, r.borrow, spy, equal[rid], late[rid][sid].series(), chosen,
                                     f"the {cfg['name']} room")
        rs = [tests[rid][sid] for rid in R.ROOMS]
        fund[sid] = record(strat, sum(r.series() for r in rs), sum(r.trades for r in rs), sum(r.traded for r in rs), sum(r.costs for r in rs),
                           sum(r.borrow for r in rs), spy, sum(equal.values()) / len(equal), sum(late[rid][sid].series() for rid in R.ROOMS),
                           chosen, "all three rooms")
    return {"version": VERSION, "code": fingerprint(), "made_at": time.time(), "data_through": str(dates[-1].date()),
            "periods": {"chosen_on": list(TRAIN), "reported_on": [str(dates[0].date()), str(dates[-1].date())]},
            "assumptions": ASSUMPTIONS, "rooms": rooms, "fund": fund, "selection": selection}


class _Inline:
    """Stands in for a process pool when workers is 1, so tests run everything in this process."""
    map = staticmethod(map)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def fingerprint() -> str:
    """Changes whenever the code that produces a backtest changes, so saved results are never shown for different rules."""
    h = hashlib.sha1()
    for name in ("strategies.py", "backtest.py", "fund.py", "research.py"):
        h.update((ROOT / name).read_bytes())
    return h.hexdigest()[:12]


def _clean(x):
    """NaN and infinity are not JSON. A number that could not be computed is saved as null."""
    if isinstance(x, dict):
        return {k: _clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_clean(v) for v in x]
    return None if isinstance(x, float) and not np.isfinite(x) else x


def save(results: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(_clean(results), allow_nan=False))
    tmp.replace(path)


def load(path: Path) -> dict | None:
    try:
        d = _clean(json.loads(Path(path).read_text()))
        return d if d.get("version") == VERSION and isinstance(d.get("rooms"), dict) else None
    except (OSError, ValueError, AttributeError):
        return None


def table(results: dict, where: str = "fund") -> str:
    recs = results["fund"] if where == "fund" else results["rooms"][where]
    rows = [f"{'Strategy':<20}{'Return':>10}{'SPY':>10}{'Equal wt':>10}{'Worst drop':>12}{'Sharpe':>8}{'Trades':>8}{'1 day late':>12}"]
    for sid, r in recs.items():
        sh = "n/a" if r["sharpe"] is None else f"{r['sharpe']:.2f}"
        rows.append(f"{S.get(sid).name:<20}{r['return_pct']:>9.1f}%{r['benchmark_pct']:>9.1f}%{r['equal_pct']:>9.1f}%{r['max_drawdown_pct']:>11.1f}%"
                    f"{sh:>8}{r['trades']:>8}{r['lagged_return_pct']:>11.1f}%")
    return "\n".join(rows)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Backtest every Fund Floor strategy. Paper only.")
    ap.add_argument("--out", default=str(Path(os.environ.get("DATA_DIR") or ROOT / "data").expanduser() / "backtests.json"),
                    help="where to save the results (default: backtests.json in DATA_DIR, or in ./data)")
    ap.add_argument("--select", action="store_true", help="also print how each candidate setting did on the earlier period")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()
    t0 = time.time()
    res = run_all()
    save(res, Path(a.out))
    if not a.quiet:
        if a.select:
            for sid, sel in res["selection"].items():
                print(f"\n{sid}: candidates on {sel['start'][:4]}-{sel['end'][:4]}, three rooms together")
                for row in sel["table"]:
                    print(f"  {json.dumps(row['settings']):<34} Sharpe {row['sharpe']}  return {row['return_pct']:+.1f}%  worst drop {row['max_drawdown_pct']:.1f}%"
                          + ("   <- chosen" if row["settings"] == sel["chosen"] else "") + ("   (live)" if row["settings"] == sel["live"] else ""))
        p = res["periods"]["reported_on"]
        print(f"\nAll three rooms, {p[0]} to {p[1]} (not used to choose settings), after costs")
        print(table(res))
        for rid, cfg in R.ROOMS.items():
            print(f"\n{cfg['name']} room")
            print(table(res, rid))
        print("\nAssumptions:\n" + "\n".join("  - " + x for x in ASSUMPTIONS))
        print(f"\nSaved to {a.out} in {time.time() - t0:.0f}s")
    sys.exit(0)
