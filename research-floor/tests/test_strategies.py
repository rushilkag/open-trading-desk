"""Strategy tests. No network: every price is made up in fake_prices.py.

  python -m pytest research-floor/tests/test_strategies.py     (or: python tests/test_strategies.py)
"""
import dataclasses
import json
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fake_prices as fake  # noqa: E402
import fund as F  # noqa: E402
import research as R  # noqa: E402
import risk as K  # noqa: E402
import strategies as S  # noqa: E402

TECH = R.ROOMS["tech"]["tickers"]
DRIFTS = dict(zip(TECH, [-0.002, -0.001, 0.0, 0.001, 0.002, 0.003]))        # AAPL falls fastest, AMD rises fastest
OLD_THESIS_KEYS = {"ticker", "name", "stance", "score", "conviction", "headline", "for", "against", "wrong_if", "risk", "price", "as_of",
                   "ret_3m", "notes", "market_cap"}


def view_at(frames, n, tickers=TECH, style="momentum", info=None):
    """What a strategy sees after the first n rows."""
    return S.make_view({t: f.iloc[:n] for t, f in frames.items()}, tickers, info, style)


def every_variant():
    return list(S.STRATEGIES.values()) + [type(s)(**g) for s in S.STRATEGIES.values() for g in s.grid]


def rough(days: int = 520, seed: int = 11, start: str = "2021-01-04") -> dict:
    """Made-up prices that swing hard and move together, so a full room is forecast to swing more than the risk limit."""
    rng, idx, out = np.random.default_rng(seed), pd.bdate_range(start, periods=days), {}
    market = rng.normal(0.0, 0.02, days)
    for k, t in enumerate(fake.TICKERS + ["SPY"]):
        steps = market + rng.normal((k % 6 - 2.5) * 0.0004, 0.010, days)
        out[t] = pd.DataFrame({"Close": 40.0 * (1 + k % 5) * np.exp(np.cumsum(steps)), "Volume": 1e6 * (1 + rng.random(days))}, index=idx)
    return out


DOWN = {"nav": 85.0, "peak": 100.0}                               # a room 15% below its past-year peak: past the first brake line


def test_menu_has_the_default_and_at_least_three_more():
    assert S.DEFAULT == "house" and S.DEFAULT in S.STRATEGIES and len(S.STRATEGIES) >= 4
    assert [m["id"] for m in S.menu()] == list(S.STRATEGIES)
    for s in S.STRATEGIES.values():
        d = s.describe()
        assert json.loads(json.dumps(d)) == d and set(d) == {"id", "name", "summary", "rules"}
        assert d["name"] and len(d["name"]) <= 20 and d["summary"].endswith(".")
        assert 3 <= len(d["rules"]) <= 7 and all(isinstance(r, str) and 10 < len(r) <= 110 for r in d["rules"])
        assert d["rules"] == s.rules() and d["rules"][-2:] == [S.LIMITS_RULE, S.RISK_RULE]       # every board ends with the limits, then risk
        assert s.s in s.grid or not s.grid                       # the live settings are one of the tested candidates
    assert S.get("house").uses_company_figures and not any(s.uses_company_figures for k, s in S.STRATEGIES.items() if k != "house")
    try:
        S.Trend(speed=3)
        assert False, "an unknown setting must be refused"
    except ValueError:
        pass


def test_rules_give_the_known_answer_on_steady_prices():
    v = view_at(fake.steady(DRIFTS), 420)
    assert S.Momentum(months=6, short=False).decide(v, False).weights == {"AAPL": 0, "MSFT": 0, "NVDA": 0, "GOOGL": 0, "META": 0.18, "AMD": 0.18}
    assert S.Momentum(months=12, short=True).decide(v, False).weights == {"AAPL": -0.18, "MSFT": -0.18, "NVDA": 0, "GOOGL": 0, "META": 0.18, "AMD": 0.18}
    assert S.Trend(window=200, short=False).decide(v, False).weights == {"AAPL": 0, "MSFT": 0, "NVDA": 0, "GOOGL": 0.15, "META": 0.15, "AMD": 0.15}
    assert S.Trend(window=50, short=True).decide(v, False).weights == {"AAPL": -0.15, "MSFT": -0.15, "NVDA": -0.15, "GOOGL": 0.15, "META": 0.15, "AMD": 0.15}
    assert S.Reversion(days=10, short=False).decide(v, False).weights == {"AAPL": 0.18, "MSFT": 0.18, "NVDA": 0, "GOOGL": 0, "META": 0, "AMD": 0}
    assert S.Reversion(days=3, short=True).decide(v, False).weights == {"AAPL": 0.18, "MSFT": 0.18, "NVDA": 0, "GOOGL": 0, "META": -0.18, "AMD": -0.18}
    assert S.EqualWeight().decide(v, False).weights == {t: 0.15 for t in TECH}


def test_every_strategy_stays_inside_the_limits():
    frames = fake.frames()
    for n in range(300, 700, 37):
        for rid, cfg in R.ROOMS.items():
            v = view_at(frames, n, cfg["tickers"], cfg["style"])
            for s in every_variant():
                w = s.decide(v, False).weights
                assert set(w) == set(cfg["tickers"]) and max(abs(x) for x in w.values()) <= F.MAX_NAME
                assert sum(abs(x) for x in w.values()) <= F.MAX_GROSS + 1e-9

    class Greedy(S.Strategy):                                     # a strategy that asks for far too much still gets the limits
        def weights(self, view):
            return {t: 0.5 for t in view.tickers}
    w = Greedy().decide(view_at(frames, 500), False).weights
    assert max(w.values()) <= F.MAX_NAME and abs(sum(w.values()) - F.MAX_GROSS) < 1e-3


def test_a_view_holds_nothing_after_the_decision_close():
    frames = fake.frames()
    v = view_at(frames, 500)
    day = frames["SPY"].index[499]
    assert v.date == day and all(f.index[-1] <= day and len(f) <= S.LOOKBACK for f in v.frames.values())
    later = fake.changed_after(frames, day)                       # a different future must not change anything decided today
    for s in every_variant():
        a, b = s.decide(v), s.decide(view_at(later, 500))
        assert a.weights == b.weights and json.dumps(a.theses, sort_keys=True) == json.dumps(b.theses, sort_keys=True)


def test_momentum_is_ranked_at_month_ends_only():
    frames, mom = fake.frames(), S.get("momentum")
    idx = frames["SPY"].index
    n = next(i for i in range(450, 600) if idx[i].month != idx[i - 1].month)          # the first close of a month
    last = next(i for i in range(n, 700) if idx[i + 1].month != idx[n].month)         # the last close of that month
    base = mom.decide(view_at(frames, n + 1), False).weights
    assert any(base.values())
    wild = fake.changed_after(frames, idx[n - 1])                 # everything inside the month is different
    for i in range(n, last + 1):
        assert mom.decide(view_at(frames, i + 1), False).weights == base
        assert mom.decide(view_at(wild, i + 1), False).weights == base


def test_a_stock_with_too_little_history_is_left_alone():
    frames = fake.frames()
    frames["META"] = frames["META"].iloc[-100:]                   # listed 100 days ago
    v = view_at(frames, 700)
    assert "META" not in v.tickers and len(v.tickers) == 5
    for s in every_variant():
        d = s.decide(v)
        assert "META" not in d.weights and "META" not in d.theses
    stale = dict(frames, AMD=frames["AMD"].iloc[:-3])             # AMD did not trade on the decision day
    assert "AMD" not in view_at(stale, 700).tickers


def test_what_the_desks_say_matches_the_trade():
    frames = fake.frames()
    v = view_at(frames, 650, info={"AAPL": {"shortName": "Apple Inc.", "forwardPE": 28.0, "marketCap": 3e12}})
    words = {"momentum": "momentum", "trend": "200-day average", "reversion": "over 10 days", "equal": "hold it either way"}
    for sid, s in S.STRATEGIES.items():
        d = s.decide(v)
        assert set(d.theses) == set(TECH) and json.loads(json.dumps(d.theses))
        for t, th in d.theses.items():
            assert OLD_THESIS_KEYS <= set(th) and set(th["notes"]) == {"trend", "value", "risk"}
            assert th["weight"] == d.weights[t] and th["strategy"] == sid
            assert th["stance"] == ("LONG" if d.weights[t] > 0 else "SHORT" if d.weights[t] < 0 else "WATCH") and 1 <= th["conviction"] <= 5
            for desk in ("tape", "book", "md"):
                assert th["desk"][desk]["say"] and th["desk"][desk]["lines"] and all(len(r) == 2 for r in th["desk"][desk]["rows"])
            assert t in th["desk"]["md"]["say"] and t in th["desk"]["tape"]["say"]
            if sid in words:
                assert words[sid] in th["desk"]["tape"]["say"], (sid, th["desk"]["tape"]["say"])
                assert f"{abs(d.weights[t]) * 100:.0f}% of the room" in th["desk"]["md"]["say"] or d.weights[t] == 0
        assert d.theses["AAPL"]["name"] == "Apple Inc." and d.theses["MSFT"]["name"] == "MSFT"


def test_house_strategy_is_the_original_rules():
    frames = fake.frames()
    info = {t: {"forwardPE": 10.0 + 4 * k, "revenueGrowth": 0.05 * k - 0.1, "shortName": t + " Corp"} for k, t in enumerate(TECH)}
    for n in (400, 520, 699):
        hist = {t: frames[t].iloc[:n].iloc[-S.LOOKBACK:] for t in TECH + ["SPY"]}
        m = {t: R.metrics(hist[t], hist["SPY"]) for t in TECH}
        theses = {t: R.thesis(t, m[t], info[t], R.trend_note(t, m[t], m), R.value_note(t, m[t], info[t], info), R.risk_note(t, m[t])) for t in TECH}
        d = S.get("house").decide(view_at(frames, n, info=info))
        assert d.weights == F.room_weights(theses, "momentum")
        assert all(d.theses[t]["stance"] == theses[t]["stance"] and d.theses[t]["score"] == theses[t]["score"] for t in TECH)
    assert S.get("house").decide(view_at(frames, 699, style="value", info=info), False).weights == F.room_weights(theses, "value")


# ---- the risk officer: every weight goes strategy -> the book's limits -> risk, and the talk is about what is left ----
def test_the_risk_line_on_the_board_states_the_limits_risk_really_uses():
    assert S.RISK_ON is True and S.book_rules() == [S.LIMITS_RULE, S.RISK_RULE]
    assert "20% a year" in S.RISK_RULE and "10% below its past-year peak" in S.RISK_RULE and (K.TARGET_VOL, K.BRAKES[0][0]) == (0.20, -0.10)
    assert S.RISK_RULE.startswith("Risk officer: targets are cut") and len(S.RISK_RULE) <= 110


def test_the_risk_officer_can_only_shrink_what_the_limits_let_through():
    frames, rules = rough(), set()
    for n in (420, 470, 519):
        for rid, cfg in R.ROOMS.items():
            v = view_at(frames, n, cfg["tickers"], cfg["style"])
            for s in every_variant():
                d, plain = s.decide(v, False, book=DOWN), s.decide(v, False, book=DOWN, risk=False)
                assert plain.risk is None and isinstance(d.risk, K.Review) and d.risk.before == plain.weights     # risk is handed the limited weights
                assert d.weights == d.risk.weights and set(d.weights) == set(cfg["tickers"])
                assert d.weights == K.review(plain.weights, v, **DOWN).weights                                    # and nothing is done to them after
                for t, w in d.weights.items():
                    b = plain.weights[t]
                    assert abs(w) <= abs(b) and w * b >= 0 and (w == 0) == (b == 0), (s.id, t, b, w)              # smaller, same side, zero stays zero
                assert max(abs(x) for x in d.weights.values()) <= F.MAX_NAME and sum(abs(x) for x in d.weights.values()) <= F.MAX_GROSS + 1e-9
                assert d.risk.drawdown == 85.0 / 100.0 - 1 and any(a["rule"] == "drawdown" for a in d.risk.actions) == any(plain.weights.values())
                rules |= {a["rule"] for a in d.risk.actions}
                calm = s.decide(v, False)                                                                         # no book: no drawdown to brake on
                assert calm.risk.drawdown is None and not any(a["rule"] == "drawdown" for a in calm.risk.actions)
    assert rules == {"volatility", "drawdown"}                                                                    # both rules really cut something here


def test_the_switch_and_the_flag_turn_the_risk_officer_off_and_nothing_else():
    v = view_at(rough(), 470)
    on = {s.id: s.decide(v, False, book=DOWN) for s in S.STRATEGIES.values()}
    assert all(d.risk is not None and d.weights != d.risk.before for d in on.values())                            # it cut every one of them
    S.RISK_ON = False
    try:
        assert S.book_rules() == [S.LIMITS_RULE] and all(s.rules()[-1] == S.LIMITS_RULE for s in S.STRATEGIES.values())
        for sid, s in S.STRATEGIES.items():
            off = s.decide(v, book=DOWN)
            assert off.risk is None and off.weights == on[sid].risk.before                                        # exactly the weights before risk
            assert all(th["weight"] == th["weight_before_risk"] == off.weights[t] for t, th in off.theses.items())
            assert "risk officer" not in json.dumps(off.theses) and "Before risk" not in json.dumps(off.theses)
            forced = s.decide(v, False, book=DOWN, risk=True)                                                     # the flag wins over the switch
            assert forced.weights == on[sid].weights and forced.risk == on[sid].risk
    finally:
        S.RISK_ON = True
    assert S.get("trend").decide(v, False, book=DOWN).weights == on["trend"].weights


def test_what_the_desks_say_matches_the_weight_after_risk():
    frames = rough()
    size = re.compile(r"([+-]?\d+(?:\.\d+)?)% of the room")
    for n in (420, 470):
        v = view_at(frames, n)
        for s in every_variant():
            d = s.decide(v, book=DOWN)
            assert any(d.risk.before[t] != d.weights[t] for t in TECH), s.id                                      # something was cut
            for t, th in d.theses.items():
                w, b, md = d.weights[t], d.risk.before[t], th["desk"]["md"]
                assert th["weight"] == w and th["weight_before_risk"] == b and th["strategy"] == s.id
                assert ["Target", f"{w * 100:+.1f}% of the room"] in md["rows"]
                cut = f"The strategy asked for {abs(b) * 100:.1f}% and the risk officer cut it to {abs(w) * 100:.1f}%."
                assert (md["say"].endswith(cut) and cut in md["lines"] and ["Before risk", f"{b * 100:+.1f}% of the room"] in md["rows"]) == (b != w)
                if b == w:
                    assert "risk officer" not in md["say"] and not any(r[0] == "Before risk" for r in md["rows"])
                if s.id != "house":                                                                               # the call is the weight the book trades
                    assert th["stance"] == ("LONG" if w > 0 else "SHORT" if w < 0 else "WATCH")
                    assert th["conviction"] == int(min(5, max(1, round(abs(w) / F.MAX_NAME * 5))))
                    assert (f"{th['stance']} {t} at {abs(w) * 100:.0f}% of the room." in md["say"]) == (w != 0)
                else:
                    assert (th["stance"] == "WATCH") == (b == 0) and (w > 0) == (th["stance"] == "LONG") and (w < 0) == (th["stance"] == "SHORT")
                for desk in ("tape", "book", "md"):                                                               # every size said anywhere is the final one,
                    said = [th["desk"][desk]["say"], *th["desk"][desk]["lines"]] + [f"{a}: {x}" for a, x in th["desk"][desk]["rows"]]
                    for line in said:                                                                             # or is labelled as before risk
                        for x in size.findall(line):
                            assert line.startswith("Before risk: ") or abs(float(x)) in (round(abs(w) * 100), round(abs(w) * 100, 1)), (s.id, t, line)
                        assert "holds 15%" not in line and "held at 15%" not in line and "is short 15%" not in line, (s.id, line)
    held = S.get("equal").decide(view_at(frames, 470), book=DOWN)
    assert held.weights["AAPL"] == 0.0507 and held.theses["AAPL"]["desk"]["md"]["lines"][0] == "AAPL: held at 5% like the other five"
    assert held.theses["AAPL"]["desk"]["md"]["say"].startswith("LONG AAPL at 5% of the room. Held at 5% like the other five.")


def test_no_hindsight_a_different_future_changes_nothing_the_risk_officer_did():
    frames = rough()
    day = frames["SPY"].index[469]
    v, later = view_at(frames, 470), view_at(fake.changed_after(frames, day), 470)
    as_json = lambda d: json.dumps([d.weights, d.theses, dataclasses.asdict(d.risk)], sort_keys=True)
    cut = 0
    for s in every_variant():
        for book in (None, DOWN, {"nav": 70.0, "peak": 100.0}):
            a, b = s.decide(v, book=book), s.decide(later, book=book)
            assert as_json(a) == as_json(b), s.id
            cut += a.weights != a.risk.before
    assert cut > 2 * len(every_variant())                          # and it was not idle while being watched
    seen, real = [], K.review                                       # the risk officer is handed the strategy's own view and nothing else
    K.review = lambda w, view, nav=None, peak=None: (seen.append((view, nav, peak)), real(w, view, nav, peak))[1]
    try:
        for s in every_variant():
            s.decide(v, book=DOWN)
    finally:
        K.review = real
    assert len(seen) == len(every_variant()) and all(view is v and (nav, peak) == (85.0, 100.0) for view, nav, peak in seen)
    assert all(f.index[-1] <= day for f in v.frames.values())


def test_a_target_that_is_not_a_number_is_refused_before_it_can_become_a_position():
    v = view_at(rough(), 470)
    for bad in (float("nan"), float("inf"), None, "lots"):
        class Broken(S.Strategy):
            def weights(self, view, bad=bad):
                return {"AAPL": 0.1, "MSFT": bad, "AMD": bad}
        for risk in (True, False):
            try:
                Broken().decide(v, False, risk=risk)
                assert False, "a target that is not a number must be refused"
            except S.Refused as e:
                assert isinstance(e, ValueError) and "AMD, MSFT" in str(e) and "does not trade" in str(e)
    assert F.apply_limits({"MSFT": float("nan")}) == {"MSFT": F.MAX_NAME}                # why: the limits alone would have made it a full position


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("ok", t.__name__)
    print(len(tests), "passed")
