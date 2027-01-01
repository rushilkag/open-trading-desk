"""Backtest tests. No network: every price is made up in fake_prices.py, and nothing is written outside a temporary folder.

  python -m pytest research-floor/tests/test_backtest.py     (or: python tests/test_backtest.py)
"""
import dataclasses
import hashlib
import json
import sys
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import backtest as BT  # noqa: E402
import fake_prices as fake  # noqa: E402
import fund as F  # noqa: E402
import research as R  # noqa: E402
import risk as K  # noqa: E402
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


def rough(days: int = 520, seed: int = 11, start: str = "2021-01-04") -> dict:
    """Made-up prices that swing hard and move together, so a full room is forecast to swing more than the risk limit."""
    rng, idx, out = np.random.default_rng(seed), pd.bdate_range(start, periods=days), {}
    market = rng.normal(0.0, 0.02, days)
    for k, t in enumerate(fake.TICKERS + ["SPY"]):
        steps = market + rng.normal((k % 6 - 2.5) * 0.0004, 0.010, days)
        out[t] = pd.DataFrame({"Close": 40.0 * (1 + k % 5) * np.exp(np.cumsum(steps)), "Volume": 1e6 * (1 + rng.random(days))}, index=idx)
    return out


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
    """The whole job on made-up prices: choose on the first stretch, report on the second. The prices are rough ones,
    so the risk officer has cuts to make and the report has something to say about them."""
    frames = rough(days=760, start="2010-01-04")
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
        picked = rec["chosen_on"] and rec["chosen_on"]["live_is_chosen"]                        # the note only claims a choice that was really made
        assert ("Its settings were chosen on" in rec["note"]) == bool(picked)
        assert ("a different setting scored best there" in rec["note"] and "was kept as it was" in rec["note"]) == (picked is False)
        assert ("It has no settings chosen from a list" in rec["note"]) == (rec["chosen_on"] is None)
        bare, drop = rec["no_risk_return_pct"], rec["no_risk_max_drawdown_pct"]                 # the same run without the risk officer, beside it
        assert bare is not None and drop <= 0 and "no_risk_sharpe" in rec and rec["note"].count("The risk officer ") == 1
        gain = round(round(rec["return_pct"], 1) - round(bare, 1), 1)                           # from the figures the sentence shows
        shallower = round(round(rec["max_drawdown_pct"], 1) - round(drop, 1), 1)
        assert (f"The risk officer hurt the return by {-gain:.1f} points" in rec["note"]) == (gain < 0)
        assert (f"The risk officer helped the return by {gain:.1f} points" in rec["note"]) == (gain > 0)
        assert ("The risk officer made no difference to the return" in rec["note"]) == (gain == 0)
        assert f"({rec['return_pct']:+.1f}% with it, {bare:+.1f}% without)" in rec["note"]
        assert (f"made the worst drop {shallower:.1f} points smaller" in rec["note"]) == (shallower > 0)
        assert (f"made the worst drop {-shallower:.1f} points bigger" in rec["note"]) == (shallower < 0)
    every = [r for v in res["rooms"].values() for r in v.values()]
    assert sum(r["no_risk_return_pct"] != r["return_pct"] for r in every) > len(every) / 2      # the risk officer really did something here
    start = res["periods"]["reported_on"][0]
    for risk, keys in ((True, ("return_pct", "max_drawdown_pct", "sharpe")), (False, ("no_risk_return_pct", "no_risk_max_drawdown_pct", "no_risk_sharpe"))):
        runs = BT.simulate(ALL, TECH, "momentum", frames, start, risk=risk)                     # the headline is the run with risk on
        for run in runs:
            st = BT.stats(run.series())
            assert [res["rooms"]["tech"][run.strategy.id][k] for k in keys] == [st["return_pct"], st["max_drawdown_pct"], st["sharpe"]]
    live = {sid: sel["live_is_chosen"] for sid, sel in res["selection"].items()}
    assert set(live.values()) == {True, False}, live                                            # these prices give both kinds of note
    other = next(sid for sid, ok in live.items() if not ok)
    best = res["selection"][other]["chosen"]
    assert best != S.get(other).s and all(f"{k}: " in res["fund"][other]["note"] for k in best)
    assert any("picked by hand" in a for a in res["assumptions"]) and any("P/E" in a for a in res["assumptions"])
    assert sum("risk officer" in a for a in res["assumptions"]) == 1 and any("over 20% a year" in a and "10% or 20% below its peak" in a for a in res["assumptions"])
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


# ---- the risk officer and the book's own costs: the same steps as the live floor ----
def test_no_hindsight_the_risk_officer_reads_nothing_after_the_decision_close():
    frames = rough()
    idx = frames["SPY"].index
    start, cut = str(idx[300].date()), idx[420]
    other = fake.changed_after(frames, cut)
    seen, real = [], K.review

    def watched(weights, view, nav=None, peak=None):
        seen.append((view.date, max(f.index[-1] for f in view.frames.values()), nav, peak))
        return real(weights, view, nav, peak)
    K.review = watched
    try:
        for lag in (0, 1):
            for strat in (S.EqualWeight(), S.Trend(window=50, short=True), S.get("house")):
                del seen[:]
                a = BT.simulate([strat], TECH, "momentum", frames, start, keep=True, lag=lag)[0]
                calls = list(seen)
                b = BT.simulate([strat], TECH, "momentum", other, start, keep=True, lag=lag)[0]
                nav, upto = a.series(), lambda rows: [r for r in rows if r[0] <= cut]
                assert len(calls) == len(a.targets) == len(a.reviews) > 200
                for (day, _), (seen_to, newest, value, peak) in zip(a.targets, calls):
                    assert newest == seen_to == idx[idx.get_loc(day) - lag]                      # the view ends `lag` days before the fill, and nothing in it is newer
                    if seen_to >= idx[300]:                                                      # the book it was handed is the room at that same close
                        assert value == nav[seen_to] and peak == nav[:seen_to].max() and peak >= value
                    else:
                        assert value is None and peak is None                                    # before the room existed there is no book
                rules = {x["rule"] for _, r in a.reviews for x in r.actions}
                assert rules == {"volatility", "drawdown"} if strat.id == "equal" else rules, strat.id       # it was cutting while it was watched
                same = lambda rows: [(d, dataclasses.asdict(r)) for d, r in rows]
                assert upto(a.fills) == upto(b.fills) and upto(a.targets) == upto(b.targets) and same(upto(a.reviews)) == same(upto(b.reviews))
                assert a.series()[:cut].equals(b.series()[:cut]) and not a.series().equals(b.series())
                assert same(a.reviews) != same(b.reviews)                                        # after the cut the two futures part
    finally:
        K.review = real


def live_floor(strat, tickers, style, frames, start, cost_bps, borrow_pct):
    """One room run the way app.run_pass runs it, a day at a time: the latest close is day D+1, the decision is made on the
    prior close D with frames cut by iloc[:-1], filled at D's closes, and only then valued at D+1."""
    cal = frames["SPY"].index
    book, values, fills, targets = F.Fund(["room"], BT.ROOM_START), [], [], []
    for i in range(int(cal.searchsorted(pd.Timestamp(start))), len(cal) - 1):
        prices = {t: frames[t].iloc[:i + 2] for t in tickers + ["SPY"]}                          # what the data worker holds on day D+1
        prior = {t: float(prices[t]["Close"].iloc[-2]) for t in tickers}
        last = {t: float(prices[t]["Close"].iloc[-1]) for t in tickers}
        view = S.make_view({t: d.iloc[:-1] for t, d in prices.items()}, tickers, {t: {} for t in tickers}, style)
        book.accrue_borrow("room", view.date, borrow_pct, prior)
        at = book.book_at("room", prior, view.date)
        d = strat.decide(view, book=at)                                                          # with the talk, as the floor does it
        made = book.rebalance("room", d.weights, prior, cost_bps=cost_bps)
        assert all(th["weight"] == d.weights[t] for t, th in d.theses.items())
        values.append(at["nav"]); targets.append((view.date, d.weights)); fills += [(view.date, f["ticker"], f["qty"], f["price"]) for f in made]
        book.mark(last, prev=prior)
    book.accrue_borrow("room", cal[-1], borrow_pct, last)                                        # the last night, which the backtest also pays for
    return book, values + [book.room_nav("room")], fills, targets


def test_the_live_floors_steps_and_a_backtest_give_the_same_book_to_the_cent():
    frames = rough(days=400)
    start = str(frames["SPY"].index[300].date())
    strats = ALL + [S.Trend(window=50, short=True), S.Momentum(months=6, short=True)]
    runs, cut = BT.simulate(strats, TECH, "momentum", frames, start, keep=True), set()
    for strat, run in zip(strats, runs):
        book, values, fills, targets = live_floor(strat, TECH, "momentum", frames, start, BT.COST_BPS, BT.BORROW_PCT)
        assert targets == run.targets and fills == run.fills and run.trades > 0, strat.id        # the same decisions and the same fills
        assert values == run.nav, strat.id                                                       # and the same value at every close
        paid = book.rooms["room"]["costs"]
        assert paid == {"trading": round(run.costs, 2), "borrow": round(run.borrow, 2)} and paid["trading"] > 0
        assert (paid["borrow"] > 0) == any(x < 0 for _, w in run.targets for x in w.values()), strat.id          # only a room that shorts pays to borrow
        cut |= {strat.id for (_, w), (_, r) in zip(run.targets, run.reviews) if w != r.before}
    assert {"equal", "trend", "house"} <= cut                                                    # with the risk officer cutting on the way


def test_without_the_risk_officer_a_backtest_trades_the_limited_weights_and_with_it_never_more():
    frames = rough()
    start = str(frames["SPY"].index[300].date())
    on = BT.simulate(ALL, TECH, "momentum", frames, start, keep=True)
    off = BT.simulate(ALL, TECH, "momentum", frames, start, keep=True, risk=False)
    assert BT.simulate([S.EqualWeight()], TECH, "momentum", frames, start, keep=True)[0].targets == on[-1].targets        # on is the default
    changed = set()
    for a, b in zip(on, off):
        assert b.reviews == [] and len(a.reviews) == len(a.targets) == len(b.targets)
        for (day, w), (_, r) in zip(a.targets, a.reviews):
            assert w == r.weights and all(abs(w[t]) <= abs(r.before[t]) and w[t] * r.before[t] >= 0 for t in w)
        hist = lambda day: {t: f.loc[:day] for t, f in frames.items()}
        for day, w in b.targets[::40]:                                                          # risk off is the strategy and the limits alone
            assert w == a.strategy.decide(S.make_view(hist(day), TECH, None, "momentum"), False, risk=False).weights
        changed |= {a.strategy.id} if a.targets != b.targets else set()
    assert {"house", "trend", "equal"} <= changed                                               # the rooms that fill up are the ones it cuts
    eq_on, eq_off = on[-1], off[-1]
    assert eq_on.series().pct_change().std() < eq_off.series().pct_change().std()               # smaller positions, a smaller swing
    assert all(sum(w.values()) < 0.9 for _, w in eq_on.targets[60:]) and all(abs(sum(w.values()) - 0.9) < 1e-9 for _, w in eq_off.targets)


def test_a_day_whose_targets_are_not_numbers_is_held_and_not_traded():
    class Broken(S.Strategy):
        """Asks for 10% of the first stock, except on even days of the month, when its answer is not a number."""
        id = name = "broken"

        def weights(self, view):
            return {view.tickers[0]: 0.10 if view.date.day % 2 else float("nan")}
    frames = flat(days=340)
    idx = frames["SPY"].index
    run = BT.simulate([Broken()], TECH, "", frames, str(idx[300].date()), keep=True)[0]
    even = [d for d in idx[300:-1] if d.day % 2 == 0]
    assert run.refused == len(even) > 5 and len(run.targets) == len(idx[300:-1]) - len(even)
    assert not {d for d, *_ in run.fills} & set(even) and len(run.nav) == 40                    # no trade on those days, and the run goes on
    held = sum(q for _, _, q, _ in run.fills)
    assert held == int(0.10 * BT.ROOM_START / 100) and abs(run.nav[-1] - (BT.ROOM_START - run.costs)) < 0.05         # never the 18% the limits alone would give


def test_the_risk_sentence_says_helped_or_hurt_and_by_how_much():
    st = lambda ret, dd: {"return_pct": ret, "max_drawdown_pct": dd}
    assert BT.risk_sentence(st(119.9, -26.9), st(140.2, -35.1)) == ("The risk officer hurt the return by 20.3 points (+119.9% with it, +140.2% without) "
                                                                    "and made the worst drop 8.2 points smaller (-26.9% against -35.1%).")
    assert BT.risk_sentence(st(-4.0, -30.0), st(-12.5, -28.0)) == ("The risk officer helped the return by 8.5 points (-4.0% with it, -12.5% without) "
                                                                   "and made the worst drop 2.0 points bigger (-30.0% against -28.0%).")
    assert BT.risk_sentence(st(7.25, -3.1), st(7.25, -3.1)) == ("The risk officer made no difference to the return (+7.2% with it, +7.2% without) "
                                                                "and left the worst drop where it was (-3.1% against -3.1%).")
    by_eye = BT.risk_sentence(st(119.94, -26.94), st(140.16, -35.06))                            # 20.22 apart, but the figures shown are 20.3 apart
    assert "hurt the return by 20.3 points (+119.9% with it, +140.2% without)" in by_eye and "8.2 points smaller (-26.9% against -35.1%)" in by_eye


def test_saved_results_are_dropped_when_the_risk_officers_code_changes():
    h = hashlib.sha1()
    for name in ("strategies.py", "backtest.py", "fund.py", "research.py", "risk.py"):
        h.update((BT.ROOT / name).read_bytes())
    assert BT.fingerprint() == h.hexdigest()[:12]


# ---- added with the review of December 2026: a day in progress, ties, and trims that are not trades ----
def test_a_download_never_ends_on_a_day_in_progress_and_that_days_price_changes_nothing():
    """No hindsight, and no half days: the newest market date of a download is dropped before anything is run."""
    import types
    frames = fake.frames(420)
    late = {t: (d.iloc[:-1] if t == "MSFT" else d) for t, d in frames.items()}          # one stock's newest row has not arrived
    cut = BT.finished_only(late)
    day = frames["SPY"].index[-2]
    assert all(d.index[-1] == day for d in cut.values()) and len(cut["SPY"]) == len(frames["SPY"]) - 1
    ahead = {t: (d.iloc[:-1] if t == "SPY" else d) for t, d in frames.items()}          # SPY's row is the late one: every stock is cut by SPY's dates
    assert all(d.index[-1] == frames["SPY"].index[-3] for d in BT.finished_only(ahead).values())
    wanted = [t for r in R.ROOMS.values() for t in r["tickers"]] + [R.BENCH]
    old, results = sys.modules.get("yfinance"), []
    try:
        for bump in (1.0, 1.5, 0.5):                                                    # three downloads that differ only in today's row
            today = {t: d.copy() for t, d in frames.items()}
            for d in today.values():
                d.iloc[-1, d.columns.get_loc("Close")] *= bump
            sys.modules["yfinance"] = types.SimpleNamespace(download=lambda tickers, **how: pd.concat({t: today[t] for t in tickers}, axis=1))
            got = BT.load_history()
            assert set(got) == set(wanted) and all(d.index[-1] == day for d in got.values())
            run = BT.simulate([S.get("momentum")], TECH, "momentum", got, str(frames["SPY"].index[300].date()))[0]
            results.append((run.nav, run.dates[-1], run.trades))
    finally:
        sys.modules.pop("yfinance") if old is None else sys.modules.update(yfinance=old)
    assert results[0] == results[1] == results[2] and results[0][1] == day and results[0][2] > 0


def test_an_exact_tie_is_reported_as_matched_and_never_as_beaten():
    idx = pd.bdate_range("2021-01-04", periods=60)
    nav = pd.Series(np.linspace(100.0, 110.0, 60), index=idx)
    tie = BT.record(S.get("equal"), nav, 10, 1000.0, 1.0, 0.0, nav * 3, nav / 2, None, None, "a test")
    assert tie["return_pct"] == tie["benchmark_pct"] == tie["equal_pct"]
    assert tie["beat_benchmark"] is False and tie["beat_equal"] is False
    assert "It matched SPY (+10.0%) and matched simply holding the same stocks equally (+10.0%)." in tie["note"] and "beat" not in tie["note"]
    ahead = BT.record(S.get("equal"), nav, 10, 1000.0, 1.0, 0.0, nav.iloc[::-1].set_axis(idx), nav ** 0.5, None, None, "a test")
    assert ahead["beat_benchmark"] is True and ahead["beat_equal"] is True and "It beat SPY" in ahead["note"] and "matched" not in ahead["note"]
    said = BT.record(S.get("equal"), nav, 10, 1000.0, 1.0, 0.0, nav, nav, None, None, "a test", how_chosen="It was kept by a test.")
    assert "It was kept by a test." in said["note"] and "no settings chosen from a list" not in said["note"]
    assert "no settings chosen from a list" in tie["note"]                             # the usual sentence when nothing else is said


def test_a_trim_back_to_size_is_a_fill_and_not_a_change_in_what_is_held():
    frames = fake.frames(420)
    held = BT.simulate([S.get("equal")], TECH, "momentum", frames, str(frames["SPY"].index[300].date()), keep=True)[0]
    assert held.changes == len(TECH) < held.trades                                      # six stocks bought once, then only trims
    opened = {}
    for day, t, qty, price in held.fills:
        opened.setdefault(t, day)
    assert len(opened) == held.changes and len(set(opened.values())) == 1
    turns = BT.simulate([S.get("momentum")], TECH, "momentum", frames, str(frames["SPY"].index[300].date()))[0]
    assert len(TECH) > 0 and turns.changes > 2 and turns.changes < turns.trades         # a rule that rotates changes what it holds


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("ok", t.__name__)
    print(len(tests), "passed")
