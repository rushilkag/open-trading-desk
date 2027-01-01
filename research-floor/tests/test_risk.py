"""Risk officer tests. No network: every price is made up in fake_prices.py or built by hand here.

  python -m pytest research-floor/tests/test_risk.py     (or: python tests/test_risk.py)
"""
import ast
import dataclasses
import json
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fake_prices as fake  # noqa: E402
import research as R  # noqa: E402
import risk as K  # noqa: E402
import strategies as S  # noqa: E402

TECH = R.ROOMS["tech"]["tickers"]
UP_DOWN, TWO_BY_TWO = [+1, -1], [+1, +1, -1, -1]          # two patterns of daily moves that are unrelated to each other
YEARLY = lambda a: a * np.sqrt(60 / 59 * 252)             # yearly swing of a stock that moves +a or -a every day, over 60 moves


def waves(moves: dict, days: int = 420, start: str = "2021-01-04") -> dict:
    """Prices built by hand: each ticker repeats its own list of daily moves, so every swing is known in advance. SPY is flat."""
    idx = pd.bdate_range(start, periods=days)
    mk = lambda pattern: pd.DataFrame({"Close": 100.0 * np.cumprod(1 + np.resize(np.asarray(pattern, float), days)), "Volume": 1e6}, index=idx)
    return {**{t: mk(p) for t, p in moves.items()}, "SPY": mk([0.0])}


def swing(a: float, pattern=UP_DOWN) -> list:
    return [a * x for x in pattern]


def view_at(frames, n=None, tickers=TECH):
    """What the risk officer sees after the first n rows."""
    return S.make_view({t: f.iloc[:n] for t, f in frames.items()}, tickers)


def as_json(r: K.Review) -> str:
    return json.dumps(dataclasses.asdict(r), sort_keys=True)


def refused(weights, view, **room) -> str:
    """Why the risk officer refused to review these weights. The test fails if it reviewed them."""
    try:
        K.review(weights, view, **room)
    except ValueError as e:
        return str(e)
    assert False, f"risk must refuse {weights}"


GAP_NOTE = " Check for a split, bad data or news. Risk changed nothing because of it."


def test_the_limits_are_the_round_numbers_written_down():
    """These were fixed before any backtest used them. If this test has to change, say why in risk.py first."""
    assert (K.TARGET_VOL, K.VOL_DAYS, K.BRAKES, K.GAP) == (0.20, 60, [(-0.10, 0.5), (-0.20, 0.25)], 0.25)
    board = " ".join(K.RULES)
    assert all(isinstance(r, str) and 10 < len(r) <= 110 for r in K.RULES) and 3 <= len(K.RULES) <= 6
    assert "60 daily moves" in board and "above 20% a year" in board and "more than 25% in a day" in board
    assert "10% below its past-year peak: targets cut to 50%. 20% below: cut to 25%." in board and K.PEAK_DAYS == 365
    assert "only shrink" in board and "never adds a position" in board


def test_a_calm_room_is_left_alone():
    v = view_at(fake.steady({t: 0.001 for t in TECH}))                  # every stock rises 0.1% a day: no swing at all
    w = {t: 0.15 for t in TECH}
    r = K.review(w, v, nav=100.0, peak=100.0)
    assert r.weights == w and r.before == w and r.scale == 1.0 and r.actions == [] and r.flags == []
    assert abs(r.forecast_vol) < 1e-9 and abs(r.forecast_vol_after) < 1e-9 and r.drawdown == 0.0
    assert K.say(r) == "Risk has no objection: forecast swing 0.0% a year."


def test_the_forecast_matches_a_swing_worked_out_by_hand():
    fr = waves({"AAPL": swing(0.02), "MSFT": swing(0.02), "NVDA": swing(-0.02), "GOOGL": swing(0.02, TWO_BY_TWO), "META": swing(0.01),
                "AMD": [0.0]})
    v, one = view_at(fr), YEARLY(0.02)
    f = lambda w: K.review(w, v).forecast_vol
    assert abs(one - 0.3202) < 1e-4                                     # 2% a day either way is about 32% a year
    assert abs(f({"AAPL": 0.18}) - 0.18 * one) < 1e-9                   # one stock: its swing times its weight
    assert abs(f({"AAPL": -0.18}) - 0.18 * one) < 1e-9                  # a short swings just as much
    assert abs(f({"AAPL": 0.18, "MSFT": 0.18}) - 0.36 * one) < 1e-9     # two that move together add up
    assert abs(f({"AAPL": 0.18, "NVDA": 0.18})) < 1e-9                  # two that move opposite cancel
    assert abs(f({"AAPL": 0.18, "MSFT": -0.18})) < 1e-9                 # so do a long and a short in stocks that move together
    assert abs(f({"AAPL": 0.18, "GOOGL": 0.18}) - 0.18 * one * np.sqrt(2)) < 1e-9      # two unrelated ones add as squares
    assert abs(f({"AAPL": 0.10, "META": 0.10}) - 0.10 * (one + YEARLY(0.01))) < 1e-9
    assert abs(f({"AAPL": 0.18, "AMD": 0.18}) - 0.18 * one) < 1e-9      # a stock that never moves adds nothing
    assert all(K.review(w, v).weights == w for w in ({"AAPL": 0.18}, {"AAPL": 0.18, "GOOGL": -0.18}))    # all under 20%: untouched


def test_a_room_that_swings_too_much_is_scaled_down_to_the_limit():
    v = view_at(waves({t: swing(0.02) for t in TECH}))                  # six stocks that all move 2% together every day
    w = {"AAPL": 0.18, "MSFT": 0.18, "NVDA": 0.18, "GOOGL": 0.18, "META": 0.18, "AMD": 0.0}
    r = K.review(w, v)
    forecast = 0.90 * YEARLY(0.02)                                      # 28.8% a year against a 20% limit
    assert abs(r.forecast_vol - forecast) < 1e-9 and abs(r.scale - 0.20 / forecast) < 1e-9 and 0.69 < r.scale < 0.70
    assert r.weights == {t: round(x * r.scale, 4) for t, x in w.items()} and r.weights["AAPL"] == 0.1249 and r.weights["AMD"] == 0.0
    assert abs(r.forecast_vol_after - 0.20) < 1e-3 and r.forecast_vol_after <= 0.20 + 1e-4 and r.before == w and r.drawdown is None
    assert r.actions == [{"rule": "volatility", "scale": r.scale,
                          "detail": "Forecast swing 28.8% a year is over the 20% limit, so every target is cut to 69% of its size."}]
    assert K.say(r) == "Risk cut the room to 69% of its targets: forecast swing 28.8% a year against a 20% limit."
    short = K.review({t: -x for t, x in w.items()}, v)                  # the same room short: the same cut, still short
    assert short.weights == {t: -x + 0.0 for t, x in r.weights.items()} and short.scale == r.scale
    half = K.review({t: x / 2 for t, x in w.items()}, v)                # half the size is 14.4% a year: no cut
    assert half.scale == 1.0 and half.actions == [] and K.say(half) == "Risk has no objection: forecast swing 14.4% a year."


def test_a_room_below_its_peak_has_its_exposure_braked():
    v = view_at(fake.steady({t: 0.001 for t in TECH}))                  # a calm room, so only the brake can act
    w = {"AAPL": 0.18, "MSFT": -0.15, "NVDA": 0.0}
    for nav, factor in ((100.0, 1.0), (104.0, 1.0), (90.01, 1.0), (90.0, 0.5), (85.0, 0.5), (80.01, 0.5), (80.0, 0.25), (40.0, 0.25)):
        r = K.review(w, v, nav=nav, peak=100.0)
        assert r.scale == factor and abs(r.drawdown - (nav / 100.0 - 1)) < 1e-12, nav
        assert r.weights == {"AAPL": round(0.18 * factor, 4), "MSFT": round(-0.15 * factor, 4), "NVDA": 0.0}
        assert [a["rule"] for a in r.actions] == ([] if factor == 1.0 else ["drawdown"])
    r = K.review(w, v, nav=87.7, peak=100.0)
    assert r.actions == [{"rule": "drawdown", "scale": 0.5,
                          "detail": "The room is 12.3% below its past-year peak, which reaches the 10% line, so every target is cut to 50% of its size."}]
    assert K.say(r) == "Risk cut the room to 50% of its targets: the room is 12.3% below its past-year peak."
    for nav, peak in ((None, 100.0), (50.0, None), (None, None), (50.0, 0.0), (50.0, float("nan"))):       # nothing to measure against
        r = K.review(w, v, nav=nav, peak=peak)
        assert r.drawdown is None and r.scale == 1.0 and r.weights == w and r.actions == []
        assert r.flags == ([] if nav is None or peak is None else [K.BAD_VALUE])                          # left out is quiet, unusable is said


def test_the_two_rules_multiply():
    v = view_at(waves({t: swing(0.02) for t in TECH}))
    w = {t: 0.18 for t in TECH[:5]}
    alone = K.review(w, v)
    for nav, factor in ((85.0, 0.5), (70.0, 0.25)):
        r = K.review(w, v, nav=nav, peak=100.0)
        assert [a["rule"] for a in r.actions] == ["volatility", "drawdown"] and [a["scale"] for a in r.actions] == [alone.scale, factor]
        assert abs(r.scale - alone.scale * factor) < 1e-12 and r.weights == {t: round(0.18 * alone.scale * factor, 4) for t in w}
        assert r.forecast_vol == alone.forecast_vol and abs(r.forecast_vol_after - 0.20 * factor) < 1e-3
    assert K.say(K.review(w, v, nav=85.0, peak=100.0)) == ("Risk cut the room to 35% of its targets: forecast swing 28.8% a year "
                                                           "against a 20% limit and the room is 15.0% below its past-year peak.")


def test_risk_never_raises_a_weight_flips_a_sign_or_opens_a_position():
    rng, frames, cuts = np.random.default_rng(3), fake.frames(), 0
    wild = {t: f.assign(Close=f["Close"].iloc[0] * np.exp(np.cumsum(np.log(f["Close"]).diff().fillna(0) * 4))) for t, f in frames.items()}
    for trial in range(400):
        fr = wild if trial % 2 else frames                             # every other trial is a room four times as jumpy
        names = [str(t) for t in rng.choice(fake.TICKERS, 6, replace=False)] + ["NOT_LISTED"]
        w = {t: float(rng.choice([0.0, 0.18, -0.18, 0.15, round(rng.uniform(-0.18, 0.18), 4), rng.uniform(-0.5, 0.5), 0.00004])) for t in names}
        nav = [None, 100.0, 91.0, 85.0, 60.0, 130.0][trial % 6]
        r = K.review(w, view_at(fr, int(rng.integers(100, 700)), names), nav=nav, peak=100.0)
        assert list(r.weights) == list(w) and r.before == w and 0.0 < r.scale <= 1.0
        for t, x in w.items():
            y = r.weights[t]
            assert abs(y) <= abs(x), (t, x, y)                         # never larger in size
            assert y == 0 or (y > 0) == (x > 0), (t, x, y)             # never a different sign
            assert x != 0 or (y == 0 and str(y) == "0.0")              # never a new position
        if r.forecast_vol is not None:
            assert r.forecast_vol_after <= r.forecast_vol + 1e-3
        assert (r.scale < 1.0) == bool(r.actions) and abs(r.scale - float(np.prod([a["scale"] for a in r.actions]))) < 1e-12
        cuts += r.scale < 1.0
    assert 100 < cuts < 400                                            # the trials covered both a cut and no cut
    v = view_at(waves({t: swing(0.02) for t in TECH}))                  # six stocks that all move 2% together every day
    for sign in (1, -1):                                                # 0.00006 cut to 89% is 0.0000535, which rounds UP to 0.0001
        r = K.review({"AAPL": sign * 0.00006, "MSFT": sign * 0.70}, v)
        assert 0.89 < r.scale < 0.90 and r.weights["MSFT"] == sign * 0.6246
        assert abs(r.weights["AAPL"]) <= 0.00006 and r.weights["AAPL"] * sign >= 0, r.weights      # rounding may not make it bigger


def test_the_same_input_always_gives_the_same_review():
    frames = fake.frames()
    v = view_at(frames, 500)
    w = {"AAPL": 0.18, "MSFT": -0.18, "NVDA": 0.18, "GOOGL": 0.0, "META": 0.15, "AMD": 0.18}
    kept, closes = dict(w), {t: f["Close"].copy() for t, f in v.frames.items()}
    a, b = K.review(w, v, nav=88.0, peak=100.0), K.review(w, v, nav=88.0, peak=100.0)
    assert a == b and as_json(a) == as_json(b) and K.say(a) == K.say(b)
    shuffled = K.review(dict(reversed(list(w.items()))), v, nav=88.0, peak=100.0)                # the same weights in another order
    assert shuffled == a and K.say(shuffled) == K.say(a)
    assert K.review(w, view_at(frames, 500), nav=88.0, peak=100.0) == a                          # a fresh view of the same history
    assert w == kept and all(v.frames[t]["Close"].equals(c) for t, c in closes.items())          # and nothing it was handed is changed
    assert json.loads(as_json(a))["weights"] == a.weights                                        # a review can be saved as JSON


def test_a_different_future_cannot_change_a_review():
    frames = fake.frames()
    w = {"AAPL": 0.18, "MSFT": 0.18, "NVDA": 0.18, "GOOGL": -0.18, "META": 0.09, "AMD": 0.09}
    for n in (300, 455, 620):
        day = frames["SPY"].index[n - 1]
        a = K.review(w, view_at(frames, n), nav=83.0, peak=100.0)
        assert a.forecast_vol > 0.01 and view_at(frames, n).date == day
        later = fake.changed_after(frames, day)                         # everything after the decision close is different
        assert not later["AAPL"]["Close"].equals(frames["AAPL"]["Close"])
        b = K.review(w, view_at(later, n), nav=83.0, peak=100.0)
        assert a == b and as_json(a) == as_json(b) and K.say(a) == K.say(b)
        old = {t: f.copy() for t, f in frames.items()}                  # it reads the last 60 daily moves and nothing older
        for f in old.values():
            f.iloc[:n - K.VOL_DAYS - 1, f.columns.get_loc("Close")] *= 3.0
        assert K.review(w, view_at(old, n), nav=83.0, peak=100.0) == a
        moved = {t: f.copy() for t, f in frames.items()}                # the check has teeth: a close it does read changes the answer
        moved["AAPL"].iloc[n - 2, moved["AAPL"].columns.get_loc("Close")] *= 1.1
        assert K.review(w, view_at(moved, n), nav=83.0, peak=100.0).forecast_vol != a.forecast_vol


def test_rows_dated_after_the_decision_close_are_never_read():
    """The live floor cuts each frame by its own last row, so a stock's frame can run past the benchmark's last day.
    These views are built by hand with those later rows still in them: the review must be the one made without them."""
    frames = fake.frames()
    w = {"AAPL": 0.18, "MSFT": 0.18, "NVDA": 0.18, "GOOGL": -0.18, "META": 0.09, "AMD": 0.09}
    for n, extra in ((300, 1), (455, 5), (620, 50)):
        day = frames["SPY"].index[n - 1]
        a = K.review(w, view_at(frames, n), nav=83.0, peak=100.0)       # nothing after the decision close is in this view
        late = {t: (f.iloc[:n] if t == "SPY" else f.iloc[:n + extra].copy()) for t, f in frames.items() if t in [*TECH, "SPY"]}
        jump = {t: f.copy() for t, f in late.items()}
        for t in TECH:
            jump[t].iloc[n:, jump[t].columns.get_loc("Close")] *= 1.5   # every stock jumps 50% the day after the decision close
        for fr in (late, jump):
            v = S.View(list(TECH), fr)
            assert v.date == day and len(v.frames["AAPL"]) == n + extra and v.frames["AAPL"].index[-1] > day
            b = K.review(w, v, nav=83.0, peak=100.0)
            assert a == b and as_json(a) == as_json(b) and K.say(a) == K.say(b), (n, extra)
        assert not any("moved" in f for f in a.flags)                   # so the 50% jump was not seen by the gap check either
        seen = {t: f.copy() for t, f in late.items()}                   # the check has teeth: the decision close itself is read
        seen["AAPL"].iloc[n - 1, seen["AAPL"].columns.get_loc("Close")] *= 1.5
        assert any("AAPL moved +" in f for f in K.review(w, S.View(list(TECH), seen), nav=83.0, peak=100.0).flags)


def test_empty_or_all_zero_weights_come_back_unchanged():
    v = view_at(waves({t: swing(0.05) for t in TECH}))                  # a very jumpy room, well below its peak
    for w in ({}, {"AAPL": 0.0}, {t: 0.0 for t in TECH}, {"NOT_LISTED": 0}):
        r = K.review(w, v, nav=50.0, peak=100.0)
        assert r.weights == w and r.before == w and r.scale == 1.0 and r.actions == [] and r.flags == []
        assert r.forecast_vol == 0.0 and r.forecast_vol_after == 0.0 and r.drawdown == -0.5
        assert K.say(r) == "Risk has no objection: the room holds nothing."
    assert K.review({}, S.View([], {})).weights == {}                   # even with no prices at all


def test_a_stock_too_new_to_measure_counts_as_the_most_volatile_one():
    fr = waves({"AAPL": swing(0.01), "MSFT": swing(0.02), "NVDA": swing(0.03), "META": swing(-0.01)})
    fr["META"] = fr["META"].iloc[-30:]                                  # listed 30 days ago: too few moves to measure
    v, big = view_at(fr), YEARLY(0.03)
    r = K.review({"AAPL": 0.10, "META": 0.10}, v)                       # NVDA and MSFT are not held, so they do not come into it
    assert abs(r.forecast_vol - 0.20 * YEARLY(0.01)) < 1e-9             # AAPL is the only held stock with a measure: META swings like it
    r = K.review({"AAPL": 0.10, "NVDA": 0.10, "META": 0.10}, v)
    assert abs(r.forecast_vol - (0.10 * YEARLY(0.01) + 0.20 * big)) < 1e-9
    assert r.flags == ["Too little price history for META: counted as swinging like NVDA, the most volatile stock held."]
    hedge = K.review({"AAPL": 0.10, "NVDA": 0.10, "META": -0.10}, v)    # short the new stock: it is still not counted as a hedge
    assert abs(hedge.forecast_vol - r.forecast_vol) < 1e-9
    assert r.forecast_vol > K.review({"AAPL": 0.10, "NVDA": 0.10}, v).forecast_vol
    for w in ({"NVDA": -0.10, "META": 0.10}, {"NVDA": 0.10, "META": -0.10}, {"NVDA": -0.10, "NOT_LISTED": 0.10}):
        assert abs(K.review(w, v).forecast_vol - 0.20 * big) < 1e-9     # nor is a short in the most volatile stock hedged by the new one
    for w in ({"META": 0.18, "NVDA": 0.18, "MSFT": 0.18}, {"META": -0.18, "NVDA": 0.18, "MSFT": 0.18}):
        cut = K.review(w, v)                                            # 0.36 at 3% a day and 0.18 at 2%: far over the limit
        assert abs(cut.forecast_vol - (0.36 * big + 0.18 * YEARLY(0.02))) < 1e-9 and abs(cut.scale - 0.20 / cut.forecast_vol) < 1e-12
        assert cut.weights == {t: round(x * cut.scale, 4) for t, x in w.items()}
    gone = K.review({"AAPL": 0.10, "NOT_LISTED": 0.10}, v)              # a stock with no prices at all is treated the same way
    assert abs(gone.forecast_vol - 0.20 * YEARLY(0.01)) < 1e-9 and "NOT_LISTED" in gone.flags[0]


def test_with_too_little_history_risk_skips_the_forecast_and_says_so():
    fr = waves({t: swing(0.05) for t in TECH}, days=K.VOL_DAYS)        # 60 closes are only 59 daily moves: one short
    w = {t: 0.15 for t in TECH}
    r = K.review(w, view_at(fr))
    assert r.weights == w and r.scale == 1.0 and r.actions == [] and r.forecast_vol is None and r.forecast_vol_after is None
    assert r.flags == [K.NO_FORECAST] and "Too little price history" in K.NO_FORECAST
    assert K.say(r) == "Risk could not forecast the room's swing, so it changed nothing."
    enough = K.review(w, view_at(waves({t: swing(0.05) for t in TECH}, days=K.VOL_DAYS + 1)))
    assert enough.forecast_vol is not None and enough.scale < 1.0       # one more close and the forecast is there
    r = K.review({"NOT_LISTED": 0.15, "ALSO_NOT": -0.15}, view_at(fake.frames(), 500))               # no held stock can be measured
    assert r.forecast_vol is None and r.flags == [K.NO_FORECAST] and r.weights == r.before
    braked = K.review(w, view_at(fr), nav=75.0, peak=100.0)             # the brake needs no forecast, so it still applies
    assert braked.scale == 0.25 and braked.weights == {t: 0.0375 for t in TECH} and braked.flags == [K.NO_FORECAST]
    assert K.say(braked) == "Risk cut the room to 25% of its targets: the room is 25.0% below its past-year peak. It left 1 note for a person to check."


def test_a_big_one_day_move_is_flagged_and_changes_nothing():
    def with_jump(size, rows_ago):
        fr = fake.steady({t: 0.0 for t in TECH})
        fr["NVDA"].iloc[-rows_ago:, 0] *= 1 + size                      # one jump, then flat again
        return fr, fr["NVDA"].index[-rows_ago].date()
    w = {"AAPL": 0.05, "NVDA": 0.05, "AMD": 0.0}
    fr, day = with_jump(-0.30, 5)
    r = K.review(w, view_at(fr))
    assert r.flags == [f"NVDA moved -30.0% in one day on {day}, more than 25%." + GAP_NOTE]
    assert r.weights == w and r.scale == 1.0 and r.actions == [] and 0 < r.forecast_vol < K.TARGET_VOL
    assert K.say(r) == f"Risk has no objection: forecast swing {r.forecast_vol * 100:.1f}% a year. It left 1 note for a person to check."
    assert K.review(w, view_at(with_jump(0.30, 1)[0])).flags[0].startswith("NVDA moved +30.0% in one day")      # on the decision close itself
    assert K.review(w, view_at(with_jump(0.24, 5)[0])).flags == []      # under the line: no flag
    assert K.review(w, view_at(with_jump(-0.30, K.VOL_DAYS + 5)[0])).flags == []        # older than the moves the forecast reads
    assert K.review({"AAPL": 0.05, "NVDA": 0.0}, view_at(fr)).flags == []               # not held: not this room's problem
    big = K.review({"NVDA": 0.18}, view_at(fr))                         # the jump is real data to the forecast, which may cut for its own reason
    assert [a["rule"] for a in big.actions] == (["volatility"] if big.forecast_vol > K.TARGET_VOL else []) and len(big.flags) == 1
    fr = fake.steady({t: 0.0 for t in TECH})                            # two big days: one flag that counts them and names the bigger
    fr["NVDA"].iloc[-20:, 0] *= 1.30
    fr["NVDA"].iloc[-5:, 0] *= 0.60
    assert K.review(w, view_at(fr)).flags == [f"NVDA moved more than 25% in a day on 2 days, the biggest -40.0% on {day}." + GAP_NOTE]


def test_a_big_move_is_flagged_even_with_too_little_history_to_forecast():
    w = {"NVDA": 0.18, "AAPL": 0.10}
    for days in (2, 40, K.VOL_DAYS):                                    # two closes are enough to see one move
        fr = fake.steady({t: 0.0 for t in TECH}, days=days)
        fr["NVDA"].iloc[-1:, 0] *= 0.5                                  # NVDA halves on the decision close
        r = K.review(w, view_at(fr))
        assert r.flags == [K.NO_FORECAST, f"NVDA moved -50.0% in one day on {fr['NVDA'].index[-1].date()}, more than 25%." + GAP_NOTE]
        assert r.weights == w and r.scale == 1.0 and r.forecast_vol is None
        assert K.say(r) == "Risk could not forecast the room's swing, so it changed nothing. It left 1 note for a person to check."
    assert K.review(w, view_at(fake.steady({t: 0.0 for t in TECH}, days=1))).flags == [K.NO_FORECAST]       # one close: no move to look at


def test_a_change_across_days_with_no_close_is_not_called_a_one_day_move():
    new = "Too little price history for NVDA: counted as swinging like AAPL, the most volatile stock held."
    w = {"NVDA": 0.05, "AAPL": 0.05}
    fr = fake.steady({t: 0.01 for t in TECH})                           # everything rises 1% a day: no big day anywhere
    fr["NVDA"] = pd.concat([fr["NVDA"].iloc[:-45], fr["NVDA"].iloc[-15:]])              # NVDA has no rows for 30 days in the window
    back = fr["NVDA"]["Close"]
    assert back.iloc[-15] / back.iloc[-16] - 1 > K.GAP                  # either side of the hole the closes are 36% apart
    assert K.review(w, view_at(fr)).flags == [new]                      # which is 31 days of 1%, not one day of 36%
    fr["NVDA"].iloc[-5:, 0] *= 1.30                                     # a real one-day jump after the hole is still flagged
    day = fr["NVDA"].index[-5].date()
    assert K.review(w, view_at(fr)).flags == [new, f"NVDA moved +31.3% in one day on {day}, more than 25%." + GAP_NOTE]


def test_a_target_that_is_not_a_number_stops_the_review():
    v = view_at(waves({t: swing(0.05) for t in TECH}))                  # six stocks that all move 5% together every day
    w = {t: 0.18 for t in TECH[:4]}
    assert K.review(w, v).scale < 0.5                                   # on its own this room is far over the limit
    for bad in (float("nan"), float("inf"), float("-inf"), None, "a lot"):
        for name in ("META", "NOT_LISTED"):                             # it must never come back as "no objection", or come back at all
            why = refused({**w, name: bad}, v)
            assert "not a number" in why and name in why and "AAPL" not in why, why
    assert "AMD, META" in refused({"META": float("nan"), "AAPL": 0.18, "AMD": float("inf")}, v)          # every bad one is named
    assert "AAPL" in refused({"AAPL": float("nan")}, S.View([], {}))    # refused before any price is looked at
    v = view_at(waves({"AAPL": swing(0.05), "MSFT": swing(0.02)}))
    for w in ({"AAPL": 1e200, "MSFT": 1e200}, {"AAPL": 1e200, "MSFT": -1e200}):                          # numbers, but too large for the forecast's sums
        huge = K.review(w, v)                                           # the first sum comes out endless, the second as no number at all
        assert huge.forecast_vol is None and huge.forecast_vol_after is None and huge.flags == [K.BAD_FORECAST] and huge.scale == 1.0
        assert K.say(huge) == "Risk could not forecast the room's swing, so it changed nothing."         # never "no objection: 0.0%"
    assert "did not come out as a number" in K.BAD_FORECAST


def test_a_cut_too_small_to_move_any_weight_is_not_reported_as_a_cut():
    v = view_at(waves({t: swing(0.05) for t in TECH}))
    first = K.review({t: 0.18 for t in TECH[:4]}, v)                    # 57.6% a year: cut to 0.06247 each, which rounds UP to 0.0625
    assert first.weights == {t: 0.0625 for t in TECH[:4]} and 0.20 < first.forecast_vol_after < 0.2002
    again = K.review(first.weights, v)                                  # reviewing the answer: a hair over, and nothing 4 places can remove
    assert again.weights == first.weights and again.scale == 1.0 and again.actions == [] and again.flags == []
    assert again.forecast_vol == again.forecast_vol_after == first.forecast_vol_after
    assert K.say(again) == "Risk has no objection: forecast swing 20.0% a year."
    real = K.review({"AAPL": 0.2502}, v)                                # a little further over: the cut moves the weight, so it is a cut
    assert real.weights == {"AAPL": 0.2499} and 0.9986 < real.scale < 0.9988 and [a["rule"] for a in real.actions] == ["volatility"]
    assert real.actions[0]["detail"] == "Forecast swing 20.03% a year is over the 20% limit, so every target is cut to 99.9% of its size."
    assert K.say(real) == "Risk cut the room to 99.9% of its targets: forecast swing 20.03% a year against a 20% limit."


def test_messy_prices_or_room_values_are_flagged_and_never_stop_a_review():
    frames = {t: f.iloc[:500] for t, f in fake.frames().items() if t in [*TECH, "SPY"]}
    w = {"AAPL": 0.18, "MSFT": -0.10}
    clean = K.review(w, S.View(list(TECH), frames))
    assert clean.forecast_vol > 0.01 and clean.flags == []
    for t in ("AAPL", "SPY"):                                           # the same day twice, the first with a wrong price: the last one counts
        twice = pd.concat([frames[t].iloc[:-1], frames[t].iloc[-1:] * 3.0, frames[t].iloc[-1:]])
        assert K.review(w, S.View(list(TECH), {**frames, t: twice})) == clean, t
    bare = K.review(w, S.View(list(TECH), {**frames, "MSFT": frames["MSFT"][["Volume"]]}))               # a frame with no closes at all
    assert bare.flags == ["Too little price history for MSFT: counted as swinging like AAPL, the most volatile stock held."]
    assert bare == K.review(w, S.View(list(TECH), {t: f for t, f in frames.items() if t != "MSFT"}))    # the same as having no frame
    v = S.View(list(TECH), frames)
    for nav, peak in (("ninety", 100.0), (90.0, "peak"), (float("inf"), 100.0), (50.0, -5.0), (50.0, [100.0])):
        r = K.review(w, v, nav=nav, peak=peak)                          # a room value that is not a usable number: no brake, and it says so
        assert r.drawdown is None and r.weights == w and r.flags == [K.BAD_VALUE] and "brake was skipped" in K.BAD_VALUE
        assert K.say(r) == f"Risk has no objection: forecast swing {r.forecast_vol * 100:.1f}% a year. It left 1 note for a person to check."
    for nav in ("85", np.float64(85.0), 85):                            # a number in another form is still a number
        r = K.review(w, v, nav=nav, peak=100.0)
        assert abs(r.drawdown + 0.15) < 1e-12 and r.scale == 0.5 and r.flags == []
    assert K.review({}, v, nav="ninety", peak=100.0).flags == [K.BAD_VALUE]                              # said even when the room holds nothing


def test_what_risk_says_uses_only_numbers_from_the_review():
    frames = fake.frames()
    wild = {t: f.assign(Close=f["Close"].iloc[0] * np.exp(np.cumsum(np.log(f["Close"]).diff().fillna(0) * 4))) for t, f in frames.items()}
    w, seen = {t: 0.15 for t in TECH}, set()
    for fr in (frames, wild):
        for nav in (None, 100.0, 87.0, 61.0):
            r = K.review(w, view_at(fr, 600), nav=nav, peak=100.0)
            text = K.say(r)
            allowed = {f"{r.scale * 100:.0f}%", f"{r.forecast_vol * 100:.1f}%", "20%", str(len(r.flags))}
            allowed |= {f"{-r.drawdown * 100:.1f}%"} if nav else set()
            assert set(re.findall(r"\d+(?:\.\d+)?%?", text)) <= allowed, text
            assert text.count(". ") <= 1 and text.endswith("."), text
            assert text.startswith("Risk cut the room to") == (r.scale < 1.0) and text.startswith("Risk has no objection") == (r.scale == 1.0)
            assert ("against a 20% limit" in text) == (r.forecast_vol > K.TARGET_VOL) and ("below its past-year peak" in text) == (nav in (87.0, 61.0))
            seen.add(tuple(a["rule"] for a in r.actions))
    assert seen == {(), ("volatility",), ("drawdown",), ("volatility", "drawdown")}


def test_the_risk_officer_is_plain_arithmetic_with_no_way_out():
    """Paper only, and no model: risk.py loads numpy and nothing that could trade, fetch, save or ask Claude."""
    tree = ast.parse(Path(K.__file__).read_text())
    named = lambda n: {n.module} if isinstance(n, ast.ImportFrom) else {a.name for a in n.names} if isinstance(n, ast.Import) else set()
    loaded = set().union(*(named(n) for n in tree.body))                # what is imported when the file runs
    hints = set().union(*(named(n) for i in tree.body if isinstance(i, ast.If) for n in i.body))         # names used only in type hints
    assert loaded == {"__future__", "dataclasses", "typing", "numpy"} and hints == {"pandas", "strategies"}
    assert not any(named(n) for n in ast.walk(tree) if n not in tree.body and not any(n in i.body for i in tree.body if isinstance(i, ast.If)))
    assert not {"fund", "app", "agents", "news", "backtest", "yfinance"} & {m for m in sys.modules if getattr(K, m, None) is sys.modules[m]}
    called = {n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    assert not called & {"open", "eval", "exec", "print", "input", "__import__"}
    assert [f.name for f in dataclasses.fields(K.Review)] == ["weights", "before", "scale", "forecast_vol", "forecast_vol_after",
                                                              "drawdown", "actions", "flags"]


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("ok", t.__name__)
    print(len(tests), "passed")
