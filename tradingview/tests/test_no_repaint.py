#!/usr/bin/env python3
"""Proof that signals come from closed candles only and never change in hindsight.

  python tests/test_no_repaint.py            # on the saved snapshot in tests/fixture
  python tests/test_no_repaint.py --live     # on candles downloaded right now

Test 1: the same closed history is fed four times through build_state(): with no forming candle,
        and with three very different forming candles (+5% spike, -5% crash, flat with no volume).
        Every signal must be identical.
Test 2: history is cut off at 12 earlier moments. Every signal that existed at the cut-off must be
        the same one, with the same entry, stop and targets, in the full run.
"""
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import signals as S  # noqa: E402

TFS = ["5m", "15m", "1h", "4h", "1d"]
FIXED = ("source", "tf", "time", "known_at", "side", "entry", "stop", "targets")


def load(live: bool) -> dict:
    if live:
        from data import Feed
        f = Feed()
        f.load_all()
        return f.candles
    return {tf: pd.read_csv(ROOT / "tests" / "fixture" / f"{tf}.csv") for tf in TFS}


def run(candles: dict, now: int) -> dict:
    S._swing_cache.clear()          # no result is reused between runs
    return S.build_state(candles, now)


def with_forming(closed: dict, now: int, kind: str) -> dict:
    out = {}
    for tf, df in closed.items():
        last = df.iloc[-1]
        c = float(last["close"])
        o, h, l, cl, v = {"spike": (c, c * 1.05, c * 0.999, c * 1.05, last["volume"] * 30),
                          "crash": (c, c * 1.001, c * 0.95, c * 0.95, last["volume"] * 30),
                          "flat": (c, c, c, c, 0.0)}[kind]
        row = {"time": int(last["time"]) + S.TF_MS[tf], "open": o, "high": h, "low": l, "close": cl, "volume": v}
        assert row["time"] + S.TF_MS[tf] > now, "the extra candle must still be forming"
        out[tf] = pd.concat([df, pd.DataFrame([row])], ignore_index=True)
    return out


def fixed_part(state: dict, upto: int) -> str:
    s = state["signals"]
    log = [{k: r[k] for k in FIXED} for r in s["log"] if r["known_at"] <= upto]
    alerts = [a for a in s["agreement"]["alerts"] if a["time"] <= upto]
    trend = [x for x in s["hologram"]["trend_history"] if x["known_at"] <= upto]
    pools = [{k: p[k] for k in ("time", "type", "level", "confirm_time")} for p in s["liquidity"]["pools"]
             if p["confirm_time"] + S.TF_MS["5m"] <= upto]
    return json.dumps({"log": log, "alerts": alerts, "trend": trend, "pools": pools}, sort_keys=True)


def main() -> None:
    raw = load("--live" in sys.argv)
    # "now" = the moment the newest 5m candle in the data closed
    now = int(raw["5m"]["time"].iloc[-2]) + S.TF_MS["5m"] if "--live" in sys.argv else \
        int(raw["5m"]["time"].iloc[-1])
    closed = {tf: S.split_forming(df, tf, now)[0] for tf, df in raw.items()}

    base = run(closed, now)
    ref = json.dumps(base["signals"], sort_keys=True)
    n = base["signals"]
    print(f"History: {', '.join(f'{len(closed[tf])} x {tf}' for tf in TFS)}")
    print(f"Signals in it: {len(n['waves']['trades'])} wave trades, {len(n['liquidity']['signals'])} liquidity "
          f"reversals, {len(n['hologram']['trend_history'])} trend changes, {len(n['agreement']['alerts'])} agreement alerts\n")

    print("Test 1: three different forming candles")
    ok1 = True
    for kind in ("spike", "crash", "flat"):
        st = run(with_forming(closed, now, kind), now)
        same = json.dumps(st["signals"], sort_keys=True) == ref
        shown = all(len(st["charts"][tf]["forming"]) == 1 for tf in ("5m", "1h", "1d"))
        f = st["charts"]["1h"]["forming"][0]
        print(f"  forming candle '{kind}' (1h close {f['close']:,.2f}): on the chart: {shown}, signals identical: {same}")
        ok1 &= same and shown

    print("\nTest 2: signals do not change as later candles arrive")
    ok2, full = True, base
    t5 = closed["5m"]["time"].values
    for back in (1, 2, 3, 5, 12, 30, 60, 120, 288, 500, 800, 1100):
        cut = int(t5[-1 - back]) + S.TF_MS["5m"]
        early = run({tf: df[df["time"] + S.TF_MS[tf] <= cut].reset_index(drop=True) for tf, df in closed.items()}, cut)
        same = fixed_part(early, cut) == fixed_part(full, cut)
        k = len(json.loads(fixed_part(early, cut))["log"])
        print(f"  cut {back:>4} candles (5m) earlier: {k:>3} signals existed then, all unchanged now: {same}")
        ok2 &= same
    print("\nRESULT:", "PASS" if ok1 and ok2 else "FAIL")
    sys.exit(0 if ok1 and ok2 else 1)


if __name__ == "__main__":
    main()
