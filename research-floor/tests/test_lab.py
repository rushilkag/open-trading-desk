"""Idea lab tests. No network: every price is made up, and nothing is written outside a temporary folder.

  python -m pytest research-floor/tests/test_lab.py     (or: python tests/test_lab.py)
"""
import contextlib
import copy
import functools
import io
import json
import math
import os
import pickle
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import backtest as BT  # noqa: E402
import fake_prices as fake  # noqa: E402
import fund as F  # noqa: E402
import lab as L  # noqa: E402
import research as R  # noqa: E402
import strategies as S  # noqa: E402

TECH = R.ROOMS["tech"]["tickers"]
DRIFTS = dict(zip(TECH, [-0.002, -0.001, 0.0, 0.001, 0.002, 0.003]))        # AAPL falls fastest, AMD rises fastest
OLD_THESIS_KEYS = {"ticker", "name", "stance", "score", "conviction", "headline", "for", "against", "wrong_if", "risk", "price", "as_of",
                   "ret_3m", "notes", "market_cap"}


def idea(*terms, hold=2, short=False, rebalance="daily", market_filter=False):
    return {"terms": [{"feature": f, "weight": w} for f, w in terms], "hold": hold, "short": short, "rebalance": rebalance,
            "market_filter": market_filter}


WINNERS = idea(("ret_126d", 1.0), hold=1, short=True, rebalance="weekly")          # buy the 6-month winner, short the loser
LOSERS = idea(("ret_126d", -1.0), hold=1, short=True, rebalance="weekly")          # the same idea upside down
LIKE_MOMENTUM = idea(("ret_126d", 1.0), hold=2, rebalance="monthly")               # what 6-1 momentum already does, near enough


def view_at(frames, n, tickers=TECH, style="momentum", info=None):
    """What a strategy sees after the first n rows."""
    return S.make_view({t: f.iloc[:n] for t, f in frames.items()}, tickers, info, style)


def other_future(frames, day):
    """The same closes and volumes up to and including `day`, and different ones after it."""
    out = fake.changed_after(frames, day)
    for df in out.values():
        df.loc[df.index > pd.Timestamp(day), "Volume"] *= 3.0
    return out


def market(frames, drift):
    """An S&P 500 fund that moves `drift` a day with a small wiggle: steadily over its 200-day average, or steadily under it."""
    idx = frames["AAPL"].index
    steps = drift + 0.002 * np.where(np.arange(len(idx)) % 2, 1.0, -1.0)
    return pd.DataFrame({"Close": 100.0 * np.exp(np.cumsum(steps)), "Volume": 1e6}, index=idx)


def planted(noise, seed, days=700):
    """Prices where ranking on past returns really works: in every room the six stocks have six fixed daily drifts, plus noise."""
    rng, idx, out = np.random.default_rng(seed), pd.bdate_range("2010-01-04", periods=days), {}
    for k, t in enumerate(fake.TICKERS + ["SPY"]):
        steps = rng.normal(0.0003 if t == "SPY" else list(DRIFTS.values())[k % 6], 0.008 if t == "SPY" else noise, days)
        out[t] = pd.DataFrame({"Close": 50.0 * np.exp(np.cumsum(steps)), "Volume": 1e6 * (1 + rng.random(days))}, index=idx)
    return out


@functools.lru_cache(maxsize=None)
def world(noise=0.02, seed=11):
    """Made-up prices with the three periods moved onto them: (prices, FIT, CHECK, first holdout day, the built-in runs).

    These were noise 0.03 and seed 2 until the luck gate was put on the margin over holding the stocks. On those prices
    the planted idea beats holding them by 0.59 of a Sharpe ratio over these fourteen months, which luck alone could
    do, so it is rightly killed there. This is a world where the planted edge is large enough to be told from luck
    with two ideas tried, and still not with a million."""
    frames = planted(noise, seed)
    day = lambda i: str(frames["SPY"].index[i].date())
    fit, check = (day(300), day(479)), (day(480), day(599))
    return frames, fit, check, day(600), L.built_in_runs(frames, check)


DONE: dict = {}


def trial(spec, n_trials, noise=0.02, seed=11):
    """One idea tested on the made-up world. Kept, so tests that look at the same trial do not run it again."""
    key = (json.dumps(spec, sort_keys=True), n_trials, noise, seed)
    if key not in DONE:
        frames, fit, check, _, built_in = world(noise, seed)
        DONE[key] = L.evaluate(spec, frames, n_trials, "Tester", fit, check, built_in)
    return copy.deepcopy(DONE[key])


def refused(fn, *args):
    """The plain message a call was refused with. Fails if it was not refused."""
    try:
        fn(*args)
    except ValueError as e:
        assert str(e) and len(str(e)) < 400 and "Traceback" not in str(e)
        return str(e)
    assert False, f"{args!r:.200} must be refused"


# ---- the grammar ----------------------------------------------------------------------------------------
def test_validation_gives_one_canonical_form():
    messy = {"market_filter": False, "rebalance": "weekly", "short": True, "hold": 2,
             "terms": [{"weight": 0.6, "feature": "vs_ma50"}, {"feature": "ret_5d", "weight": -1}, {"feature": "rsi_14", "weight": 0.1}]}
    clean = L.validate(messy)
    assert clean == {"terms": [{"feature": "ret_5d", "weight": -1.0}, {"feature": "vs_ma50", "weight": 0.5}], "hold": 2, "short": True,
                     "rebalance": "weekly", "market_filter": False}                    # sorted, rounded to quarters, the 0.1 dropped
    assert list(clean) == list(L.KEYS) and L.validate(clean) == clean and json.loads(json.dumps(clean)) == clean
    assert messy["terms"][0]["weight"] == 0.6                                           # the caller's dict is left alone
    quarter = lambda w: L.validate(idea(("ret_5d", w), ("ret_21d", 1)))["terms"][1]["weight"]
    assert [quarter(w) for w in (0.125, -0.125, 0.37, -0.88, 1, -1.0)] == [0.25, -0.25, 0.25, -1.0, 1.0, -1.0]
    assert all(isinstance(t["weight"], float) for t in L.validate(idea(("ret_5d", 1), ("ret_21d", -1)))["terms"])
    for name in L.FEATURES:
        assert L.validate(idea((name, 1.0)))["terms"] == [{"feature": name, "weight": 1.0}]


def test_validation_rejects_anything_outside_the_grammar():
    good = idea(("ret_63d", 1.0))
    term = {"feature": "ret_5d", "weight": 1.0}
    extra_key, unknown_feature = {**good, "leverage": 5}, {**good, "terms": [{"feature": "price_tomorrow", "weight": 1}]}
    junk = [None, [], "buy everything", 3, {}, extra_key, unknown_feature, {k: v for k, v in good.items() if k != "hold"},
            {**good, "terms": []}, {**good, "terms": "ret_5d"}, {**good, "terms": {"feature": "ret_5d", "weight": 1}},
            {**good, "terms": [term] * 4}, {**good, "terms": [term] * 100_000}, {**good, "terms": [term, term]},
            {**good, "terms": ["ret_5d"]}, {**good, "terms": [{**term, "lookback": 9}]}, {**good, "terms": [{"feature": "ret_5d"}]},
            {**good, "terms": [{"feature": ["ret_5d"], "weight": 1}]},
            {**good, "terms": [{"feature": "x" * 100_000, "weight": 1}]},
            {**good, "terms": [{"feature": "ret_5d", "weight": "1"}]}, {**good, "terms": [{"feature": "ret_5d", "weight": True}]},
            {**good, "terms": [{"feature": "ret_5d", "weight": float("nan")}]}, {**good, "terms": [{"feature": "ret_5d", "weight": float("inf")}]},
            {**good, "terms": [{"feature": "ret_5d", "weight": 1.5}]}, {**good, "terms": [{"feature": "ret_5d", "weight": 0.05}]},
            {**good, "terms": [{"feature": "ret_5d", "weight": 10**400}]}, {**good, "terms": [{"feature": "ret_5d", "weight": -10**400}]},
            {**good, "hold": 10**400},
            {**good, "hold": 0}, {**good, "hold": 4}, {**good, "hold": "2"}, {**good, "hold": 2.0}, {**good, "hold": True},
            {**good, "short": "yes"}, {**good, "short": 1}, {**good, "market_filter": None},
            {**good, "rebalance": "hourly"}, {**good, "rebalance": None}, {**good, "rebalance": ["daily"]}, {**good, "x" * 100_000: 1}]
    for bad in junk:
        refused(L.validate, bad)
        refused(L.spec_id, bad)
        refused(L.describe, bad)
        refused(L.SpecStrategy, bad)
    assert "price_tomorrow" in refused(L.validate, unknown_feature) and "leverage" in refused(L.validate, extra_key)     # it says what was wrong
    assert "from -1 to 1" in refused(L.validate, {**good, "terms": [{"feature": "ret_5d", "weight": 10**400}]})          # too big for a float: refused, not a crash


def test_spec_text_that_cannot_be_read_is_refused_in_plain_words():
    assert L.parse_spec(json.dumps(WINNERS)) == L.validate(WINNERS)
    huge = json.dumps(idea(("ret_5d", 1.0))).replace("1.0", "1" + "0" * 400)            # JSON allows a 401-digit whole number
    assert "1" + "0" * 400 in huge and "from -1 to 1" in refused(L.parse_spec, huge)
    assert "nested too deeply" in refused(L.parse_spec, "[" * 100_000)
    assert "not JSON" in refused(L.parse_spec, "buy everything") and "not JSON" in refused(L.parse_spec, "")
    for text in ("1e999", "NaN", "null", "[]", '"ret_5d"', "1" + "0" * 5000, '{"hold": 9}'):
        refused(L.parse_spec, text)


def test_the_same_idea_always_gets_the_same_id():
    a = idea(("ret_126d", 1.0), ("vol_20d", -0.5), hold=2, short=True, rebalance="monthly", market_filter=True)
    same = [{k: a[k] for k in reversed(list(a))}, {**a, "terms": a["terms"][::-1]},
            {**a, "terms": [{"weight": 1, "feature": "ret_126d"}, {"weight": -0.45, "feature": "vol_20d"}]},
            {**a, "terms": a["terms"] + [{"feature": "rsi_14", "weight": 0.0}]}, L.validate(a), json.loads(json.dumps(a))]
    assert re.fullmatch(r"lab-[0-9a-f]{8}", L.spec_id(a)) and all(L.spec_id(x) == L.spec_id(a) for x in same)
    different = [{**a, "hold": 3}, {**a, "short": False}, {**a, "rebalance": "weekly"}, {**a, "market_filter": False},
                 {**a, "terms": a["terms"][:1]}, {**a, "terms": [a["terms"][0], {"feature": "vol_60d", "weight": -0.5}]},
                 {**a, "terms": [a["terms"][0], {"feature": "vol_20d", "weight": 0.5}]}]
    assert len({L.spec_id(x) for x in different + [a]}) == len(different) + 1
    assert L.spec_id(WINNERS) == "lab-2d8c6d87"                    # ids are in saved files: this must never change
    assert L.SpecStrategy(a).id == L.spec_id(a) and L.SpecStrategy(a).spec == L.validate(a)


def scaled(spec, by):
    return {**spec, "terms": [{**term, "weight": term["weight"] * by} for term in spec["terms"]]}


def test_the_same_score_with_every_weight_scaled_is_a_repeat_and_is_not_counted():
    one = idea(("ret_126d", 1.0), hold=3, rebalance="monthly")
    two = idea(("ret_126d", 1.0), ("vol_20d", -0.5), hold=2, short=True, rebalance="weekly", market_filter=True)
    three = idea(("ret_21d", 0.75), ("rsi_14", -0.75), ("volume_surge_20d", 0.75), short=True)
    frames = fake.frames()
    for spec, sizes in ((one, (0.75, 0.5, 0.25)), (two, (0.5,)), (three, (1 / 3, 2 / 3, 4 / 3))):
        for by in sizes:
            twin = scaled(spec, by)
            assert L.spec_id(twin) != L.spec_id(spec) and L.ranking_key(twin) == L.ranking_key(spec)     # another id, the same idea
            for n in range(420, 700, 40):                               # and it is the same idea: the same holdings on every day looked at
                v = view_at({**frames, "SPY": market(frames, 0.001)}, n)
                assert L.SpecStrategy(twin).decide(v, False).weights == L.SpecStrategy(spec).decide(v, False).weights
    different = [scaled(one, -1), {**one, "hold": 2}, {**one, "short": True}, {**one, "rebalance": "weekly"}, {**one, "market_filter": True},
                 idea(("ret_63d", 1.0), hold=3, rebalance="monthly"), idea(("ret_126d", 1.0), ("vol_20d", -0.25), hold=3, rebalance="monthly"),
                 scaled(two, -1), {**two, "terms": [two["terms"][0], {"feature": "vol_20d", "weight": -1.0}]},
                 {**two, "terms": [two["terms"][0], {"feature": "vol_20d", "weight": 0.5}]}]
    assert len({L.ranking_key(x) for x in different + [one, two]}) == len(different) + 2                # anything else is a different idea
    assert L.ranking_key(one) == L.ranking_key({**scaled(one, 0.3), "terms": scaled(one, 0.3)["terms"] + [{"feature": "rsi_14", "weight": 0.1}]})
    refused(L.ranking_key, {**one, "hold": 9})
    state = L.load(Path(tempfile.mkdtemp()) / "none.json")
    made = lambda spec, verdict="survived": {"id": L.spec_id(spec), "spec": L.validate(spec), "verdict": verdict}
    L.add_trial(state, made(one))
    assert L.tested_as(state, one) == L.tested_as(state, scaled(one, 0.5)) == L.spec_id(one) and L.tested_as(state, two) is None
    for by in (0.75, 0.5, 0.25):
        said = refused(L.add_trial, state, made(scaled(one, by)))
        assert L.spec_id(one) in said and "ranks every stock the same way" in said and "already tested" in said
    assert L.count(state) == 1 and state["survivors"] == [L.spec_id(one)]                              # not counted, and not a second survivor
    L.add_trial(state, made(scaled(two, 0.5), "killed"))                # the smaller writing of an idea can come first
    assert L.spec_id(scaled(two, 0.5)) in refused(L.add_trial, state, made(two)) and L.tested_as(state, two) == L.spec_id(scaled(two, 0.5))
    for other in different:                                             # a different idea is still let in
        L.add_trial(state, made(other, "killed"))
    assert L.count(state) == 2 + len(different)
    L.add_trial(state, {"id": "lab-0ld0ld00", "verdict": "killed"})     # a thin old record with no spec: only its id can be matched
    L.add_trial(state, {"id": "lab-0ld0ld01", "spec": {"hold": 9}, "verdict": "killed"})
    assert "already tested" in refused(L.add_trial, state, {"id": "lab-0ld0ld00"})
    walk = L.load(Path(tempfile.mkdtemp()) / "none.json")               # the lab's own walk never proposes a scaled repeat either
    assert L.generate(2) == idea(("rsi_14", 1.0), hold=1)
    L.add_trial(walk, made(scaled(L.generate(2), 0.5), "killed"))       # someone already proposed number 2 at half the size
    assert L.next_idea(walk) == L.generate(1)
    L.add_trial(walk, made(L.generate(1), "killed"))
    assert L.next_idea(walk) == L.generate(3) and L.count(walk) == 2
    keys = [L.ranking_key(L.generate(n)) for n in range(400)]           # two different ideas of the walk are never one ranking
    assert len(set(keys)) == len({L.spec_id(L.generate(n)) for n in range(400)})


def fits(schema, x):
    """A small JSON Schema check: just the parts SPEC_SCHEMA uses."""
    kind = {"object": dict, "array": list, "string": str, "boolean": bool, "integer": int, "number": (int, float)}[schema["type"]]
    if not isinstance(x, kind) or (isinstance(x, bool) and schema["type"] != "boolean") or ("enum" in schema and x not in schema["enum"]):
        return False
    if schema["type"] == "array":
        return schema["minItems"] <= len(x) <= schema["maxItems"] and all(fits(schema["items"], i) for i in x)
    if schema["type"] == "object":
        return set(schema["required"]) <= set(x) <= set(schema["properties"]) and all(fits(schema["properties"][k], v) for k, v in x.items())
    return True


def test_the_schema_describes_the_grammar_and_nothing_wider():
    sch = L.SPEC_SCHEMA
    assert json.loads(json.dumps(sch)) == sch and sch["type"] == "object" and sch["additionalProperties"] is False
    assert sch["required"] == list(L.KEYS) == list(sch["properties"])
    terms = sch["properties"]["terms"]
    assert (terms["minItems"], terms["maxItems"]) == (1, 3) and terms["items"]["additionalProperties"] is False
    assert terms["items"]["properties"]["feature"]["enum"] == list(L.FEATURES) == [
        "ret_5d", "ret_21d", "ret_63d", "ret_126d", "ret_252d_skip_21d", "vs_ma50", "vs_ma200", "vol_20d", "vol_60d", "off_high_252d",
        "rsi_14", "volume_surge_20d"]
    assert terms["items"]["properties"]["weight"]["enum"] == [-1.0, -0.75, -0.5, -0.25, 0.25, 0.5, 0.75, 1.0]
    assert sch["properties"]["hold"]["enum"] == [1, 2, 3] and sch["properties"]["rebalance"]["enum"] == ["daily", "weekly", "monthly"]
    assert all(name in terms["items"]["properties"]["feature"]["description"] for name in L.FEATURES)      # a proposer is told what each one is
    for n in range(200):                                               # everything the grammar makes fits the schema
        assert fits(sch, L.generate(n))
    for bad in ({**WINNERS, "hold": 4}, {**WINNERS, "extra": 1}, {**WINNERS, "terms": []}, {**WINNERS, "terms": [{"feature": "pe", "weight": 1.0}]}):
        assert not fits(sch, bad)
        refused(L.validate, bad)                                       # and what the schema refuses, validate refuses too


# ---- the features and the strategy ------------------------------------------------------------------------
def test_features_give_the_known_answer_on_steady_prices():
    frames = fake.steady(DRIFTS)
    for t, d in DRIFTS.items():
        c, v = frames[t]["Close"].to_numpy(), frames[t]["Volume"].to_numpy()
        f = lambda name: L.FEATURES[name].fn(c, v)
        for name, days in (("ret_5d", 5), ("ret_21d", 21), ("ret_63d", 63), ("ret_126d", 126), ("ret_252d_skip_21d", 231)):
            assert abs(f(name) - ((1 + d) ** days - 1)) < 1e-9, name
        for name, n in (("vs_ma50", 50), ("vs_ma200", 200)):
            assert abs(f(name) - (c[-1] / c[-n:].mean() - 1)) < 1e-12 and (f(name) > 0) == (d > 0)
        assert abs(f("off_high_252d") - min(0.0, (1 + d) ** 251 - 1)) < 1e-9             # a riser is at its high, a faller is 251 days below it
        assert abs(f("vol_20d")) < 1e-9 and abs(f("vol_60d")) < 1e-9 and abs(f("volume_surge_20d")) < 1e-12      # the same move every day
        assert (f("rsi_14") > 99) == (d > 0) and 0 <= f("rsi_14") <= 100 and (d >= 0 or f("rsi_14") < 1)
        assert all(L.FEATURES[name].fn(c[:30], v[:30]) is None for name in L.FEATURES if name not in ("ret_5d", "ret_21d", "vol_20d"))
    wild = fake.frames()["NVDA"]
    c, v = wild["Close"].to_numpy(), wild["Volume"].to_numpy()
    assert abs(L.FEATURES["rsi_14"].fn(c, v) - R.rsi(wild["Close"].iloc[-L.RSI_ROWS - 1:])) < 1e-9                # the floor's own RSI
    assert abs(L.FEATURES["vol_20d"].fn(c, v) - wild["Close"].pct_change().iloc[-20:].std() * np.sqrt(252)) < 1e-12
    assert abs(L.FEATURES["volume_surge_20d"].fn(c, v) - (v[-20:].mean() / v[-60:].mean() - 1)) < 1e-12
    z = L.zscores({"a": 1.0, "b": 2.0, "c": 6.0})
    assert abs(sum(z.values())) < 1e-12 and abs(np.std(list(z.values())) - 1) < 1e-12 and z["a"] < z["b"] < z["c"]
    assert L.zscores({"a": 3.0, "b": 3.0}) == {"a": 0.0, "b": 0.0} and L.zscores({}) == {}


def test_an_idea_buys_and_shorts_the_known_stocks_on_steady_prices():
    v = view_at(fake.steady(DRIFTS), 420)
    w = lambda spec: L.SpecStrategy(spec).decide(v, False).weights
    flat = {t: 0 for t in TECH}
    for how in L.REBALANCE:
        assert w(idea(("ret_126d", 1.0), rebalance=how)) == {**flat, "META": 0.18, "AMD": 0.18}
        assert w(idea(("ret_126d", -0.25), rebalance=how)) == {**flat, "AAPL": 0.18, "MSFT": 0.18}
        assert w(idea(("ret_126d", 1.0), short=True, rebalance=how)) == {**flat, "META": 0.18, "AMD": 0.18, "AAPL": -0.18, "MSFT": -0.18}
        assert w(idea(("ret_126d", 1.0), hold=1, short=True, rebalance=how)) == {**flat, "AMD": 0.18, "AAPL": -0.18}
        assert w(idea(("vs_ma200", 1.0), ("ret_5d", 0.5), hold=3, short=True, rebalance=how)) == {
            "AAPL": -0.15, "MSFT": -0.15, "NVDA": -0.15, "GOOGL": 0.15, "META": 0.15, "AMD": 0.15}     # six at 18% is over the 90% limit
        assert w(idea(("vol_20d", 1.0), rebalance=how)) == flat          # nothing tells the stocks apart, so nothing is held
    three = view_at(fake.steady(DRIFTS), 420, TECH[:3])                 # a room with only three stocks to rank
    assert L.SpecStrategy(idea(("ret_126d", 1.0), hold=2, short=True)).decide(three, False).weights == {"AAPL": -0.18, "MSFT": 0, "NVDA": 0.18}


def test_an_idea_that_only_buys_takes_its_full_number_from_a_room_short_of_stocks():
    frames = fake.steady(DRIFTS)
    frames["META"] = frames["META"].iloc[-100:]                        # listed 100 days ago, as META was for most of 2006-2014: five left to rank
    five = view_at(frames, 420)
    buys = L.SpecStrategy(idea(("ret_126d", 1.0), hold=3))
    d = buys.decide(five)
    assert d.weights == {"AAPL": 0, "MSFT": 0, "NVDA": 0.18, "GOOGL": 0.18, "AMD": 0.18}                 # three, as its rule says. Not two
    assert "Buy the 3 highest-scoring stocks at 18% of the room each." in buys.rules()[2]
    third = d.theses["NVDA"]
    assert third["stance"] == "LONG" and third["wrong_if"] == "it drops out of the top 3 at the next daily ranking"
    assert any("rank 3 of 5. The top 3 are bought" in line for line in third["desk"]["tape"]["lines"])
    assert d.theses["MSFT"]["stance"] == "WATCH" and d.theses["MSFT"]["wrong_if"] == "it reaches the top 3 at the next daily ranking"
    both = L.SpecStrategy(idea(("ret_126d", 1.0), hold=3, short=True))  # with shorts there are only enough for two each way, and the desk says so
    d = both.decide(five)
    assert d.weights == {"AAPL": -0.18, "MSFT": -0.18, "NVDA": 0, "GOOGL": 0.18, "AMD": 0.18}
    middle, top = d.theses["NVDA"], d.theses["AMD"]
    assert middle["stance"] == "WATCH" and middle["wrong_if"] == "it reaches the top 2 or the bottom 2 at the next daily ranking"
    assert any("The top 2 are bought and the bottom 2 shorted. The idea asks for 3, but only 5 can be ranked" in line for line in middle["desk"]["tape"]["lines"])
    assert top["wrong_if"] == "it drops out of the top 2 at the next daily ranking" and d.theses["AAPL"]["wrong_if"].startswith("it climbs out of the bottom 2")
    steady = fake.steady(DRIFTS)
    for tickers, hold, short, held in ((TECH[:3], 2, False, {"MSFT": 0.18, "NVDA": 0.18}), (TECH[:2], 2, False, {"AAPL": 0.18, "MSFT": 0.18}),
                                       (TECH[:3], 3, False, {"AAPL": 0.18, "MSFT": 0.18, "NVDA": 0.18}), (TECH[:2], 1, False, {"MSFT": 0.18}),
                                       (TECH[:3], 3, True, {"AAPL": -0.18, "NVDA": 0.18}), (TECH[:2], 2, True, {"AAPL": -0.18, "MSFT": 0.18}),
                                       (TECH[:1], 1, False, {}), (TECH[:1], 2, True, {})):               # one stock alone cannot be ranked
        s, v = L.SpecStrategy(idea(("ret_126d", 1.0), hold=hold, short=short)), view_at(steady, 420, tickers)
        d = s.decide(v)
        assert {t: x for t, x in d.weights.items() if x} == held, (tickers, hold, short)
        n = s.each_end(s.signals(v))
        assert n == sum(1 for x in held.values() if x > 0) and n <= hold
        for t, th in d.theses.items():                                  # the desk names the number really taken, whatever the room
            said = " ".join(th["desk"]["tape"]["lines"])
            assert (f"The top {n} are bought" in said) == (n > 0) and ("Nothing tells the stocks apart, so the room holds nothing" in said) == (n == 0)
            assert th["stance"] == ("LONG" if d.weights[t] > 0 else "SHORT" if d.weights[t] < 0 else "WATCH")
            assert f"top {n} " in th["wrong_if"] or f"bottom {n} " in th["wrong_if"] or (n == 0 and "holds nothing" in th["wrong_if"])
    same = L.SpecStrategy(idea(("vol_20d", 1.0), hold=2)).decide(view_at(steady, 420))                  # six stocks and nothing to tell them apart
    assert not any(same.weights.values()) and all("holds nothing" in th["wrong_if"] and "The top" not in " ".join(th["desk"]["tape"]["lines"])
                                                  for th in same.theses.values())


def test_the_market_filter_uses_the_200_day_average_and_no_shorter_one():
    assert L.MARKET_WINDOW == 200
    frames = fake.frames()
    idx = frames["SPY"].index
    path = lambda old, low, now: pd.DataFrame({"Close": np.concatenate([np.full(len(idx) - 150, old), np.linspace(low, now, 150)]), "Volume": 1e6}, index=idx)
    for spy, held in ((path(100.0, 50.0, 60.0), False),               # climbing back from a fall: over its 100-day average, still under its 200-day one
                      (path(50.0, 100.0, 90.0), True)):                # slipping after a jump: under its 100-day average, still over its 200-day one
        c = spy["Close"].to_numpy()
        assert (c[-1] > c[-100:].mean()) != held and (c[-1] > c[-200:].mean()) == held and (c[-1] > c[-50:].mean()) != held
        v = view_at({**frames, "SPY": spy}, len(idx))
        for how in L.REBALANCE:
            s = L.SpecStrategy(idea(("ret_126d", 1.0), rebalance=how, market_filter=True))
            if how != "daily":                                          # the same holds at the close the ranking was taken at
                k = L.scoring_row(idx, v.date, how)
                assert (c[k] > c[k - 99:k + 1].mean()) != held and (c[k] > c[k - 199:k + 1].mean()) == held
            assert any(s.decide(v, False).weights.values()) == held and s.table(v)["market_open"] == held, how


def test_the_market_filter_holds_nothing_while_spy_is_under_its_average():
    frames = fake.frames()
    flat = view_at(fake.steady(DRIFTS), 420)                           # steady()'s SPY never moves: level with its average is not under it
    assert any(L.SpecStrategy(idea(("ret_126d", 1.0), market_filter=True)).decide(flat, False).weights.values())
    for how in L.REBALANCE:
        on, off = idea(("ret_126d", 1.0), rebalance=how, market_filter=True), idea(("ret_126d", 1.0), rebalance=how)
        for drift, held in ((0.001, True), (-0.001, False)):
            v = view_at({**frames, "SPY": market(frames, drift)}, 600)
            d = L.SpecStrategy(on).decide(v)
            assert any(d.weights.values()) == held and any(L.SpecStrategy(off).decide(v, False).weights.values())
            assert L.SpecStrategy(on).signals(v) == L.SpecStrategy(off).signals(v)      # the filter changes the trade, not the scores
            for t, th in d.theses.items():
                assert th["stance"] == ("WATCH" if not d.weights[t] else "LONG")
                assert ("SPY is under its" in th["desk"]["tape"]["say"]) == (not held) == ("SPY closes back over" in th["wrong_if"])


def test_a_lab_idea_stays_inside_the_limits():
    frames = fake.frames()
    for n in range(300, 700, 57):
        for rid, cfg in R.ROOMS.items():
            v = view_at(frames, n, cfg["tickers"], cfg["style"])
            for k in range(40):
                spec = L.generate(k)
                w = L.SpecStrategy(spec).decide(v, False).weights
                assert set(w) == set(cfg["tickers"]) and max(abs(x) for x in w.values()) <= F.MAX_NAME
                assert sum(abs(x) for x in w.values()) <= F.MAX_GROSS + 1e-9
                assert sum(1 for x in w.values() if x > 0) in (0, spec["hold"]) and sum(1 for x in w.values() if x < 0) in (0, spec["hold"] * spec["short"])


def test_no_hindsight_a_different_future_changes_nothing_a_lab_idea_did_before_it():
    frames = fake.frames(days=520)
    frames["SPY"] = market(frames, 0.001)                              # a rising market, so the ideas with the market filter trade too
    idx = frames["SPY"].index
    start, cut = str(idx[300].date()), idx[420]
    other = other_future(frames, cut)                                  # the same closes and volume up to the cut, different ones after it
    assert other["AAPL"]["Close"].iloc[-1] != frames["AAPL"]["Close"].iloc[-1] and other["AAPL"]["Volume"].iloc[-1] != frames["AAPL"]["Volume"].iloc[-1]
    assert all(other[t].loc[:cut].equals(frames[t].loc[:cut]) for t in frames)
    ideas = [idea(("ret_5d", 1.0), ("volume_surge_20d", 0.5), short=True), idea(("ret_21d", -1.0), hold=3, rebalance="weekly", market_filter=True),
             idea(("ret_126d", 1.0), ("vol_20d", -0.5), hold=1, short=True, rebalance="monthly"),
             idea(("rsi_14", -1.0), ("volume_surge_20d", 1.0), rebalance="monthly", market_filter=True)] + [L.generate(k) for k in range(12)]
    strats = [L.SpecStrategy(spec) for spec in ideas]
    assert {s.spec["rebalance"] for s in strats} == set(L.REBALANCE) and {t for s in strats for t, _ in s.terms} >= {"volume_surge_20d", "rsi_14", "vs_ma200"}
    for lag in (0, 1):
        a = BT.simulate(strats, TECH, "momentum", frames, start, keep=True, lag=lag)
        b = BT.simulate(strats, TECH, "momentum", other, start, keep=True, lag=lag)
        for x, y in zip(a, b):
            upto = lambda rows: [r for r in rows if r[0] <= cut]
            assert x.trades > 0 and upto(x.fills) == upto(y.fills), x.strategy.spec     # same trades, sizes and prices up to the cut
            assert upto(x.targets) == upto(y.targets), x.strategy.spec                  # same holdings asked for on every day up to the cut
            assert x.series()[:cut].equals(y.series()[:cut]), x.strategy.spec           # same value up to the cut
            assert not x.series().equals(y.series()) and x.targets != y.targets         # and a different value and different holdings after it


def test_a_daily_idea_is_scored_on_the_latest_close_in_its_view():
    frames = fake.frames()
    for n in (500, 617, 700):
        v, day = view_at(frames, n), frames["SPY"].index[n - 1]
        for spec in (idea(("ret_5d", 1.0), hold=1), idea(("vs_ma50", 1.0), ("ret_21d", 0.5), hold=1, short=True)):
            s = L.SpecStrategy(spec)
            before, top = s.decide(v, False).weights, max(s.signals(v), key=s.signals(v).get)
            assert s.table(v)["scored_at"] == str(day.date()) == str(v.date.date()) and before[top] > 0
            fell = {t: f.iloc[:n].copy() for t, f in frames.items()}
            fell[top].iloc[-1, fell[top].columns.get_loc("Close")] *= 0.5              # only the very last close is different: the leader halves
            after = s.decide(view_at(fell, n), False).weights
            assert after != before and after[top] <= 0                  # the idea saw it at once, so it was not using an older close


def test_weekly_and_monthly_ideas_only_change_on_the_right_days():
    frames = fake.frames()
    frames["SPY"] = market(frames, 0.001)                              # a rising market, so the market filter lets ideas trade
    idx = frames["SPY"].index
    starts = {"weekly": [i for i in range(450, 690) if idx[i].weekday() < idx[i - 1].weekday()],          # the first close of each week
              "monthly": [i for i in range(450, 690) if idx[i].month != idx[i - 1].month]}                # and of each month
    for how, first in starts.items():
        for spec in (idea(("ret_21d", 1.0), ("volume_surge_20d", 0.5), short=True, rebalance=how),
                     idea(("rsi_14", -1.0), hold=1, rebalance=how, market_filter=True)):
            s, n, nxt = L.SpecStrategy(spec), first[2], first[3]
            w = lambda fr, i: s.decide(view_at(fr, i + 1), False).weights          # the decision made at close number i
            base = w(frames, n)
            crash = other_future(frames, idx[n - 1])                   # everything after the scoring close is different,
            crash["SPY"].loc[crash["SPY"].index > idx[n - 1], "Close"] *= 0.3              # and the market falls far under its average
            assert any(base.values())
            for i in range(n, nxt):                                     # every close of that week or month: the same holdings
                assert w(frames, i) == base and w(crash, i) == base, (how, i)
                assert s.table(view_at(frames, i + 1))["scored_at"] == str(idx[n - 1].date())
            assert len({json.dumps(w(frames, i)) for i in first}) > 3   # and they do change from one week or month to the next
            if spec["market_filter"]:
                assert not any(w(crash, nxt).values())                  # the crash is seen at the next ranking, not before
    daily = L.SpecStrategy(idea(("ret_5d", 1.0), short=True))
    n = starts["weekly"][2]
    assert len({json.dumps(daily.decide(view_at(frames, i + 1), False).weights) for i in range(n, n + 5)}) > 1          # a daily idea is free to


def test_a_stock_a_lab_idea_cannot_score_is_left_alone():
    frames = fake.frames()
    frames["META"] = frames["META"].iloc[-100:]                        # listed 100 days ago
    v = view_at(frames, 700)
    for k in range(20):
        d = L.SpecStrategy(L.generate(k)).decide(v)
        assert "META" not in d.weights and "META" not in d.theses and set(d.theses) == set(v.tickers)
    frames = fake.frames()
    frames["AAPL"] = frames["AAPL"].assign(Volume=float("nan"))        # prices but no volume figures
    v = view_at(frames, 700)
    for how in L.REBALANCE:
        s = L.SpecStrategy(idea(("volume_surge_20d", 1.0), ("ret_21d", 0.5), hold=3, short=True, rebalance=how))
        d = s.decide(v)
        assert "AAPL" not in s.signals(v) and d.weights["AAPL"] == 0 and "cannot be scored" in d.theses["AAPL"]["desk"]["tape"]["say"]
        assert sorted(abs(x) for x in d.weights.values()) == [0, 0, 0.18, 0.18, 0.18, 0.18]             # five left to rank: two each way
        assert L.SpecStrategy(idea(("ret_21d", 1.0), rebalance=how)).signals(v).keys() == set(TECH)     # an idea without volume still scores it


def test_what_the_desks_say_about_a_lab_idea_matches_the_trade():
    frames = fake.frames()
    v = view_at(frames, 650, info={"AAPL": {"shortName": "Apple Inc.", "forwardPE": 28.0, "marketCap": 3e12}})
    for spec in (idea(("ret_63d", 1.0), ("vol_60d", -0.5)), idea(("off_high_252d", -1.0), hold=1, short=True, rebalance="weekly"),
                 idea(("rsi_14", 1.0), ("volume_surge_20d", 0.25), ("vs_ma50", -0.75), hold=3, short=True, rebalance="monthly")):
        s = L.SpecStrategy(spec)
        d, sig, tab = s.decide(v), s.signals(v), s.table(v)
        ranked = sorted(sig, key=sig.get, reverse=True)
        assert set(d.theses) == set(TECH) == set(sig) and json.loads(json.dumps(d.theses))
        assert {t for t, x in d.weights.items() if x > 0} == set(ranked[:spec["hold"]])                 # the score sets the trade
        assert {t for t, x in d.weights.items() if x < 0} == (set(ranked[-spec["hold"]:]) if spec["short"] else set())
        for t, th in d.theses.items():
            assert OLD_THESIS_KEYS <= set(th) and set(th["notes"]) == {"trend", "value", "risk"}
            assert th["weight"] == d.weights[t] and th["strategy"] == s.id == L.spec_id(spec)
            assert th["stance"] == ("LONG" if d.weights[t] > 0 else "SHORT" if d.weights[t] < 0 else "WATCH") and 1 <= th["conviction"] <= 5
            for desk in ("tape", "book", "md"):
                assert th["desk"][desk]["say"] and th["desk"][desk]["lines"] and all(len(r) == 2 for r in th["desk"][desk]["rows"])
            assert t in th["desk"]["md"]["say"] and t in th["desk"]["tape"]["say"]
            assert f"scores {sig[t]:+.2f}" in th["desk"]["tape"]["say"] and ["Idea score", f"{sig[t]:+.2f}"] in th["desk"]["tape"]["rows"]
            assert ["Rank in room", f"{ranked.index(t) + 1} of 6"] in th["desk"]["tape"]["rows"]
            assert f"{abs(d.weights[t]) * 100:.0f}% of the room" in th["desk"]["md"]["say"] or d.weights[t] == 0
            assert th["score"] * sig[t] >= 0 and -1 <= th["score"] <= 1
            parts = [term["weight"] * tab["z"][term["feature"]][t] for term in s.spec["terms"]]
            assert abs(sum(parts) - sig[t]) < 1e-12                                                     # the parts shown add up to the score
            for term in s.spec["terms"]:                                                                # and every part is on the screen
                label = L.FEATURES[term["feature"]].label
                assert any(label in line and f"{tab['z'][term['feature']][t]:+.2f}" in line for line in th["desk"]["tape"]["lines"])
                assert any(row[0] == label for row in th["desk"]["tape"]["rows"])
        assert d.theses["AAPL"]["name"] == "Apple Inc." and d.theses["MSFT"]["name"] == "MSFT"


def test_a_lab_idea_describes_itself_like_a_built_in_strategy():
    for n in range(300):
        spec = L.generate(n)
        s = L.SpecStrategy(spec)
        d = s.describe()
        assert json.loads(json.dumps(d)) == d and set(d) == {"id", "name", "summary", "rules"}
        assert (d["name"], d["summary"], d["rules"]) == L.describe(spec) and d["id"] == L.spec_id(spec)
        assert d["name"] and len(d["name"]) <= 20 and d["summary"].endswith(".")
        assert 5 <= len(d["rules"]) <= 7 and all(isinstance(r, str) and 10 < len(r) <= 110 for r in d["rules"])
        assert d["rules"][-2:] == [S.LIMITS_RULE, S.RISK_RULE] and all(L.FEATURES[t["feature"]].label in d["rules"][1] for t in spec["terms"])
        assert ("SPY" in d["summary"]) == spec["market_filter"] == any("SPY" in r for r in d["rules"])
        assert ("short" in d["summary"]) == spec["short"]
        assert s.settings == {} and s.grid == [] and s.s == {} and not s.uses_company_figures
        assert set(s.activity) == {"tape", "book", "md", "board"} and isinstance(s, S.RuleStrategy)
    name, summary, rules = L.describe(idea(("ret_126d", 1.0), ("vol_20d", -0.5), hold=3, short=True, rebalance="monthly", market_filter=True))
    assert rules[:3] == ["At each month-end, measure each stock against its room's average on each item in the score.",
                         "Score = 1 x 6-month return - 0.5 x 20-day volatility.",
                         "Buy the 3 highest-scoring stocks and short the 3 lowest-scoring stocks, at 15% of the room each."]


def test_a_lab_idea_goes_past_the_risk_officer_like_any_other_strategy():
    v = view_at(world()[0], 520)
    down = {"nav": 85.0, "peak": 100.0}                                 # a room 15% below its peak: every target is halved
    for k in range(12):
        s = L.SpecStrategy(L.generate(k))
        d, plain = s.decide(v, book=down), s.decide(v, False, book=down, risk=False)
        assert plain.risk is None and d.risk.before == plain.weights and d.weights == d.risk.weights
        assert all(abs(d.weights[t]) <= abs(w) and (d.weights[t] == 0) == (w == 0) for t, w in plain.weights.items())
        assert any(a["rule"] == "drawdown" for a in d.risk.actions) == any(plain.weights.values())
        for t, th in d.theses.items():                                  # and the talk is about the size that is left
            w, b = d.weights[t], plain.weights[t]
            assert th["weight"] == w and th["weight_before_risk"] == b and th["stance"] == ("LONG" if w > 0 else "SHORT" if w < 0 else "WATCH")
            assert (f"at {abs(w) * 100:.0f}% of the room." in th["desk"]["md"]["say"]) == (w != 0)
            assert (f"the risk officer cut it to {abs(w) * 100:.1f}%." in th["desk"]["md"]["say"]) == (w != b)
    seen, real = [], BT.simulate                                        # every test the lab runs has the risk officer on, as the floor does
    BT.simulate = lambda *a, **k: (seen.append(k.get("risk", True)), real(*a, **k))[1]
    try:
        L.evaluate(WINNERS, *world()[:1], 2, "Tester", *world()[1:3], world()[4])
        assert seen and all(seen)
        del seen[:]
        L.holdout(WINNERS, world()[0], world()[3])                      # only the holdout's side-by-side run is without it
        assert seen.count(False) == len(R.ROOMS) and seen.count(True) == 2 * len(R.ROOMS)
    finally:
        BT.simulate = real


def test_generate_is_deterministic_and_always_valid():
    made = [L.generate(n) for n in range(400)]
    assert made == [L.generate(n) for n in range(400)]
    for spec in made:
        assert L.validate(spec) == spec and json.loads(json.dumps(spec)) == spec and max(abs(t["weight"]) for t in spec["terms"]) == 1.0
    assert made[2] == {"terms": [{"feature": "rsi_14", "weight": 1.0}], "hold": 1, "short": False, "rebalance": "daily", "market_filter": False}
    assert made[0] == {"terms": [{"feature": "volume_surge_20d", "weight": -1.0}, {"feature": "vs_ma200", "weight": -0.25},
                                 {"feature": "vs_ma50", "weight": -0.25}], "hold": 3, "short": True, "rebalance": "weekly", "market_filter": True}
    assert {t["feature"] for s in made for t in s["terms"]} == set(L.FEATURES) and {len(s["terms"]) for s in made} == {1, 2, 3}
    assert {s["hold"] for s in made} == {1, 2, 3} and {s["rebalance"] for s in made} == set(L.REBALANCE)
    assert {(s["short"], s["market_filter"]) for s in made} == {(a, b) for a in (False, True) for b in (False, True)}
    assert len({L.spec_id(s) for s in made}) > 300                     # a walk, not the same few ideas again and again
    state = L.load(Path(tempfile.mkdtemp()) / "none.json")
    for n in range(12):                                                 # the next idea is never one that was already tested
        nxt = L.next_idea(state)
        assert L.spec_id(nxt) not in {t["id"] for t in state["trials"]}
        L.add_trial(state, {"id": L.spec_id(nxt), "spec": nxt, "verdict": "killed"})
    L.add_trial(state, {"id": L.spec_id(L.generate(13)), "spec": L.generate(13), "verdict": "killed"})     # someone else already proposed number 13
    assert L.next_idea(state) == L.generate(14)


# ---- the periods and the gates -----------------------------------------------------------------------------
def test_the_periods_and_thresholds_are_fixed_and_the_holdout_comes_last():
    assert L.FIT == ("2006-01-01", "2014-12-31") and L.CHECK == ("2015-01-01", "2018-12-31")
    assert BT.HISTORY_START < L.FIT[0] < L.FIT[1] < L.CHECK[0] < L.CHECK[1] < BT.TEST_START
    assert (L.MIN_TRADES, L.COST_TIMES, L.LATE_KEEP, L.COPY_LIMIT) == (20, 3, 0.5, 0.9)
    assert L.GATES == ("trades", "fit", "check", "costs", "late", "luck", "copy")
    frames = world()[0]
    for fit, check in ((L.FIT, ("2015-01-01", BT.TEST_START)), (L.FIT, ("2015-01-01", "2030-01-01")), (("2006-01-01", "2016-01-01"), L.CHECK),
                       (L.CHECK, L.FIT)):
        refused(L.evaluate, WINNERS, frames, 1, "Tester", fit, check)                  # a check period may not reach the holdout
    refused(L.evaluate, WINNERS, frames, 1)                                             # these made-up prices have none in 2006-2014
    refused(L.evaluate, {**WINNERS, "hold": 7}, frames, 1)


def test_the_luck_bar_is_the_formula_and_rises_with_every_idea_tried():
    assert abs(L.luck_bar(100, 13) - math.sqrt(2 * math.log(100)) / math.sqrt(13)) < 1e-12 and abs(L.luck_bar(100, 13) - 0.8417) < 1e-4
    assert L.luck_bar(0, 13) == L.luck_bar(1, 13) == L.luck_bar(2, 13) > 0              # the very first idea still has a bar to beat
    bars = [L.luck_bar(n, 13) for n in (2, 3, 10, 50, 100, 1000, 10**6)]
    assert bars == sorted(bars) and len(set(bars)) == len(bars)
    assert L.luck_bar(50, 4) > L.luck_bar(50, 13)                                       # less history, more room for luck


def test_the_luck_bar_kills_an_idea_that_passed_with_fewer_trials():
    few, many = trial(WINNERS, 2), trial(WINNERS, 10**6)
    assert [g["gate"] for g in few["gates"]] == list(L.GATES) and all(g["passed"] for g in few["gates"])
    assert few["verdict"] == "survived" and few["killed_by"] is None and "not proof" in few["reason"]
    assert many["verdict"] == "killed" and many["killed_by"] == "luck" and many["luck_bar"] > few["both"]["sharpe"] > few["luck_bar"]
    assert [g["passed"] for g in many["gates"]] == [True, True, True, True, True, False, True]
    assert many["reason"].startswith("Killed by the luck check") and "With 1000000 ideas tried so far, luck alone" in many["reason"]
    same = lambda t: {k: v for k, v in t.items() if k not in ("n_trials", "luck_bar", "gates", "verdict", "killed_by", "reason")}
    assert same(few) == same(many)                                      # the prices and the idea are the same. Only the count moved
    assert (few["n_trials"], many["n_trials"]) == (2, 10**6) and "holdout" not in few and "holdout" not in many


def test_a_trial_has_the_agreed_shape_and_numbers_that_can_be_checked():
    frames, fit, check, later, _ = world()
    t = trial(WINNERS, 2)
    agreed = {"id", "spec", "name", "summary", "rules", "proposed_by", "n_trials", "luck_bar", "fit", "check", "equal_fit", "equal_check",
              "gates", "verdict", "killed_by", "reason"}
    assert agreed <= set(t) and json.loads(json.dumps(t, allow_nan=False)) == t
    assert t["id"] == L.spec_id(WINNERS) and t["spec"] == L.validate(WINNERS) and (t["name"], t["summary"], t["rules"]) == L.describe(WINNERS)
    assert t["proposed_by"] == "Tester" and all(set(g) == {"gate", "passed", "detail"} and g["detail"].endswith(".") for g in t["gates"])
    for key, period in (("fit", fit), ("check", check), ("equal_fit", fit), ("equal_check", check), ("check_costly", check), ("check_late", check)):
        assert {"start", "end", "return_pct", "cagr_pct", "max_drawdown_pct", "sharpe"} <= set(t[key])
        assert (t[key]["start"], t[key]["end"]) == period and t[key]["end"] < later
    assert (t["both"]["start"], t["both"]["end"]) == (fit[0], check[1]) and t["fit"]["trades"] > L.MIN_TRADES
    strat = L.SpecStrategy(WINNERS)                                     # the same numbers, worked out again from backtest.py alone
    again = sum(BT.simulate([strat], cfg["tickers"], cfg["style"], frames, *check)[0].series() for cfg in R.ROOMS.values())
    equal = sum(BT.equal_weight(frames, cfg["tickers"], again.index) for cfg in R.ROOMS.values()) / 3
    assert t["check"]["sharpe"] == BT.stats(again)["sharpe"] and t["check"]["return_pct"] == BT.stats(again)["return_pct"]
    assert t["equal_check"]["sharpe"] == BT.stats(equal)["sharpe"]
    assert t["check_costly"]["sharpe"] < t["check"]["sharpe"] and t["check_late"]["sharpe"] != t["check"]["sharpe"]
    assert t["luck_bar"] == round(L.luck_bar(2, t["years"]), 2) and abs(t["years"] - 300 / 261) < 0.05
    assert set(t["alike"]) == set(S.STRATEGIES) and all(-1 <= x < L.COPY_LIMIT for x in t["alike"].values())

    def rerun(period, **how):                                           # one period again, three rooms added together, from backtest.py alone
        runs = [BT.simulate([strat], cfg["tickers"], cfg["style"], frames, *period, **how)[0] for cfg in R.ROOMS.values()]
        return {**BT.stats(sum(r.series() for r in runs)), "trades": sum(r.trades for r in runs)}
    part = lambda key: {k: t[key][k] for k in ("return_pct", "cagr_pct", "max_drawdown_pct", "sharpe", "trades")}
    usual, free = rerun(fit, cost_bps=BT.COST_BPS, borrow_pct=BT.BORROW_PCT), rerun(fit, cost_bps=0.0, borrow_pct=0.0)
    assert part("fit") == usual and usual["return_pct"] < free["return_pct"]                            # FIT is after the usual costs, not free
    assert part("check") == rerun(check)
    tripled = rerun(check, cost_bps=3 * BT.COST_BPS, borrow_pct=3 * BT.BORROW_PCT)                      # WINNERS shorts, so it pays both kinds of cost
    assert part("check_costly") == tripled and L.COST_TIMES == 3
    assert tripled != rerun(check, cost_bps=3 * BT.COST_BPS) and tripled != rerun(check, borrow_pct=3 * BT.BORROW_PCT)       # tripling one is not enough
    assert part("check_late") == rerun(check, lag=1)


def test_the_luck_bar_in_a_trial_counts_this_idea_too():
    span = lambda t: (pd.Timestamp(t["both"]["end"]) - pd.Timestamp(t["both"]["start"])).days / 365.25
    bars = {}
    for spec, n in ((WINNERS, 1), (WINNERS, 2), (LOSERS, 3), (L.generate(4), 7)):      # every idea here is tested on the same dates
        t = trial(spec, n)
        bars[n] = t["luck_bar"]
        assert t["n_trials"] == n and t["luck_bar"] == round(L.luck_bar(n, span(t)), 2) and abs(span(t) - t["years"]) < 0.01
        assert f"With {n} idea{'' if n == 1 else 's'} tried so far, luck alone would be expected to reach {t['luck_bar']:.2f}." in t["gates"][5]["detail"]
    assert bars[1] == bars[2] < bars[3] < bars[7]                       # the first idea gets the bar for two. After that every idea raises it
    assert bars[3] != round(L.luck_bar(2, span(t)), 2) and bars[7] != round(L.luck_bar(6, span(t)), 2)                 # not the count before this idea


def test_every_gate_is_recorded_even_after_the_first_failure():
    t = trial(LOSERS, 3)                                                # the winning idea upside down loses money everywhere
    assert t["verdict"] == "killed" and t["killed_by"] == "fit" and t["reason"].startswith("Killed by the fit check: Sharpe -")
    assert [g["gate"] for g in t["gates"]] == list(L.GATES)
    assert [g["passed"] for g in t["gates"]] == [True, False, False, False, False, False, True]
    assert t["fit"]["sharpe"] < 0 < t["equal_fit"]["sharpe"] and t["check_late"]["sharpe"] < 0             # losing less a day late keeps nothing
    never = {"fit": {"sharpe": None, "trades": 0}, "check": {"sharpe": None}, "equal_fit": {"sharpe": 0.5}, "equal_check": {"sharpe": 0.4},
             "check_costly": {"sharpe": None}, "check_late": {"sharpe": None}, "both": {"sharpe": None}, "luck_bar": 0.33, "n_trials": 1,
             "alike": {sid: None for sid in S.STRATEGIES}, "periods": {"fit": list(L.FIT), "check": list(L.CHECK)}}
    gates = L.judge(never)                                              # an idea that never traded: no numbers, and still seven answers
    assert [g["gate"] for g in gates] == list(L.GATES) and [g["passed"] for g in gates] == [False] * 6 + [True]
    assert "0 paper fills in 2006-2014" in gates[0]["detail"] and "n/a" in gates[1]["detail"] and "never moved" in gates[6]["detail"]
    good = {**never, "fit": {"sharpe": 0.9, "trades": 20}, "check": {"sharpe": 0.8}, "check_costly": {"sharpe": 0.41}, "check_late": {"sharpe": 0.4},
            "both": {"sharpe": 0.34}, "alike": {**never["alike"], "trend": 0.89, "equal": -0.99}}
    assert all(g["passed"] for g in L.judge(good))
    for change, gate in (({"fit": {"sharpe": 0.9, "trades": 19}}, "trades"), ({"fit": {"sharpe": 0.5, "trades": 20}}, "fit"),      # a tie fails
                         ({"check": {"sharpe": 0.4}, "check_late": {"sharpe": 0.4}}, "check"), ({"check_costly": {"sharpe": 0.4}}, "costs"),
                         ({"check_late": {"sharpe": 0.39}}, "late"), ({"both": {"sharpe": 0.33}}, "luck"),
                         ({"alike": {**good["alike"], "momentum": 0.9}}, "copy")):
        assert [g["gate"] for g in L.judge({**good, **change}) if not g["passed"]] == [gate], gate
    assert not L.judge({**good, "check": {"sharpe": -0.2}, "check_late": {"sharpe": -0.1}})[4]["passed"]


def test_a_copy_of_momentum_is_killed_by_the_copy_gate():
    t = trial(LIKE_MOMENTUM, 2, noise=0.02, seed=4)                     # little noise: both rules hold the same winners, and still rotate
    assert t["verdict"] == "killed" and t["killed_by"] == "copy"
    assert [g["passed"] for g in t["gates"]] == [True] * 6 + [False]   # it beat everything else. It just is not new
    assert t["alike"]["momentum"] >= L.COPY_LIMIT and "6-1 momentum" in t["reason"] and max(t["alike"], key=t["alike"].get) == "momentum"
    assert trial(WINNERS, 2, noise=0.02, seed=4)["verdict"] == "survived"                # on the same prices a different rule is let through
    still = trial(LIKE_MOMENTUM, 2, noise=0.005, seed=4)                # with hardly any noise it never rotates: too few real trades, and a copy
    assert [g["passed"] for g in still["gates"]] == [False] + [True] * 5 + [False] and still["killed_by"] == "trades"


def test_a_different_future_after_the_check_period_changes_no_verdict():
    frames, fit, check, later, built_in = world()
    other = other_future(frames, check[1])
    assert other["AAPL"]["Close"].iloc[-1] != frames["AAPL"]["Close"].iloc[-1]          # the future really is different
    seen, real = [], BT.simulate
    def watched(strats, tickers, style, fr, *a, **k):
        seen.append(max(df.index[-1] for df in fr.values()))           # the latest price this backtest was handed
        return real(strats, tickers, style, fr, *a, **k)
    BT.simulate = watched
    try:
        runs = L.built_in_runs(other, check)
        assert all(runs[sid].equals(built_in[sid]) for sid in S.STRATEGIES)
        for spec, n in ((WINNERS, 2), (LOSERS, 3), (L.generate(4), 7)):
            a, b = trial(spec, n), L.evaluate(spec, other, n, "Tester", fit, check, runs)
            assert a == b and json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
        assert L.evaluate(WINNERS, other, 2, "Tester", fit, check) == trial(WINNERS, 2)         # and when it works the built-in runs out itself
    finally:
        BT.simulate = real
    assert len(seen) > 40 and max(seen) == pd.Timestamp(check[1])       # no price after CHECK's end ever reached a backtest
    assert L.holdout(WINNERS, frames, later)["return_pct"] != L.holdout(WINNERS, other, later)["return_pct"]     # only the holdout moved
    late = {sid: nav.iloc[1:] for sid, nav in built_in.items()}
    refused(L.evaluate, WINNERS, frames, 2, "Tester", fit, check, late)                 # built-in runs for other days are not accepted


# ---- the holdout and what a proposer may see -----------------------------------------------------------------
def test_the_holdout_has_the_backtest_shape_and_says_it_decided_nothing():
    frames, fit, check, later, _ = world()
    rec = L.holdout(WINNERS, frames, later)
    eq = L.together([S.get("equal")], frames, later)[0]
    spy = frames["SPY"]["Close"].reindex(eq.nav.index)
    usual = BT.record(S.get("equal"), eq.nav, eq.trades, eq.traded, eq.costs, eq.borrow, spy, L.equal_together(frames, eq.nav.index), eq.nav, None, "x")
    assert set(rec) == set(usual) and json.loads(json.dumps(rec, allow_nan=False)) == rec
    assert rec["start"] == later > check[1] and rec["end"] == str(frames["SPY"].index[-1].date())
    assert rec["strategy"] == L.spec_id(WINNERS) and rec["settings"] == {} and rec["chosen_on"] is None and rec["fully_backtested"]
    assert rec["note"].endswith("never used to decide anything.") and "picked by hand" in rec["note"] and "not a forecast" in rec["note"]
    assert rec["trades"] > 0 and rec["costs_bps"] == BT.COST_BPS and rec["lagged_return_pct"] is not None
    bare = BT.stats(L.together([L.SpecStrategy(WINNERS)], frames, later, risk=False)[0].nav)            # the same run without the risk officer
    assert (rec["no_risk_return_pct"], rec["no_risk_max_drawdown_pct"], rec["no_risk_sharpe"]) == (bare["return_pct"], bare["max_drawdown_pct"], bare["sharpe"])
    assert rec["note"].count("The risk officer ") == 1 and f"{bare['return_pct']:+.1f}% without)" in rec["note"]
    for k in ("curve", "benchmark_curve", "equal_curve"):
        assert rec[k][0] == [later, 100.0] and len(rec[k]) <= 200
    assert abs(rec["benchmark_pct"] - (spy.iloc[-1] / spy.iloc[0] - 1) * 100) < 0.01 and rec["equal_pct"] == usual["equal_pct"]
    old = BT.TEST_START
    BT.TEST_START = later                                               # with no start given it begins where the backtests' reporting period does
    try:
        assert L.holdout(WINNERS, frames) == rec
    finally:
        BT.TEST_START = old


def marked(x, counter):
    """The same record with every number swapped for one that appears nowhere else."""
    if isinstance(x, dict):
        return {k: marked(v, counter) for k, v in x.items()}
    if isinstance(x, list):
        return [marked(v, counter) for v in x]
    if isinstance(x, (int, float)) and not isinstance(x, bool):
        counter.append(7_000_000.5 + len(counter))
        return counter[-1]
    return x


def test_the_brief_never_contains_a_holdout_number():
    frames, fit, check, later, _ = world()
    marks = []
    kept = {**trial(WINNERS, 2), "holdout": marked(L.holdout(WINNERS, frames, later), marks)}
    kept["holdout"]["note"] = "HOLDOUT-NOTE it returned 7654321.5 percent"
    killed = trial(LOSERS, 3)
    text = L.brief([kept, killed])
    assert len(marks) > 100 and not any(str(m) in text or str(int(m)) in text for m in marks)
    assert "7654321" not in text and "HOLDOUT" not in text and later not in text
    assert text == L.brief([{k: v for k, v in kept.items() if k != "holdout"}, killed])                  # with or without it: the same words
    for t in (kept, killed):                                           # what it does say: the idea, both periods, and why it died
        assert t["id"] in text and json.dumps(t["spec"], sort_keys=True) in text and t["reason"] in text and "Tester" in text
        assert f"Sharpe {t['fit']['sharpe']:.2f} against {t['equal_fit']['sharpe']:.2f}" in text
        assert f"Sharpe {t['check']['sharpe']:.2f} against {t['equal_check']['sharpe']:.2f}" in text
    assert "Ideas tested so far: 2. Survived: 1. Killed: 1." in text and "Killed by the fit check" in text
    many = [{**killed, "id": f"lab-{n:08x}"} for n in range(20)]
    assert [f"lab-{n:08x}" in L.brief(many) for n in range(20)] == [False] * 12 + [True] * 8              # the latest eight by default
    assert sum(f"lab-{n:08x}" in L.brief(many, limit=3) for n in range(20)) == 3 and "tested so far: 20" in L.brief(many, limit=3)
    assert L.brief([]).startswith("Ideas tested so far: 0.") and L.brief([{"id": "lab-00000000"}])        # an old or thin trial does not break it
    assert "ranks the stocks the same way" in text                     # a proposer is told a scaled copy of a tested idea is refused
    damaged = [1, None, "lab-x", ["lab-y"], {"id": 1, "fit": {"sharpe": "lots"}, "equal_fit": {"sharpe": None}}, {"id": "lab-z", "fit": "good", "check": 5},
               {"id": "lab-w", "fit": {"sharpe": True}, "equal_fit": 3, "verdict": 7, "reason": None, "spec": [1]}]
    words = L.brief(damaged + [killed])                                 # entries that are not trials are left out, and odd values are not numbers
    assert "Ideas tested so far: 4. Survived: 0. Killed: 4." in words and "Sharpe n/a against n/a" in words and killed["reason"] in words
    assert "lots" not in words and "lab-x" not in words and "lab-y" not in words and "lab-z" in words


# ---- the saved list ---------------------------------------------------------------------------------------------
def test_storage_round_trip_and_a_repeat_is_refused():
    path = Path(tempfile.mkdtemp()) / "sub" / "lab.json"
    state = L.load(path)
    assert state == {"version": L.VERSION, "trials": [], "survivors": []} and L.count(state) == 0 and not path.exists()
    kept, killed = trial(WINNERS, 1), trial(LOSERS, 2)
    assert L.add_trial(state, kept) is state and L.count(L.add_trial(state, killed)) == 2
    assert state["survivors"] == [kept["id"]] and [t["id"] for t in state["trials"]] == [kept["id"], killed["id"]]
    L.save(path, state)
    back = L.load(path)
    assert back == json.loads(json.dumps(state)) and L.count(back) == 2 and os.listdir(path.parent) == ["lab.json"]      # no half-written file left
    for again in (kept, trial(WINNERS, 10**6), {"id": killed["id"]}):   # a repeat is not a new idea, whatever its verdict would be now
        assert "already tested" in refused(L.add_trial, back, again)
    assert L.count(back) == 2 and back["survivors"] == [kept["id"]]
    before = path.read_text()
    fewer = {**back, "trials": back["trials"][:1]}
    assert "holds ideas" in refused(L.save, path, fewer) and "holds ideas" in refused(L.save, path, L.load(path.with_name("none.json")))
    assert path.read_text() == before                                  # the count of ideas tested can never go down
    L.save(path, {**back, "note": float("nan"), "owner_added": {"x": 1}})
    assert L.load(path)["note"] is None and L.load(path)["owner_added"] == {"x": 1}                     # NaN is saved as null. Unknown keys are kept
    old = path.with_name("old.json")
    old.write_text(json.dumps({"trials": [killed]}))                   # a file from before survivors and versions were saved
    assert L.load(old) == {"version": L.VERSION, "trials": [killed], "survivors": []} and L.count(L.load(old)) == 1
    bad = path.with_name("bad.json")
    for junk in ("not json", "[1, 2]", '{"trials": 5}', "[" * 100_000,
                 '{"trials": [1, 2, 3]}', '{"trials": [{"id": ["a"]}]}', '{"trials": [{"verdict": "killed"}]}', '{"trials": [null]}',
                 json.dumps({"trials": [killed, "lab-00000000"]}), json.dumps({"trials": [killed], "survivors": 5})):
        bad.write_text(junk)                                            # still JSON, but not a list of trials: it must not count as ideas tested
        assert L.load(bad) == {"version": L.VERSION, "trials": [], "survivors": []} and L.count(L.load(bad)) == 0
        assert "cannot be read" in refused(L.save, bad, state) and bad.read_text() == junk             # never written over
    for thin in ({"verdict": "killed"}, {"id": ["lab-1"]}, {"id": 7}, "lab-1", None):                   # a trial with no text id is refused, not a crash
        assert "text id" in refused(L.add_trial, back, thin)
    assert L.count(back) == 2


# ---- the day's price cache ----------------------------------------------------------------------------------------
def test_the_price_cache_lasts_one_day_and_never_replaces_another_file():
    frames, _, _, _, built_in = world()
    cache = Path(tempfile.mkdtemp()) / "sub" / "prices.pkl"
    calls = {"prices": 0, "runs": 0}
    def prices(*a, **k):                                                # stands in for the download, and counts how often it is asked
        calls["prices"] += 1
        return frames
    def runs(*a, **k):
        calls["runs"] += 1
        return built_in
    def kept():
        with open(cache, "rb") as f:
            return pickle.load(f)
    def put(saved):
        with open(cache, "wb") as f:
            pickle.dump(saved, f)
    today, yesterday = time.strftime("%Y-%m-%d"), time.strftime("%Y-%m-%d", time.localtime(time.time() - 86400))
    old = BT.load_history, L.built_in_runs
    BT.load_history, L.built_in_runs = prices, runs
    try:
        got = L.history(cache)                                          # no file yet: one download, kept for the rest of the day
        assert calls == {"prices": 1, "runs": 1} and got[0] is frames and got[1] is built_in and os.listdir(cache.parent) == ["prices.pkl"]
        first = kept()
        assert first["day"] == today and first["made_with"] == [BT.fingerprint(), *L.CHECK] and set(first) == {"day", "frames", "built_in", "made_with"}
        again = L.history(cache)                                        # later the same day: nothing is downloaded and nothing is run again
        assert calls == {"prices": 1, "runs": 1} and all(again[0][t].equals(frames[t]) for t in frames) and set(again[1]) == set(S.STRATEGIES)
        put({**first, "day": yesterday})                                # the next day the cache is a day old: download again and replace it
        L.history(cache)
        assert calls == {"prices": 2, "runs": 2} and kept()["day"] == today
        put({**first, "made_with": ["older code", *L.CHECK]})          # today's prices but built-in runs from other code: only the runs are redone
        L.history(cache)
        assert calls == {"prices": 2, "runs": 3} and kept()["made_with"] == first["made_with"]
        assert L.history(None)[0] is frames and calls == {"prices": 3, "runs": 4}            # no cache file named: nothing is kept anywhere
        assert os.listdir(cache.parent) == ["prices.pkl"]
        for other in (b'{"start": 1000000.0, "rooms": {}}', b"", b"not a pickle", pickle.dumps([1, 2, 3]), pickle.dumps({"frames": frames}),
                      pickle.dumps({"day": 20261231, "frames": {}}), pickle.dumps({"day": today, "frames": "prices"})):
            cache.write_bytes(other)                                    # some other file is at that path: it is left exactly as it was
            assert "not a price cache" in refused(L.history, cache) and cache.read_bytes() == other
        assert calls == {"prices": 3, "runs": 4} and os.listdir(cache.parent) == ["prices.pkl"]         # refused before anything was downloaded
        assert "not a price cache" in refused(L.history, cache.parent)                                  # a folder is not a cache either
    finally:
        BT.load_history, L.built_in_runs = old


# ---- the command line -------------------------------------------------------------------------------------------
def names_in(folder: Path) -> set:
    """The names of the visible files in a folder. Names only: nothing is opened."""
    return {p.name for p in folder.iterdir() if not p.name.startswith(".")} if folder.exists() else set()


def test_a_bad_spec_on_the_command_line_records_nothing_and_exits_2():
    tmp = Path(tempfile.mkdtemp())
    env = {**os.environ, "NO_CLAUDE": "1", "DATA_DIR": str(tmp / "data")}
    huge = json.dumps(WINNERS).replace("1.0", "1" + "0" * 400)          # a 401-digit weight, which JSON allows
    for spec in ("not json", json.dumps({**WINNERS, "terms": [{"feature": "tomorrow", "weight": 1}]}), huge, "[" * 100_000):
        run = subprocess.run([sys.executable, str(L.ROOT / "lab.py"), "--spec", spec, "--by", "Quant", "--state", str(tmp / "lab.json"),
                              "--history", str(tmp / "prices.pkl")], cwd=tmp, env=env, capture_output=True, text=True, timeout=120)
        assert run.returncode == 2 and run.stderr.startswith("Not a valid idea: ") and "Traceback" not in run.stderr and run.stdout == "", spec[:40]
        assert len(run.stderr) < 400
    assert os.listdir(tmp) == []                                        # no list, no price cache, nothing at all


def test_the_command_line_writes_only_where_it_is_told():
    frames, fit, check, later, _ = world()
    tmp = Path(tempfile.mkdtemp())
    state, cache = tmp / "sub" / "lab.json", tmp / "prices.pkl"
    with open(cache, "wb") as f:
        pickle.dump({"day": time.strftime("%Y-%m-%d"), "frames": frames}, f)             # today's prices are already there: no download
    before = names_in(L.ROOT / "data") | names_in(L.ROOT)
    def no_network(*a, **k):
        raise AssertionError("the lab tried to download prices")
    old = L.FIT, L.CHECK, BT.TEST_START, BT.load_history, L.built_in_runs, os.getcwd(), os.environ.get("DATA_DIR")
    L.FIT, L.CHECK, BT.TEST_START, BT.load_history = fit, check, later, no_network
    os.chdir(tmp)                                                       # anything written to a relative path or to DATA_DIR would land in tmp
    os.environ["DATA_DIR"] = str(tmp / "data")
    run = lambda *args: L.main([*args, "--state", str(state), "--history", str(cache)])
    try:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert run("--spec", json.dumps(WINNERS), "--by", "  Quant\n desk ") == 0
        assert "SURVIVED" in out.getvalue() and "Holdout, never used to decide" in out.getvalue() and "pass  luck" in out.getvalue()
        L.built_in_runs = no_network                                    # from here on the built-in runs come from the day's cache
        assert run("--spec", json.dumps(LOSERS), "--by", "Quant", "--quiet") == 0        # killed is still exit code 0
        with contextlib.redirect_stderr(io.StringIO()) as err:
            assert run("--spec", json.dumps({**WINNERS, "terms": WINNERS["terms"][::-1]}), "--quiet") == 3      # a repeat: nothing recorded
            assert run("--spec", '{"hold": 9}') == 2 and run("--spec", "[]") == 2
        assert "already tested" in err.getvalue() and "Not a valid idea" in err.getvalue()
        with contextlib.redirect_stderr(io.StringIO()) as err:          # the same score at half the size is a repeat too: not tested, not counted
            assert run("--spec", json.dumps(scaled(WINNERS, 0.5)), "--quiet") == 3 and run("--spec", json.dumps(scaled(LOSERS, 0.25))) == 3
        assert f"ranks every stock the same way as {L.spec_id(WINNERS)}, which was already tested" in err.getvalue()
        assert L.spec_id(scaled(WINNERS, 0.5)) in err.getvalue() and L.spec_id(LOSERS) in err.getvalue() and L.count(L.load(state)) == 2
        assert run("--quiet") == 0                                      # no spec: the lab proposes the next idea of its own walk
        saved = L.load(state)
        first, second, third = saved["trials"]
        assert [t["n_trials"] for t in saved["trials"]] == [1, 2, 3] and saved["survivors"] == [first["id"]] == [L.spec_id(WINNERS)]
        assert first["verdict"] == "survived" and first["proposed_by"] == "Quant desk" and first["holdout"]["start"] == later
        assert first["holdout"]["note"].endswith("never used to decide anything.")
        assert {k: v for k, v in first.items() if k not in ("holdout", "tested_at", "code")} == {
            **trial(WINNERS, 1), "proposed_by": "Quant desk"}            # the holdout was added to a finished verdict and changed none of it
        assert second["verdict"] == "killed" and second["id"] == L.spec_id(LOSERS) and "holdout" not in second
        assert third["proposed_by"] == L.DEFAULT_BY and third["spec"] == L.generate(2) and ("holdout" in third) == (third["verdict"] == "survived")
        assert all(t["code"] == L.fingerprint() and abs(t["tested_at"] - time.time()) < 600 for t in saved["trials"])
        broken = tmp / "broken.json"
        for junk in ("not json", '{"trials": [1, 2, 3]}', '{"trials": [{"id": ["a"]}]}'):               # the last two are JSON, but not a list of trials
            broken.write_text(junk)
            for args in (["--spec", json.dumps(idea(("ret_5d", 1.0)))], []):
                with contextlib.redirect_stderr(io.StringIO()) as err:
                    assert L.main([*args, "--state", str(broken), "--history", str(cache)]) == 3 and broken.read_text() == junk
                assert "cannot be read" in err.getvalue()
        other = tmp / "book.json"                                       # --history pointed at a file that is not a price cache, by mistake
        other.write_text('{"start": 1000000.0, "rooms": {}}')
        fresh = tmp / "fresh.json"
        with contextlib.redirect_stderr(io.StringIO()) as err:
            assert L.main(["--spec", json.dumps(idea(("ret_5d", 1.0))), "--state", str(fresh), "--history", str(other)]) == 1
        assert "not a price cache" in err.getvalue() and other.read_text() == '{"start": 1000000.0, "rooms": {}}' and not fresh.exists()
    finally:
        L.FIT, L.CHECK, BT.TEST_START, BT.load_history, L.built_in_runs = old[:5]
        os.chdir(old[5])
        os.environ.pop("DATA_DIR") if old[6] is None else os.environ.update(DATA_DIR=old[6])
    assert sorted(str(p.relative_to(tmp)) for p in tmp.rglob("*") if p.is_file()) == ["book.json", "broken.json", "prices.pkl", "sub/lab.json"]
    new = (names_in(L.ROOT / "data") | names_in(L.ROOT)) - before      # nothing of the lab's appeared beside the code or in the owner's data
    assert not [n for n in new if "lab" in n or n.endswith((".pkl", ".tmp", ".json"))]
    with open(cache, "rb") as f:
        kept = pickle.load(f)
    assert set(kept["built_in"]) == set(S.STRATEGIES) and kept["made_with"] == [BT.fingerprint(), *check] and kept["frames"].keys() == frames.keys()


# ---- added with the review of December 2026: what the gates compare an idea with, and what the holdout note says ----
MEASURED = {"fit": {"sharpe": 0.9, "trades": 500, "changes": 20}, "check": {"sharpe": 0.8}, "equal_fit": {"sharpe": 0.5}, "equal_check": {"sharpe": 0.4},
            "check_costly": {"sharpe": 0.6}, "check_late": {"sharpe": 0.5}, "both": {"sharpe": 0.85}, "luck_bar": 0.33, "n_trials": 9,
            "alike": {sid: None for sid in S.STRATEGIES}, "periods": {"fit": list(L.FIT), "check": list(L.CHECK)},
            "held_fit": {"sharpe": 0.7}, "held_check": {"sharpe": 0.6}, "held_costly": {"sharpe": 0.5}, "equal_both": {"sharpe": 0.45},
            "held_both": {"sharpe": 0.5}}


def failed(m):
    return [g["gate"] for g in L.judge(m) if not g["passed"]]


def test_the_trades_gate_counts_fills_that_change_what_is_held_and_not_trims():
    assert failed(MEASURED) == []
    few = {**MEASURED, "fit": {"sharpe": 0.9, "trades": 5000, "changes": 19}}          # thousands of trims are not twenty trades
    assert failed(few) == ["trades"] and "19 of its 5000 paper fills in 2006-2014 changed what it holds." in L.judge(few)[0]["detail"]
    assert L.MIN_TRADES == 20 and "It needs at least 20." in L.judge(few)[0]["detail"]
    t = trial(WINNERS, 2)
    assert 0 < t["fit"]["changes"] < t["fit"]["trades"] and t["check"]["changes"] < t["check"]["trades"]
    strat = L.SpecStrategy(WINNERS)                                     # the same count, from backtest.py alone
    frames, fit, _, _, _ = world()
    assert t["fit"]["changes"] == sum(BT.simulate([strat], cfg["tickers"], cfg["style"], frames, *fit)[0].changes for cfg in R.ROOMS.values())


def test_an_idea_must_also_beat_holding_the_stocks_through_its_own_book():
    """Without this an idea is given credit for what the risk officer does to any book."""
    for key, gate, mine in (("held_fit", "fit", "fit"), ("held_check", "check", "check"), ("held_costly", "costs", "check_costly")):
        level = MEASURED[mine]["sharpe"]
        tie = {**MEASURED, key: {"sharpe": level}}                      # above the plain line, level with the like-for-like one: a tie fails
        assert failed(tie) == [gate], key
        assert f"It must also beat {level:.2f}, which is holding them equally through the same book" in L.judge(tie)[L.GATES.index(gate)]["detail"]
        assert failed({**MEASURED, key: {"sharpe": level - 0.01}}) == []
    frames, fit, check, _, built_in = world()
    t = trial(WINNERS, 2)
    held = L.together([S.get("equal")], L.cut(frames, check[1]), *check)[0].nav        # the built-in Equal weight strategy, risk officer and costs on
    assert t["held_check"]["sharpe"] == BT.stats(held)["sharpe"] == BT.stats(built_in["equal"])["sharpe"]
    assert t["held_check"]["sharpe"] != t["equal_check"]["sharpe"]                     # the plain line is still there beside it, unchanged
    tripled = L.together([S.get("equal")], L.cut(frames, check[1]), *check, cost_bps=3 * BT.COST_BPS, borrow_pct=3 * BT.BORROW_PCT)[0].nav
    assert t["held_costly"]["sharpe"] == BT.stats(tripled)["sharpe"] and t["held_fit"]["start"] == fit[0]


def test_the_luck_bar_is_on_the_margin_over_holding_the_stocks_and_not_over_nothing():
    """A worthless idea that is mostly long earns what the stocks earn. Beating zero by the bar proves nothing."""
    assert failed({**MEASURED, "both": {"sharpe": 0.83}}) == ["luck"]                  # 0.33 over the better holding line (0.50) is a tie: it fails
    assert failed({**MEASURED, "both": {"sharpe": 0.84}}) == []
    assert failed({**MEASURED, "both": {"sharpe": 0.78}, "held_both": {"sharpe": 0.1}}) == ["luck"]      # the plain line (0.45) is then the better one
    assert failed({**MEASURED, "both": {"sharpe": 0.79}, "held_both": {"sharpe": 0.1}}) == []
    sunk = {**MEASURED, "equal_both": {"sharpe": -0.6}, "held_both": {"sharpe": -0.4}}
    assert failed({**sunk, "both": {"sharpe": 0.33}}) == ["luck"] and failed({**sunk, "both": {"sharpe": 0.34}}) == []   # never a bar under zero
    detail = L.judge({**MEASURED, "both": {"sharpe": 0.83}})[5]["detail"]
    assert "against 0.50 for simply holding the same stocks equally: a margin of 0.33." in detail
    assert "With 9 ideas tried so far, luck alone would be expected to reach 0.33. The margin has to be larger than that." in detail
    old = trial(WINNERS, 2, noise=0.03, seed=2)                         # the planted idea on the prices these tests used before
    assert old["killed_by"] == "luck" and old["both"]["sharpe"] > old["luck_bar"]      # over the bar itself, which used to be enough
    base = max(old["equal_both"]["sharpe"], old["held_both"]["sharpe"])
    assert round(old["both"]["sharpe"] - base, 2) <= old["luck_bar"] and f"a margin of {old['both']['sharpe'] - base:.2f}" in old["reason"]
    t = trial(WINNERS, 2)
    frames, fit, check, _, _ = world()
    cut = L.cut(frames, check[1])
    plain = L.joined(L.equal_together(cut, pd.DatetimeIndex(pd.bdate_range(fit[0], fit[1]))), L.equal_together(cut, pd.DatetimeIndex(pd.bdate_range(*check))))
    assert t["equal_both"]["sharpe"] == BT.stats(plain)["sharpe"] and (t["equal_both"]["start"], t["equal_both"]["end"]) == (fit[0], check[1])


def test_a_holdout_note_says_how_the_idea_was_picked_and_what_a_model_already_knew():
    frames, _, _, later, _ = world()
    plain, picked = L.holdout(WINNERS, frames, later), L.holdout(WINNERS, frames, later, n_trials=41, proposed_by="Rules desk")
    model = L.holdout(WINNERS, frames, later, n_trials=41, proposed_by="Quant (Claude)")
    for rec in (plain, picked, model):
        assert "no settings chosen from a list" not in rec["note"] and rec["note"].endswith("never used to decide anything.")
        assert "it was kept because of how it did on earlier prices. This later period had no say in that." in rec["note"]
    assert "It is one of 41 ideas the idea lab had tested" in picked["note"] and "Claude" not in picked["note"] and "Claude" not in plain["note"]
    assert "Claude proposed this rule." in model["note"] and "not a clean test of the rule" in model["note"]
    strip = lambda rec: {k: v for k, v in rec.items() if k != "note"}
    assert strip(plain) == strip(picked) == strip(model)               # only the words differ. No number moved
    assert L.by_model("Quant (Claude)") and L.by_model("claude") and not L.by_model("Generator") and not L.by_model(None) and not L.by_model(L.DEFAULT_BY)


def test_a_trial_records_which_prices_judged_it():
    frames, fit, check, later, built_in = world()
    t = trial(WINNERS, 2)
    assert t["prices_id"] == L.prices_id(L.cut(frames, check[1])) and len(t["prices_id"]) == 12
    assert L.evaluate(WINNERS, other_future(frames, check[1]), 2, "Tester", fit, check, built_in)["prices_id"] == t["prices_id"]   # the future is not in it
    restated = {k: (d.assign(Close=d["Close"] * 0.99) if k == "AAPL" else d) for k, d in frames.items()}    # a later dividend restates old closes
    assert L.prices_id(L.cut(restated, check[1])) != t["prices_id"]


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("ok", t.__name__)
    print(len(tests), "passed")
