#!/usr/bin/env python3
"""Morning scan of the S&P 500: top 10 long and top 10 short ideas, each with its 3 main drivers.

  python scanner/update_data.py     # fresh prices first
  python scanner/scan.py            # train, rank, save scans/YYYY-MM-DD.csv, score older lists
  python scanner/scan.py --as-of 2026-12-17   # the list as of an earlier close (for checking)

Research and paper only. This script places no orders and talks to no broker.

Model: qlib's LightGBM + Alpha158 benchmark settings, plus any extra factor files in factors/.
What a score means: the model ranks stocks by the return it expects from the NEXT close to the
close after that (qlib's standard label). A list made from Monday's close is about Tuesday's
close to Wednesday's close, so it can be scored once Wednesday's close is in.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tempfile
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parent.parent
QLIB_DIR = ROOT / "live_data" / "qlib_us_live"
SCANS = ROOT / "scans"
FACTORS = ROOT / "factors"
TRAIN_START = "2012-01-01"
VALID_DAYS = 252      # most recent year: used only to decide when training stops
TOP = 10
LABEL = "Ref($close, -2)/Ref($close, -1) - 1"
# the benchmark's own LightGBM settings (qlib examples/benchmarks/LightGBM, Alpha158)
LGB = dict(loss="mse", colsample_bytree=0.8879, learning_rate=0.2, subsample=0.8789, lambda_l1=205.6999,
           lambda_l2=580.9768, max_depth=8, num_leaves=210, num_threads=4)

FAMILY = {
    "KMID": "today's close vs open", "KLEN": "today's high-low range", "KUP": "upper shadow of today's candle",
    "KLOW": "lower shadow of today's candle", "KSFT": "where today's close sits in its range",
    "OPEN": "open vs close", "HIGH": "high vs close", "LOW": "low vs close", "VWAP": "average price vs close",
    "ROC": "price {d} days ago vs today", "MA": "{d}-day average price vs close", "STD": "{d}-day price volatility",
    "BETA": "{d}-day price trend slope", "RSQR": "how steady the {d}-day trend is",
    "RESI": "distance from the {d}-day trend line", "MAX": "{d}-day high vs close", "MIN": "{d}-day low vs close",
    "QTLU": "{d}-day upper price band vs close", "QTLD": "{d}-day lower price band vs close",
    "RANK": "close ranked within the last {d} days", "RSV": "close position in the {d}-day range",
    "IMAX": "days since the {d}-day high", "IMIN": "days since the {d}-day low",
    "IMXD": "{d}-day high came before or after the low", "CORR": "{d}-day price-volume correlation",
    "CORD": "{d}-day correlation of price and volume changes", "CNTP": "share of up days in {d} days",
    "CNTN": "share of down days in {d} days", "CNTD": "up days minus down days over {d} days",
    "SUMP": "gains as a share of all moves over {d} days", "SUMN": "losses as a share of all moves over {d} days",
    "SUMD": "gains minus losses over {d} days", "VMA": "{d}-day average volume vs today",
    "VSTD": "{d}-day volume volatility", "WVMA": "{d}-day volume-weighted price volatility",
    "VSUMP": "rising-volume share over {d} days", "VSUMN": "falling-volume share over {d} days",
    "VSUMD": "rising minus falling volume over {d} days",
}


def describe(name: str) -> str:
    m = re.fullmatch(r"([A-Z]+?)(\d*)", name)
    if m and m.group(1) in FAMILY:
        return FAMILY[m.group(1)].format(d=m.group(2))
    for k in sorted(FAMILY, key=len, reverse=True):  # KMID2, KUP2 ...
        if name.startswith(k):
            return FAMILY[k].format(d="")
    return "extra factor"


# ------------------------------------------------------------------ extra factors (RD-Agent format)
def extra_factors() -> pd.DataFrame | None:
    """Run every factors/*.py. Each file follows RD-Agent's factor format: it reads daily_pv.h5
    from its working folder and writes result.h5 with one column, indexed by (datetime, instrument)."""
    files = sorted(FACTORS.glob("*.py")) if FACTORS.exists() else []
    if not files:
        return None
    from qlib.data import D
    pv = D.features(D.instruments("sp500"), ["$open", "$close", "$high", "$low", "$volume", "$factor"],
                    start_time=TRAIN_START, freq="day").swaplevel().sort_index()
    cols = []
    with tempfile.TemporaryDirectory() as tmp:
        pv.to_hdf(Path(tmp) / "daily_pv.h5", key="data")
        for f in files:
            (Path(tmp) / "result.h5").unlink(missing_ok=True)
            r = subprocess.run([sys.executable, str(f)], cwd=tmp, capture_output=True, text=True)
            if r.returncode or not (Path(tmp) / "result.h5").exists():
                print(f"  factor {f.name} failed and is left out: {r.stderr.strip().splitlines()[-1:]}")
                continue
            res = pd.read_hdf(Path(tmp) / "result.h5")
            res = res.iloc[:, 0] if isinstance(res, pd.DataFrame) else res
            cols.append(res.rename(f.stem).replace([np.inf, -np.inf], np.nan))
    if not cols:
        return None
    df = pd.concat(cols, axis=1).sort_index()
    df.index.names = ["datetime", "instrument"]
    return df


# ------------------------------------------------------------------ model
def build(cal: list[pd.Timestamp]):
    from qlib.contrib.data.loader import Alpha158DL
    from qlib.contrib.model.gbdt import LGBModel
    from qlib.data.dataset import DatasetH
    from qlib.data.dataset.handler import DataHandlerLP
    from qlib.data.dataset.loader import NestedDataLoader, StaticDataLoader

    last = cal[-1]
    valid_start, valid_end = cal[-(VALID_DAYS + 2)], cal[-3]   # labels need 2 later closes
    train_end = cal[-(VALID_DAYS + 5)]                         # small gap so no label overlaps
    fields, names = Alpha158DL.get_feature_config()
    loaders = [{"class": "qlib.contrib.data.loader.Alpha158DL", "kwargs": {"config": {
        "feature": (fields, names), "label": ([LABEL], ["LABEL0"])}}}]
    extra = extra_factors()
    if extra is not None:
        extra.columns = pd.MultiIndex.from_product([["feature"], extra.columns])
        loaders.append(StaticDataLoader(config=extra))
        print(f"  using {extra.shape[1]} extra factors: {', '.join(c[1] for c in extra.columns)}")
    handler = DataHandlerLP(
        instruments="sp500", start_time=TRAIN_START, end_time=last,
        data_loader=NestedDataLoader(dataloader_l=loaders),
        infer_processors=[],
        learn_processors=[{"class": "DropnaLabel"}, {"class": "CSZScoreNorm", "kwargs": {"fields_group": "label"}}],
    )
    ds = DatasetH(handler, segments={"train": (TRAIN_START, train_end), "valid": (valid_start, valid_end),
                                     "test": (last, last)})
    model = LGBModel(**LGB)
    model.fit(ds, verbose_eval=0)
    return model, ds, (train_end, valid_start, valid_end)


def scan(args) -> None:
    from qlib.data import D
    from qlib.data.dataset.handler import DataHandlerLP

    cal = list(D.calendar(freq="day"))
    if args.as_of:
        cal = [d for d in cal if d <= pd.Timestamp(args.as_of)]
    last = cal[-1]
    print(f"Data up to {last:%Y-%m-%d}. Training...")
    model, ds, (train_end, valid_start, valid_end) = build(cal)

    # honest check on the most recent year (used for early stopping, so slightly flattering)
    vx = ds.prepare("valid", col_set=["feature", "label"], data_key=DataHandlerLP.DK_L)
    vp = pd.Series(model.model.predict(vx["feature"].values), index=vx.index)
    ic = vp.groupby(level="datetime").apply(lambda s: s.corr(vx["label"].iloc[:, 0].loc[s.index], method="spearman"))

    x = ds.prepare("test", col_set="feature", data_key=DataHandlerLP.DK_I)
    x.columns = [c[-1] if isinstance(c, tuple) else c for c in x.columns]
    contrib = model.model.predict(x.values, pred_contrib=True)[:, :-1]
    score = pd.Series(model.model.predict(x.values), index=x.index.get_level_values("instrument"), name="score")
    close = D.features(list(score.index), ["$close"], start_time=last, end_time=last)["$close"].droplevel("datetime")
    names = {}
    mfile = ROOT / "live_data" / "sp500_members.csv"
    if mfile.exists():
        m = pd.read_csv(mfile)
        names = dict(zip(m["Symbol"].str.replace(".", "_", regex=False), m["Security"]))

    order = score.sort_values(ascending=False)
    rows = []
    for side, picks in (("LONG", order.index[:TOP]), ("SHORT", order.index[::-1][:TOP])):
        for rank, sym in enumerate(picks, 1):
            i = score.index.get_loc(sym)
            c = contrib[i] if side == "LONG" else -contrib[i]
            row = {"data_date": f"{last:%Y-%m-%d}", "side": side, "rank": rank, "symbol": sym.replace("_", "."),
                   "name": names.get(sym, ""), "score": round(float(score[sym]), 4),
                   "close": round(float(close.get(sym, np.nan)), 2)}
            for k, j in enumerate(np.argsort(c)[::-1][:3], 1):
                f = x.columns[j]
                row[f"driver{k}"] = f"{f} ({describe(f)}) = {x.iloc[i, j]:.3g}"
            rows.append(row)
    out = pd.DataFrame(rows)
    SCANS.mkdir(exist_ok=True)
    (SCANS / "full").mkdir(exist_ok=True)
    out.to_csv(SCANS / f"{last:%Y-%m-%d}.csv", index=False)
    order.rename_axis("symbol").reset_index().to_csv(SCANS / "full" / f"{last:%Y-%m-%d}.csv", index=False)

    print(f"\nS&P 500 scan from the {last:%Y-%m-%d} close ({len(score)} stocks ranked)")
    print(f"Trained {TRAIN_START} to {train_end:%Y-%m-%d}. Rank IC on {valid_start:%Y-%m-%d} to {valid_end:%Y-%m-%d}: "
          f"{ic.mean():+.4f} per day (0 = no skill; this year also set the stopping point, so it flatters).")
    for side in ("LONG", "SHORT"):
        print(f"\nTop {TOP} {side}")
        for r in out[out.side == side].itertuples():
            print(f" {r.rank:>2}. {r.symbol:<6} {r.name[:26]:<26} score {r.score:+.4f}  close {r.close:>9,.2f}")
            print(f"       {r.driver1}; {r.driver2}; {r.driver3}")
    print(f"\nSaved scans/{last:%Y-%m-%d}.csv. Research only: no orders are placed.")


# ------------------------------------------------------------------ scoring older lists
def score_old() -> None:
    from qlib.data import D

    cal = [f"{d:%Y-%m-%d}" for d in D.calendar(freq="day")]
    sfile = SCANS / "scores.csv"
    done = set(pd.read_csv(sfile)["data_date"]) if sfile.exists() else set()
    new = []
    for f in sorted((SCANS / "full").glob("*.csv")) if (SCANS / "full").exists() else []:
        day = f.stem
        if day in done or day not in cal or cal.index(day) + 2 >= len(cal):
            continue
        d1, d2 = cal[cal.index(day) + 1], cal[cal.index(day) + 2]
        full = pd.read_csv(f)
        px = D.features(D.instruments("sp500"), ["$close"], start_time=d1, end_time=d2)["$close"].unstack("datetime")
        ret = (px.iloc[:, -1] / px.iloc[:, 0] - 1).rename("ret")
        j = full.set_index("symbol").join(ret).dropna()
        longs, shorts = j.head(TOP)["ret"], j.tail(TOP)["ret"]
        new.append({"data_date": day, "from_close": d1, "to_close": d2,
                    "long_avg_%": round(float(longs.mean()) * 100, 3), "short_avg_%": round(float(shorts.mean()) * 100, 3),
                    "all_stocks_avg_%": round(float(j["ret"].mean()) * 100, 3),
                    "long_minus_short_%": round(float(longs.mean() - shorts.mean()) * 100, 3),
                    "longs_beating_avg": int((longs > j["ret"].mean()).sum()),
                    "shorts_below_avg": int((shorts < j["ret"].mean()).sum()),
                    "rank_ic": round(j["score"].corr(j["ret"], method="spearman"), 4)})
    if new:
        allrows = pd.concat(([pd.read_csv(sfile)] if sfile.exists() else []) + [pd.DataFrame(new)])
        allrows.to_csv(sfile, index=False)
        print("\nScored lists whose two closes are now in:")
        print(pd.DataFrame(new).to_string(index=False))
        print(f"Running average of long minus short over {len(allrows)} lists: {allrows['long_minus_short_%'].mean():+.3f}%")
    else:
        waiting = [f.stem for f in sorted((SCANS / "full").glob("*.csv")) if f.stem not in done] \
            if (SCANS / "full").exists() else []
        print("\nNo list can be scored yet." + (f" Waiting for more closes: {', '.join(waiting)}" if waiting else ""))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--as-of", help="make the list as it would have been after this day's close (YYYY-MM-DD)")
    ap.add_argument("--score-only", action="store_true", help="only score older lists, no new scan")
    a = ap.parse_args()
    if not QLIB_DIR.exists():
        sys.exit("No price data yet. Run: python scanner/update_data.py")
    import os
    os.environ.setdefault("MLFLOW_DISABLE_TELEMETRY", "true")
    import qlib
    qlib.init(provider_uri=str(QLIB_DIR), region="us", kernels=4)
    if not a.score_only:
        scan(a)
    score_old()
