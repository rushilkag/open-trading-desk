"""Backtest tests. No network: every price is made up in fake_prices.py, and nothing is written outside a temporary folder.

  python -m pytest research-floor/tests/test_backtest.py     (or: python tests/test_backtest.py)
"""
import json
import sys
import tempfile
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import backtest as BT  # noqa: E402
import fake_prices as fake  # noqa: E402
import fund as F  # noqa: E402
import research as R  # noqa: E402
import strategies as S  # noqa: E402

TECH = R.ROOMS["tech"]["tickers"]
ALL = list(S.STRATEGIES.values())


class ShortOne(S.Strategy):
    """Always short the first stock at the 18% limit. Only for testing borrow costs."""
    id = name = "short-one"

    def weights(self, view):
        return {view.tickers[0]: -1.0}


def flat(days=300):
    return fake.steady({t: 0.0 for t in TECH}, days=days)


def test_no_hindsight_a_different_future_changes_nothing_in_the_past():
    frames = fake.frames(days=520)
    idx = frames["SPY"].index
    start, cut = str(idx[300].date()), idx[420]
    other = fake.changed_after(frames, cut)
    assert other["AAPL"]["Close"].iloc[-1] != frames["AAPL"]["Close"].iloc[-1]          # the future really is different
    for lag in (0, 1):
        a = BT.simulate(ALL, TECH, "momentum", frames, start, keep=True, lag=lag)
        b = BT.simulate(ALL, TECH, "momentum", other, start, keep=True, lag=lag)
        for x, y in zip(a, b):
            upto = lambda rows: [r for r in rows if r[0] <= cut]
            assert x.trades > 0 and upto(x.fills) == upto(y.fills), x.strategy.id        # same trades, sizes and prices up to the cut
            assert upto(x.targets) == upto(y.targets)
            assert x.series()[:cut].equals(y.series()[:cut])                             # same value up to the cut
            assert not x.series().equals(y.series())                                     # and a different one after it


def test_each_decision_fills_at_that_days_close_and_is_valued_at_the_next():
    frames = fake.steady(dict(zip(TECH, [0.01] * 6)), days=320)                          # every stock rises 1% a day
    run = BT.simulate([S.EqualWeight()], TECH, "", frames, str(frames["SPY"].index[300].date()), cost_bps=0, borrow_pct=0, keep=True)[0]
    day0 = frames["SPY"].index[300]
    first = [f for f in run.fills if f[0] == day0]
    assert len(first) == 6 and all(abs(f[3] - frames[f[1]]["Close"].loc[day0]) < 1e-4 for f in first)     # filled at day 0's close
    invested = sum(f[2] * f[3] for f in first)
    assert run.nav[0] == BT.ROOM_START and abs(run.nav[1] - (BT.ROOM_START + invested * 0.01)) < 0.10     # earns day 1's move, not day 0's


def test_trading_costs_are_charged_on_every_trade():
    frames = flat()
    free, paid, double = [BT.simulate([S.EqualWeight()], TECH, "", frames, "2022-02-01", cost_bps=c, borrow_pct=0)[0] for c in (0, 10, 20)]
    assert free.costs == 0 and free.nav[-1] == BT.ROOM_START                             # flat prices and no costs: nothing changes
    assert paid.trades >= 6 and abs(paid.costs - paid.traded * 10 / 10_000) < 1e-6
    assert abs(paid.nav[-1] - (BT.ROOM_START - paid.costs)) < 0.05                       # the only thing lost is the cost
    assert abs(double.costs - 2 * paid.costs) < 1.0 and double.nav[-1] < paid.nav[-1] < free.nav[-1]
    assert BT.COST_BPS > 0 and BT.BORROW_PCT > 0                                         # the real runs never use zero


def test_short_borrow_is_charged_by_the_day():
    frames = flat(days=560)
    idx = frames["SPY"].index
    run = BT.simulate([ShortOne()], TECH, "", frames, str(idx[300].date()), cost_bps=0, borrow_pct=2.0, keep=True)[0]
    short_value = -sum(f[2] * f[3] for f in run.fills)
    days = (idx[-1] - idx[300]).days
    assert 0.17 * BT.ROOM_START < short_value <= F.MAX_NAME * BT.ROOM_START              # the limit cut the -100% it asked for to 18%
    assert abs(run.borrow - short_value * 0.02 * days / 365) < 0.01 * run.borrow         # 2% a year on the short, weekends included
    assert abs(run.nav[-1] - (BT.ROOM_START - run.borrow)) < 1.0
    none = BT.simulate([ShortOne(), S.EqualWeight()], TECH, "", frames, str(idx[300].date()), cost_bps=0, borrow_pct=0)
    assert none[0].borrow == 0 and none[0].nav[-1] == BT.ROOM_START
    assert BT.simulate([S.EqualWeight()], TECH, "", frames, str(idx[300].date()), borrow_pct=2.0)[0].borrow == 0     # longs never pay it


def test_position_limits_hold_on_every_day_of_a_backtest():
    frames = fake.frames(days=480)
    variants = ALL + [S.Momentum(months=12, short=True), S.Trend(window=50, short=True), S.Reversion(days=3, short=True)]
    for run in BT.simulate(variants, TECH, "momentum", frames, str(frames["SPY"].index[300].date()), keep=True):
        nav, pos, fills = run.series(), {}, {}
        for day, t, qty, price in run.fills:
            fills.setdefault(day, []).append((t, qty))
        for day, w in run.targets:
            assert max(abs(x) for x in w.values()) <= F.MAX_NAME and sum(abs(x) for x in w.values()) <= F.MAX_GROSS + 1e-9
            for t, qty in fills.get(day, []):
                pos[t] = pos.get(t, 0) + qty
            value = {t: q * float(frames[t]["Close"].loc[day]) for t, q in pos.items()}
            slack = F.MIN_NOTIONAL                                 # a name can sit one skipped small trade over its target
            assert all(abs(v) <= F.MAX_NAME * nav[day] + slack for v in value.values()), run.strategy.id
            assert sum(abs(v) for v in value.values()) <= F.MAX_GROSS * nav[day] + 6 * slack, run.strategy.id
            assert nav[day] - sum(v for v in value.values() if v > 0) > -1.0          # never spends more than it has


def test_numbers_and_curves():
    nav = pd.Series([100.0, 110.0, 99.0, 104.5], index=pd.to_datetime(["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"]))
    st = BT.stats(nav)
    assert st["return_pct"] == 4.5 and st["max_drawdown_pct"] == -10.0 and st["sharpe"] > 0
    assert BT.stats(pd.Series([5.0, 5.0, 5.0], index=nav.index[:3]))["sharpe"] is None           # no movement: no Sharpe ratio, not a crash
    assert BT.curve(nav) == [["2024-01-02", 100.0], ["2024-01-03", 110.0], ["2024-01-04", 99.0], ["2024-01-05", 104.5]]
    long = pd.Series(range(1, 2001), index=pd.bdate_range("2015-01-01", periods=2000), dtype=float)
    c = BT.curve(long)
    assert len(c) <= 200 and c[0] == [str(long.index[0].date()), 100.0] and c[-1][0] == str(long.index[-1].date())
    two = fake.steady({"A": 0.01, "B": -0.01}, days=3)
    eq = BT.equal_weight(two, ["A", "B"], two["SPY"].index)
    assert list(eq.round(6)) == [1.0, 1.0, 1.0]                                                  # +1% and -1% in equal amounts


def small_run():
    """The whole job on made-up prices: choose on the first stretch, report on the second."""
    frames = fake.frames(days=760, start="2010-01-04")
    idx = frames["SPY"].index
    old = BT.TRAIN, BT.TEST_START
    BT.TRAIN, BT.TEST_START = (str(idx[300].date()), str(idx[559].date())), str(idx[560].date())
    try:
        return frames, BT.run_all(frames, workers=1)
    finally:
        BT.TRAIN, BT.TEST_START = old


def test_the_saved_report_has_the_agreed_shape_and_says_what_it_cannot_show():
    frames, res = small_run()
    assert set(res["rooms"]) == set(R.ROOMS) and all(set(v) == set(S.STRATEGIES) for v in res["rooms"].values()) and set(res["fund"]) == set(S.STRATEGIES)
    agreed = {"start", "end", "return_pct", "benchmark_pct", "max_drawdown_pct", "sharpe", "trades", "costs_bps", "curve", "benchmark_curve", "note"}
    spy = frames["SPY"]["Close"]
    for rec in [r for v in res["rooms"].values() for r in v.values()] + list(res["fund"].values()):
        assert agreed <= set(rec) and rec["start"] >= res["periods"]["chosen_on"][1]           # reported after the choosing period ends
        for k in ("curve", "benchmark_curve", "equal_curve"):
            assert rec[k][0][1] == 100.0 and len(rec[k]) <= 200 and [p[0] for p in rec[k]] == [p[0] for p in rec["curve"]]
            assert [p[0] for p in rec[k]] == sorted(p[0] for p in rec[k])
        assert abs(rec["curve"][-1][1] - 100 - rec["return_pct"]) < 0.02 and rec["max_drawdown_pct"] <= 0 and rec["costs_bps"] == BT.COST_BPS
        assert abs(rec["benchmark_pct"] - (spy.loc[rec["end"]] / spy.loc[rec["start"]] - 1) * 100) < 0.01      # a percentage, not a fraction
        assert rec["benchmark_name"] == "SPY" and isinstance(rec["trades"], int) and rec["trades"] > 0
        assert "picked by hand" in rec["note"] and "not a forecast" in rec["note"]
        assert ("lost to SPY" in rec["note"]) == (rec["return_pct"] < rec["benchmark_pct"]) == (not rec["beat_benchmark"])
        house = rec["strategy"] == "house"
        assert rec["fully_backtested"] == (not house) and ("cannot be fully backtested" in rec["note"]) == house
        assert (rec["chosen_on"] is not None) == bool(S.get(rec["strategy"]).grid)
    assert any("picked by hand" in a for a in res["assumptions"]) and any("P/E" in a for a in res["assumptions"])
    path = Path(tempfile.mkdtemp()) / "sub" / "backtests.json"
    BT.save(res, path)
    back = BT.load(path)
    assert back["rooms"]["tech"]["trend"] == json.loads(json.dumps(res["rooms"]["tech"]["trend"])) and back["code"] == BT.fingerprint()
    assert BT.headline(back["rooms"]["tech"]["trend"]).keys() == BT.HEADLINE_NONE.keys() and BT.headline(None) == BT.HEADLINE_NONE
    path.write_text('{"version": 1, "rooms": {"tech": {"x": {"sharpe": NaN}}}}')
    assert BT.load(path)["rooms"]["tech"]["x"]["sharpe"] is None                                 # a bad number becomes null, never NaN
    path.write_text("not json")
    assert BT.load(path) is None and BT.load(path.with_name("missing.json")) is None


def test_settings_are_chosen_without_looking_at_the_later_period():
    frames = fake.frames(days=640, start="2010-01-04")
    idx = frames["SPY"].index
    old = BT.TRAIN
    BT.TRAIN = (str(idx[300].date()), str(idx[519].date()))
    try:
        a = BT.select(frames)
        b = BT.select(fake.changed_after(frames, idx[519]))        # the same earlier period, a different later one
    finally:
        BT.TRAIN = old
    assert a == b and set(a) == {"momentum", "trend", "reversion"}
    for sid, sel in a.items():
        scores = [row["sharpe"] for row in sel["table"]]
        assert sel["candidates"] == len(S.get(sid).grid) and sel["chosen"] == sel["table"][scores.index(max(scores))]["settings"]


def test_the_real_choosing_period_ends_before_the_reporting_period_starts():
    assert BT.TRAIN[0] < BT.TRAIN[1] < BT.TEST_START and BT.HISTORY_START < BT.TRAIN[0]


def test_a_backtest_never_sees_company_figures():
    seen, real = [], R.value_note
    R.value_note = lambda t, m, info, peers: (seen.append((dict(info), {k: dict(v) for k, v in peers.items()})), real(t, m, info, peers))[1]
    try:
        frames = fake.frames(days=330)
        BT.simulate([S.get("house")], TECH, "momentum", frames, str(frames["SPY"].index[300].date()))
    finally:
        R.value_note = real
    assert len(seen) > 100 and all(info == {} and not any(peers.values()) for info, peers in seen)


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("ok", t.__name__)
    print(len(tests), "passed")
