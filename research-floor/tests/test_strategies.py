"""Strategy tests. No network: every price is made up in fake_prices.py.

  python -m pytest research-floor/tests/test_strategies.py     (or: python tests/test_strategies.py)
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fake_prices as fake  # noqa: E402
import fund as F  # noqa: E402
import research as R  # noqa: E402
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


def test_menu_has_the_default_and_at_least_three_more():
    assert S.DEFAULT == "house" and S.DEFAULT in S.STRATEGIES and len(S.STRATEGIES) >= 4
    assert [m["id"] for m in S.menu()] == list(S.STRATEGIES)
    for s in S.STRATEGIES.values():
        d = s.describe()
        assert json.loads(json.dumps(d)) == d and set(d) == {"id", "name", "summary", "rules"}
        assert d["name"] and len(d["name"]) <= 20 and d["summary"].endswith(".")
        assert 3 <= len(d["rules"]) <= 6 and all(isinstance(r, str) and 10 < len(r) <= 110 for r in d["rules"])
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


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("ok", t.__name__)
    print(len(tests), "passed")
