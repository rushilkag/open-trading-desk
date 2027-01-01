#!/usr/bin/env python3
"""The idea lab: a new strategy idea is written as a RULE, tested on old prices, and attacked by a skeptic that is plain code.

  python lab.py --spec '<json>' --by "Quant" --state <folder>/lab.json [--history <cache file>]

Most ideas should die here. A rule that looks good on old prices is usually luck, and the more rules are tried the
better the luckiest one looks. So the lab counts every idea it has ever tested and raises the bar each time.

  validate()      an idea is a small dict in a fixed grammar (SPEC_SCHEMA). Anything outside the grammar is refused
  spec_id()       the same idea always gets the same id, so a repeat is spotted and never counted as new
  ranking_key()   the same for two ideas that differ only in how large every weight is, which is also a repeat
  SpecStrategy    the idea as a strategy the floor and the backtests can run, like the ones in strategies.py
  generate()      idea number n from a fixed walk of the grammar, so the lab works with no model at all
  next_idea()     the first idea of that walk that has not been tested yet
  evaluate()      runs the idea on FIT and CHECK and puts it through the gates (judge). The result is "survived" or "killed"
  holdout()       the later period, run only for a survivor and only after its verdict is final
  brief()         what a proposer may be told about past ideas. It never contains a holdout number
  load() / save() / add_trial() / count()   the list of every idea ever tested, kept or killed

The three periods, fixed:
  FIT    2006 to 2014     the idea has to work here
  CHECK  2015 to 2018     and here, at three times the costs, and when traded a day late
  later  2019 onward      the holdout (backtest.TEST_START). evaluate() cuts every price series at CHECK's end
                          before it does anything else, so no price dated later is read on the way to a verdict

Three things from later years do still reach a verdict, and no cut can remove them. The closes are Yahoo's adjusted
ones, which every later dividend and split restates, so the old prices are not quite the numbers anyone saw then.
The 18 stocks were picked by hand in 2026. And a model that proposes a rule was trained on text written in those
years. Each trial records a short hash of the cut prices it was judged on (`prices_id`), so two verdicts can be
told apart when the prices under them were not the same.

The gates, in order (the numbers are fixed below, each with its reason, and are not adjusted after seeing results):
  trades  it actually trades: enough paper fills that change what it holds. A trim back to target size is not counted
  fit     beats holding the same stocks equally on FIT, both ways of holding them (see below)       check  the same on CHECK
  costs   still beats it at 3x costs  late   keeps half its Sharpe ratio when traded a day late
  luck    beats holding the stocks by more than the best of that many worthless ideas would        copy   is not a strategy the floor already has

Holding the same stocks equally is measured two ways, and an idea has to beat both. The plain line is 100% invested
with no costs and no risk officer (equal_...). The other is the built-in Equal weight strategy run through the very
same book as the idea: the same limits, costs and risk officer (held_...). Without the second, an idea would be
given credit for what the risk officer does to any book. Trials saved before the second line existed keep their
verdicts and are not judged again.

The luck gate measures the idea against holding the stocks, not against nothing. A worthless idea that is mostly
long earns about what the stocks earn, so the bar is on the margin over the better of the two holding lines (never
under zero), and that margin has to be larger than the best margin luck alone would give that many ideas.

What this file never does: it never trades and there is no broker (paper only). It never calls a model. A model may
PROPOSE a spec, which arrives here as plain JSON and is checked like any other. Code alone decides what the rule
buys, at what size, and whether the idea survives. No gate ever looks at the holdout.

What is assumed is what backtest.py assumes (see ASSUMPTIONS there): the strategy sees closes up to day D, trades at
D's close, and is valued at D+1. The risk officer (risk.py) is on in every run that decides a verdict, because that is
how the floor would run the idea. The 18 stocks were picked by hand in 2026, which flatters every idea and both
comparisons. FIT and CHECK both decide the verdict, so only the holdout is untouched by the choosing.

A repeat is not a new idea and is never counted. A repeat is the same spec again (the same id), or the same score with
every weight scaled up or down (ranking_key): that ranks the stocks the same way and so trades exactly alike.

The command line is meant to be started by the server as a separate low-priority process, one at a time, the way
backtest.py is. It writes two files and no others: the --state list, and the --history cache when one is named. The
cache is a pickle, so only point --history at a file this program wrote. A file at either path that this program
cannot read as its own is never written over.

Exit codes of the command line: 0 the idea was tested and saved (survived or killed), 2 the spec is outside the grammar
and nothing was recorded, 3 nothing was recorded because it was already tested or the saved list could not be read,
1 the price history could not be loaded, or --history names a file that is not a price cache.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import pickle
import random
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np
import pandas as pd

import backtest as BT
import fund as F
import research as R
import strategies as S

ROOT = Path(__file__).resolve().parent
VERSION = 1
FIT = ("2006-01-01", "2014-12-31")                # the idea has to beat equal weight here
CHECK = ("2015-01-01", "2018-12-31")              # and here. Everything from backtest.TEST_START on is the holdout

# The gates' numbers. Each was fixed before any idea was tested, for the reason beside it. Do not tune them.
MIN_TRADES = 20       # paper fills on FIT that changed what is held. Fewer than this is a handful of bets, not a rule that was tested.
                      # The number and its reason are unchanged. A trim back to target size used to be counted as well, and no longer is
COST_TIMES = 3        # backtest.py's costs are estimates. An idea that only works if they are right is not robust
LATE_KEEP = 0.5       # share of the CHECK Sharpe ratio kept a day late. Less means it needs a close no real order gets
COPY_LIMIT = 0.9      # daily returns this alike to a built-in strategy are that strategy again, not a new idea
MIN_LUCK_TRIALS = 2   # the luck bar is worked out for at least two ideas, so the very first one still has a bar to beat

WEIGHT_STEP = 0.25
MAX_TERMS = 3
HOLDS = (1, 2, 3)
REBALANCE = ("daily", "weekly", "monthly")
KEYS = ("terms", "hold", "short", "rebalance", "market_filter")
MARKET_WINDOW = 200   # market_filter: hold nothing while SPY is under its average close over this many days
RSI_ROWS = 100        # RSI 14 is worked out over this many daily moves, so it does not depend on how long the view is
GATES = ("trades", "fit", "check", "costs", "late", "luck", "copy")
DEFAULT_BY = "Rules desk"
HOLDOUT_NOTE = (" This is the holdout period. It was run once, after the idea had already passed every check on earlier "
                "prices, and it was never used to decide anything.")
MODEL_NOTE = (" Claude proposed this rule. Claude was trained on text written during this period and may have proposed what it "
              "had read worked, so this period is not a clean test of the rule. Only prices from after it was proposed are.")
HELD = "equal"        # the built-in strategy that is "holding the same stocks equally" when run through the idea's own book
pct = R.pct


# ---- the features: one number per stock, from its closes and volume up to the scoring close ---------------
def _ret(n: int, skip: int = 0):
    return lambda c, v: c[-1 - skip] / c[-1 - n] - 1 if len(c) > n else None


def _vs_ma(n: int):
    return lambda c, v: c[-1] / c[-n:].mean() - 1 if len(c) >= n else None


def _vol(n: int):
    return lambda c, v: (c[-n:] / c[-n - 1:-1] - 1).std(ddof=1) * np.sqrt(252) if len(c) > n else None


def _off_high(c: np.ndarray, v: np.ndarray):
    return c[-1] / c[-252:].max() - 1 if len(c) >= 252 else None


def _rsi(c: np.ndarray, v: np.ndarray):
    """RSI 14 with the same smoothing as research.rsi, over the last RSI_ROWS daily moves."""
    if len(c) <= RSI_ROWS:
        return None
    d, a = np.diff(c[-RSI_ROWS - 1:]), 1 / 14
    w = a * (1 - a) ** np.arange(RSI_ROWS - 1, -1, -1)
    w[0] = (1 - a) ** (RSI_ROWS - 1)                   # the first move starts the average, as pandas does it
    return 100 - 100 / (1 + (np.clip(d, 0, None) @ w) / max(np.clip(-d, 0, None) @ w, 1e-12))


def _volume_surge(c: np.ndarray, v: np.ndarray):
    return v[-20:].mean() / max(v[-60:].mean(), 1) - 1 if len(v) >= 60 else None


@dataclass(frozen=True)
class Feature:
    label: str        # how it reads in a rule: "Score = 1 x 6-month return"
    meaning: str      # one line for whoever proposes an idea
    fn: Callable      # (closes, volumes) up to the scoring close -> a number, or None when there is too little history
    show: str = "pct"                                 # how its value is printed: pct, plain (unsigned %) or number


FEATURES: dict[str, Feature] = {
    "ret_5d": Feature("5-day return", "return over the last 5 trading days", _ret(5)),
    "ret_21d": Feature("1-month return", "return over the last 21 trading days", _ret(21)),
    "ret_63d": Feature("3-month return", "return over the last 63 trading days", _ret(63)),
    "ret_126d": Feature("6-month return", "return over the last 126 trading days", _ret(126)),
    "ret_252d_skip_21d": Feature("12-1 month return", "return over the last 252 trading days, leaving out the latest 21", _ret(252, 21)),
    "vs_ma50": Feature("gap to 50-day average", "close against its own 50-day average close", _vs_ma(50)),
    "vs_ma200": Feature("gap to 200-day average", "close against its own 200-day average close", _vs_ma(200)),
    "vol_20d": Feature("20-day volatility", "how much the daily moves of the last 20 days swing, as a yearly rate", _vol(20), "plain"),
    "vol_60d": Feature("60-day volatility", "how much the daily moves of the last 60 days swing, as a yearly rate", _vol(60), "plain"),
    "off_high_252d": Feature("gap to 1-year high", "close against its highest close of the last 252 days (zero or negative)", _off_high),
    "rsi_14": Feature("RSI 14", "the 14-day RSI, 0 to 100. High means it has risen a lot lately", _rsi, "number"),
    "volume_surge_20d": Feature("20-day volume surge", "average volume of the last 20 days against the last 60", _volume_surge),
}
STEPS = [x * WEIGHT_STEP for x in range(-4, 5) if x]          # the weights an idea can use: -1.0 to 1.0 in quarters, never 0

# The grammar as a JSON Schema, for use as a model tool's input_schema. validate() is the judge; this only describes it.
SPEC_SCHEMA: dict = {
    "type": "object", "additionalProperties": False, "required": list(KEYS),
    "properties": {
        "terms": {
            "type": "array", "minItems": 1, "maxItems": MAX_TERMS,
            "description": ("What the score is made of. Each stock's score is the sum of weight x how far the stock is from its room's "
                            "average on that feature that day (a z-score). Use each feature at most once."),
            "items": {"type": "object", "additionalProperties": False, "required": ["feature", "weight"],
                      "properties": {
                          "feature": {"type": "string", "enum": list(FEATURES),
                                      "description": "One number per stock, from its daily closes and volume only. "
                                                     + " ".join(f"{k}: {f.meaning}." for k, f in FEATURES.items())},
                          "weight": {"type": "number", "enum": STEPS,
                                     "description": "Positive means a higher value is better, negative means a lower value is better. Only the "
                                                    "sizes of the weights against each other matter: halving every weight changes nothing."}}}},
        "hold": {"type": "integer", "enum": list(HOLDS), "description": "How many of the room's six stocks to buy: the ones with the highest scores."},
        "short": {"type": "boolean", "description": "Also short the same number of stocks with the lowest scores."},
        "rebalance": {"type": "string", "enum": list(REBALANCE),
                      "description": "How often the stocks are ranked again. Weekly and monthly use the last close of the week or month before."},
        "market_filter": {"type": "boolean", "description": f"Hold nothing while SPY is under its own {MARKET_WINDOW}-day average close."},
    },
}


# ---- the grammar ------------------------------------------------------------------------------------------
def _term(term) -> tuple[str, float]:
    if not isinstance(term, dict) or set(term) != {"feature", "weight"}:
        raise ValueError("each term must be exactly {\"feature\": name, \"weight\": number}")
    name, w = term["feature"], term["weight"]
    if not isinstance(name, str) or name not in FEATURES:
        raise ValueError(f"unknown feature {str(name)[:40]!r}. The features are: {', '.join(FEATURES)}")
    if isinstance(w, bool) or not isinstance(w, (int, float)) or not -1 <= w <= 1:      # the range check also refuses NaN, and a whole number too big for a float
        raise ValueError(f"the weight of {name} must be a number from -1 to 1")
    return name, math.copysign(math.floor(abs(w) / WEIGHT_STEP + 0.5) * WEIGHT_STEP, w) + 0.0      # to the nearest quarter, halves away from zero


def validate(spec) -> dict:
    """The idea in its one canonical form: terms sorted by feature, weights rounded to quarters, zero weights dropped.
    Raises ValueError with a plain message for anything outside the grammar."""
    if not isinstance(spec, dict):
        raise ValueError("an idea must be an object with the keys: " + ", ".join(KEYS))
    extra, missing = [str(k)[:40] for k in spec if k not in KEYS], [k for k in KEYS if k not in spec]
    if extra or missing:
        raise ValueError("an idea must have exactly the keys " + ", ".join(KEYS) + (f". Not allowed: {', '.join(sorted(extra)[:5])}" if extra else "")
                         + (f". Missing: {', '.join(missing)}" if missing else ""))
    terms = spec["terms"]
    if not isinstance(terms, list) or not 1 <= len(terms) <= MAX_TERMS:
        raise ValueError(f"terms must be a list of 1 to {MAX_TERMS} terms")
    pairs = [_term(x) for x in terms]
    if len({name for name, _ in pairs}) < len(pairs):
        raise ValueError("a feature can be used only once in an idea")
    kept = sorted((name, w) for name, w in pairs if w)
    if not kept:
        raise ValueError("every weight rounds to zero, so the idea ranks nothing")
    if isinstance(spec["hold"], bool) or not isinstance(spec["hold"], int) or spec["hold"] not in HOLDS:
        raise ValueError("hold must be 1, 2 or 3")
    for key in ("short", "market_filter"):
        if not isinstance(spec[key], bool):
            raise ValueError(f"{key} must be true or false")
    if not isinstance(spec["rebalance"], str) or spec["rebalance"] not in REBALANCE:
        raise ValueError("rebalance must be one of: " + ", ".join(REBALANCE))
    return {"terms": [{"feature": name, "weight": w} for name, w in kept], "hold": spec["hold"], "short": spec["short"],
            "rebalance": spec["rebalance"], "market_filter": spec["market_filter"]}


def spec_id(spec) -> str:
    """The same idea always gets the same id, however it was written down."""
    return "lab-" + hashlib.sha1(json.dumps(validate(spec), sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:8]


def ranking_key(spec) -> str:
    """The idea with its weights cut down to their smallest whole-number proportions.

    Only the sizes of the weights against each other decide which stocks come out on top: 1 x A + 0.5 x B puts the
    stocks in the same order as 0.5 x A + 0.25 x B, so both buy and short the same stocks every day. Two ideas with
    the same key are one idea written twice, and the second is a repeat even though its id is different."""
    spec = validate(spec)
    units = [round(term["weight"] / WEIGHT_STEP) for term in spec["terms"]]
    shared = math.gcd(*units)
    return json.dumps({**spec, "terms": [[term["feature"], u // shared] for term, u in zip(spec["terms"], units)]}, sort_keys=True, separators=(",", ":"))


def formula(spec: dict) -> str:
    """The score in words: '1 x 6-month return - 0.5 x 20-day volatility'."""
    parts = []
    for i, term in enumerate(spec["terms"]):
        w = term["weight"]
        sign = ("-" if w < 0 else "") if i == 0 else ("- " if w < 0 else "+ ")
        parts.append(f"{sign}{abs(w):g} x {FEATURES[term['feature']].label}")
    return " ".join(parts)


def _size(spec: dict) -> float:
    """What each position is after the book's limits when the room has all six stocks to rank."""
    return min(F.MAX_NAME, F.MAX_GROSS / (spec["hold"] * (2 if spec["short"] else 1)))


def _stocks(n: int, end: str) -> str:
    return f"the {end}-scoring stock" if n == 1 else f"the {n} {end}-scoring stocks"


def describe(spec) -> tuple[str, str, list[str]]:
    """(name, summary, rules) in plain English, in the same shape the built-in strategies describe themselves."""
    spec = validate(spec)
    n, how, size = spec["hold"], spec["rebalance"], f"{_size(spec) * 100:.0f}%"
    when = {"daily": "Every day", "weekly": "Once a week", "monthly": "Once a month"}[how]
    at = {"daily": "Every day", "weekly": "At each week's last close", "monthly": "At each month-end"}[how]
    summary = (f"{when}, buy {_stocks(n, 'highest')} in the room" + (f" and short {_stocks(n, 'lowest')}" if spec["short"] else "")
               + f", where the score is {formula(spec)}"
               + (f". Holds nothing while SPY is under its {MARKET_WINDOW}-day average." if spec["market_filter"] else "."))
    rules = [f"{at}, measure each stock against its room's average on each item in the score.",
             f"Score = {formula(spec)}.",
             (f"Buy {_stocks(n, 'highest')} and short {_stocks(n, 'lowest')}, at {size} of the room each." if spec["short"] else
              f"Buy {_stocks(n, 'highest')} at {size} of the room{' each' if n > 1 else ''}. There are no shorts."),
             ("Redo the ranking every day, so positions can change daily and trading costs add up." if how == "daily" else
              f"Trade at the next close and keep those positions until the next {how} ranking.")]
    if spec["market_filter"]:
        rules.append(f"Hold nothing while the S&P 500 fund (SPY) is under its own {MARKET_WINDOW}-day average.")
    return f"Lab idea {spec_id(spec)[4:]}", summary, rules + S.book_rules()


# ---- the idea as a strategy ---------------------------------------------------------------------------------
def scoring_row(index: pd.DatetimeIndex, day: pd.Timestamp, rebalance: str) -> int:
    """The row an idea is scored on: the latest close for daily, otherwise the last close before `day`'s week (Monday)
    or month began. -1 when the view holds no such close. It depends only on dates up to `day`."""
    if rebalance == "daily":
        return len(index) - 1
    start = day.replace(day=1) if rebalance == "monthly" else day - pd.Timedelta(days=day.weekday())
    return int(index.searchsorted(start.normalize())) - 1


def zscores(values: dict[str, float]) -> dict[str, float]:
    """How far each stock is from the room's average, in standard deviations. All zero when the room does not differ."""
    x = np.array(list(values.values()), dtype=float)
    sd = float(x.std()) if len(x) else 0.0
    if sd <= 1e-9 * max(1.0, float(np.abs(x).max()) if len(x) else 0.0):
        return {t: 0.0 for t in values}
    return {t: float((v - x.mean()) / sd) for t, v in values.items()}


class SpecStrategy(S.RuleStrategy):
    """A lab idea as a strategy. Like every strategy it is a pure function of the View: it keeps nothing between days."""
    settings: dict = {}
    grid: list[dict] = []
    activity = {"tape": ("pulling {t} closes and volume", "scoring {t} on the lab idea"), "book": ("pulling {t} risk numbers", "checking {t} risk"),
                "md": "reading the lab idea's ranking", "board": "placing {t} in the lab idea's ranking"}

    def __init__(self, spec):
        super().__init__()
        self.spec = validate(spec)
        self.id = spec_id(self.spec)
        self.name, self.summary, self._rules = describe(self.spec)
        self.terms = [(term["feature"], term["weight"]) for term in self.spec["terms"]]

    def rules(self) -> list[str]:
        return list(self._rules)

    def _features(self, view: S.View, t: str) -> dict[str, float] | None:
        """One stock's features at the scoring close, or None when it has too little history for any of them."""
        k = scoring_row(view.frames[t].index, view.date, self.spec["rebalance"])
        if k < 0:
            return None
        df = view.frames[t]
        c, v = view.close(t)[:k + 1], df["Volume"].to_numpy()[:k + 1] if "Volume" in df else np.array([])
        row = {f: FEATURES[f].fn(c, v) for f, _ in self.terms}
        return {f: float(x) for f, x in row.items()} if all(x is not None and np.isfinite(x) for x in row.values()) else None

    def table(self, view: S.View) -> dict:
        """Everything the idea works out from one view: each stock's features, how they compare with the room, the score,
        the close it was all taken at, and whether the market filter lets the room hold anything."""
        how = self.spec["rebalance"]
        feats = {t: row for t in view.tickers if (row := self._features(view, t)) is not None}
        z = {f: zscores({t: feats[t][f] for t in feats}) for f, _ in self.terms}
        scores = {t: float(sum(w * z[f][t] for f, w in self.terms)) for t in feats}
        k = scoring_row(view.frames[view.bench].index, view.date, how)
        spy = view.close(view.bench)[:k + 1]
        above = bool(k >= 0 and len(spy) >= MARKET_WINDOW and spy[-1] >= spy[-MARKET_WINDOW:].mean())
        return {"features": feats, "z": z, "scores": scores, "scored_at": str(view.frames[view.bench].index[k].date()) if k >= 0 else None,
                "market_open": above or not self.spec["market_filter"]}

    def signals(self, view: S.View) -> dict[str, float]:
        return self.table(view)["scores"]

    def each_end(self, sig: dict[str, float]) -> int:
        """How many stocks the idea takes from each end of this ranking. It is `hold`, or fewer when the room has too few
        stocks to rank: an idea that only buys needs `hold` of them, and one that also shorts needs twice that, so that
        no stock is on both sides. Zero when nothing tells the stocks apart: no ranking, no position."""
        if not sig or max(sig.values()) - min(sig.values()) < 1e-12:
            return 0
        return min(self.spec["hold"], len(sig) // 2 if self.spec["short"] else len(sig))

    def weights_from(self, sig: dict[str, float]) -> dict[str, float]:
        ranked, n = sorted(sig, key=lambda t: (-sig[t], t)), self.each_end(sig)
        w = {t: F.MAX_NAME for t in ranked[:n]}
        if self.spec["short"] and n:
            w.update({t: -F.MAX_NAME for t in ranked[-n:]})
        return w

    def weights(self, view: S.View) -> dict[str, float]:
        tab = self.table(view)
        return self.weights_from(tab["scores"]) if tab["market_open"] else {}

    def _show(self, feature: str, x: float) -> str:
        how = FEATURES[feature].show
        return f"{x:.0f}" if how == "number" else pct(x, how == "pct")

    def read(self, t: str, m: dict, sig: dict[str, float], w: float, view: S.View) -> dict:
        if t not in sig:
            return {"score": 0.0, "say": f"{t} cannot be scored yet.", "points": [f"{t} does not have the price and volume history {self.name} needs"],
                    "rows": [], "headline": "not scored", "wrong_if": "it can be scored once it has the history the idea needs"}
        tab, x, n, how = self.table(view), sig[t], len(sig), self.spec["rebalance"]
        hold = self.each_end(sig)                           # the number really taken from each end, the same one that sets the weights
        rank = sorted(sig, key=lambda k: (-sig[k], k)).index(t) + 1
        shut, both = not tab["market_open"], f" and the bottom {hold} shorted" if self.spec["short"] else ""
        terms = [(f, wt, tab["features"][t][f], tab["z"][f][t]) for f, wt in self.terms]
        points = [f"{FEATURES[f].label} {self._show(f, v)}, which is {z:+.2f} against the room and counts {wt:+g}" for f, wt, v, z in terms]
        taken = (f"The top {hold} are bought{both}" + (f". The idea asks for {self.spec['hold']}, but only {n} can be ranked" if hold < self.spec["hold"] else "")
                 if hold else "Nothing tells the stocks apart, so the room holds nothing")
        points.append(f"Score {x:+.2f}, rank {rank} of {n}. {taken}")
        points.append({"daily": "The ranking is redone every day", "weekly": f"Scored at the last close of the week before ({tab['scored_at']})",
                       "monthly": f"Scored at the last close of the month before ({tab['scored_at']})"}[how])
        if shut:
            points.append(f"SPY is under its {MARKET_WINDOW}-day average, so the room holds nothing")
        nxt = f"at the next {how} ranking"
        wrong = (f"SPY closes back over its {MARKET_WINDOW}-day average. Until then the room holds nothing" if shut else
                 f"the score tells the stocks apart {nxt}. Until then the room holds nothing" if not hold else
                 f"it drops out of the top {hold} {nxt}" if w > 0 else f"it climbs out of the bottom {hold} {nxt}" if w < 0 else
                 f"it reaches the top {hold}" + (f" or the bottom {hold}" if self.spec["short"] else "") + f" {nxt}")
        return {"score": float(np.tanh(x / sum(abs(wt) for _, wt in self.terms))),
                "say": f"{t} scores {x:+.2f} on {self.name}, #{rank} of {n} in this room." + (" SPY is under its average, so we hold nothing." if shut else ""),
                "points": points,
                "rows": [["Idea score", f"{x:+.2f}"], ["Rank in room", f"{rank} of {n}"]] + [[FEATURES[f].label, self._show(f, v)] for f, _, v, _ in terms],
                "headline": f"#{rank} of {n} on {self.name}, score {x:+.2f}" + (", held back by the market filter" if shut else ""),
                "wrong_if": wrong}


# ---- a proposer that needs no model ---------------------------------------------------------------------------
def generate(n: int) -> dict:
    """Idea number n from a fixed walk of the grammar: the same n always gives the same idea. It looks at no price and
    no result, so it cannot learn what worked. The first weight is always a full 1 or -1."""
    rng = random.Random(f"fund-floor-lab-{int(n)}")
    pick = lambda xs: xs[int(rng.random() * len(xs))]
    names = []
    for _ in range(pick([1, 1, 2, 2, 3])):
        names.append(pick([f for f in FEATURES if f not in names]))
    terms = [{"feature": f, "weight": pick([-1.0, 1.0]) if i == 0 else pick(STEPS)} for i, f in enumerate(names)]
    return validate({"terms": terms, "hold": pick(list(HOLDS)), "short": pick([False, True]), "rebalance": pick(list(REBALANCE)),
                     "market_filter": pick([False, True])})


def next_idea(state: dict) -> dict:
    """The first idea of generate()'s walk that has not been tested yet, starting at the number of ideas tested so far."""
    seen = _ids(state) | _rankings(state)
    for n in range(count(state), count(state) + 10_000):
        if spec_id(spec := generate(n)) not in seen and ranking_key(spec) not in seen:
            return spec
    raise ValueError("the walk has run out of new ideas")


# ---- the test: three rooms together, the earlier periods only ---------------------------------------------------
@dataclass
class Total:
    """One strategy over one period in all three rooms, added together."""
    nav: pd.Series
    trades: int = 0
    traded: float = 0.0
    costs: float = 0.0
    borrow: float = 0.0
    changes: int = 0          # fills that changed what is held (backtest.Run.changes), the three rooms added


def together(strats: list[S.Strategy], frames: dict[str, pd.DataFrame], start: str, end: str | None = None, **how) -> list[Total]:
    """backtest.simulate for each room, with the three value series added together the way backtest.select does."""
    rooms = [BT.simulate(strats, cfg["tickers"], cfg["style"], frames, start, end, **how) for cfg in R.ROOMS.values()]
    if not rooms[0][0].nav:
        raise ValueError(f"there are no prices between {start} and {end or 'the latest close'}")
    return [Total(sum(r[i].series() for r in rooms), *(sum(getattr(r[i], k) for r in rooms) for k in ("trades", "traded", "costs", "borrow", "changes")))
            for i in range(len(strats))]


def equal_together(frames: dict[str, pd.DataFrame], dates: pd.DatetimeIndex) -> pd.Series:
    """Each room's stocks held equally (backtest.equal_weight), the three rooms in equal amounts. No costs."""
    return sum(BT.equal_weight(frames, cfg["tickers"], dates) for cfg in R.ROOMS.values()) / len(R.ROOMS)


def cut(frames: dict[str, pd.DataFrame], end: str) -> dict[str, pd.DataFrame]:
    """The same prices with every row after `end` removed."""
    return {t: df.loc[:pd.Timestamp(end)] for t, df in frames.items()}


def numbers(nav: pd.Series, trades: int | None = None, changes: int | None = None) -> dict:
    """backtest.stats with the dates it covers, the number of paper fills when there were any to count, and the
    number of times what was held changed when that was counted."""
    out = {"start": str(nav.index[0].date()), "end": str(nav.index[-1].date()), **BT.stats(nav)}
    out = out if trades is None else {**out, "trades": int(trades)}
    return out if changes is None else {**out, "changes": int(changes)}


def by_model(proposed_by) -> bool:
    """Was this idea proposed by a model and not by the fixed walk? The server records such an idea as from Claude."""
    return "claude" in str(proposed_by or "").lower()


def prices_id(frames: dict[str, pd.DataFrame]) -> str:
    """A short hash of the closes a verdict is reached on. It changes when Yahoo restates the old prices."""
    h = hashlib.sha1()
    for t in sorted(frames):
        h.update(t.encode() + frames[t]["Close"].to_numpy(dtype="float64").round(6).tobytes())
    return h.hexdigest()[:12]


def joined(first: pd.Series, second: pd.Series) -> pd.Series:
    """Two periods' value series end to end as one, starting at 1. The second carries on from where the first ended."""
    a, b = first / first.iloc[0], second / second.iloc[0]
    return pd.concat([a, b.iloc[1:] * a.iloc[-1]])


def luck_bar(n_trials: int, years: float) -> float:
    """The best Sharpe ratio you would expect from `n_trials` worthless ideas over `years` of prices.

    Why: a worthless idea's measured Sharpe ratio is noise of about 1 / sqrt(years), and the largest of n such draws
    is about sqrt(2 * ln(n)) times that. So the more ideas are tried, the higher the bar. n counts every idea ever
    tested, kept or killed."""
    return math.sqrt(2 * math.log(max(int(n_trials), MIN_LUCK_TRIALS))) / math.sqrt(max(years, 1e-9))


def alike(a: pd.Series, b: pd.Series) -> float | None:
    """Correlation of two value series' daily returns. None when one of them never moves."""
    ra, rb = a.pct_change().dropna(), b.pct_change().dropna()
    if len(ra) < 3 or ra.std() == 0 or rb.std() == 0:
        return None
    return round(float(np.corrcoef(ra, rb)[0, 1]), 2)


def _sh(x) -> str:
    """A Sharpe ratio as text. Anything that is not a number (none could be worked out, or a damaged record) is n/a."""
    return f"{x:.2f}" if isinstance(x, (int, float)) and not isinstance(x, bool) else "n/a"


def _above(a: float | None, b: float | None) -> bool:
    return a is not None and b is not None and a > b


def _part(m: dict, key: str) -> float | None:
    """One measured Sharpe ratio, or None when this trial has no such measurement (a trial from before it existed)."""
    return m[key].get("sharpe") if isinstance(m.get(key), dict) else None


def _gate(name: str, passed: bool, detail: str) -> dict:
    return {"gate": name, "passed": bool(passed), "detail": detail}


def span(period: tuple[str, str]) -> str:
    return period[0][:4] if period[0][:4] == period[1][:4] else f"{period[0][:4]}-{period[1][:4]}"


def judge(m: dict) -> list[dict]:
    """The gates, all of them, in order. `m` holds only numbers measured on FIT and CHECK. Each comparison uses the
    rounded figures that are shown, so a verdict can be checked by eye, and a tie fails.

    The measurements added later (held_fit, held_check, held_costly, equal_both, held_both and fit's `changes`) are
    used when `m` has them. Each one only adds something an idea must also do, so no idea passes with them that
    would have failed without them."""
    fit, check, ef, ec = m["fit"]["sharpe"], m["check"]["sharpe"], m["equal_fit"]["sharpe"], m["equal_check"]["sharpe"]
    costly, late, both, bar = m["check_costly"]["sharpe"], m["check_late"]["sharpe"], m["both"]["sharpe"], m["luck_bar"]
    f, c = span(m["periods"]["fit"]), span(m["periods"]["check"])
    kept = late is not None and check is not None and check > 0 and late >= LATE_KEEP * check
    close = {k: v for k, v in m["alike"].items() if v is not None}
    worst = max(close, key=close.get) if close else None
    # The second way of holding the stocks: through the idea's own book. An idea has to beat it as well, where it was measured.
    also = lambda key: (f" It must also beat {_sh(_part(m, key))}, which is holding them equally through the same book, with its costs and risk officer."
                        if key in m else "")
    beats = lambda mine, plain, key: _above(mine, plain) and (key not in m or _above(mine, _part(m, key)))
    changes, fills = m["fit"].get("changes"), m["fit"]["trades"]
    counted = (f"{changes} of its {fills} paper fills in {f} changed what it holds. The rest were trims back to size, which are not counted. "
               f"It needs at least {MIN_TRADES}." if changes is not None else
               f"{fills} paper fills in {f}. It needs at least {MIN_TRADES}.")
    tried = f"With {m['n_trials']} idea{'' if m['n_trials'] == 1 else 's'} tried so far, luck alone would be expected to reach {_sh(bar)}."
    holding = [x for x in (_part(m, "equal_both"), _part(m, "held_both")) if x is not None]
    if holding and both is not None:                       # the bar is on the margin over holding the stocks, and never on less than zero
        base = max(holding + [0.0])
        margin = round(both - base, 2)
        lucky = _gate("luck", bar is not None and margin > bar, f"Sharpe {_sh(both)} over {f} and {c} together, against {_sh(base)} for simply holding "
                      f"the same stocks equally: a margin of {margin:.2f}. {tried} The margin has to be larger than that.")
    else:
        lucky = _gate("luck", _above(both, bar), f"Sharpe {_sh(both)} over {f} and {c} together. {tried}")
    return [
        _gate("trades", (fills if changes is None else changes) >= MIN_TRADES, counted),
        _gate("fit", beats(fit, ef, "held_fit"), f"Sharpe {_sh(fit)} after costs in {f}, against {_sh(ef)} for holding the same stocks equally."
              + also("held_fit")),
        _gate("check", beats(check, ec, "held_check"), f"Sharpe {_sh(check)} after costs in {c}, against {_sh(ec)} for holding the same stocks equally."
              + also("held_check")),
        _gate("costs", beats(costly, ec, "held_costly"), f"Sharpe {_sh(costly)} in {c} with costs {COST_TIMES} times as high, against {_sh(ec)} for holding "
                                                         "the same stocks equally." + also("held_costly")),
        _gate("late", kept, f"Sharpe {_sh(late)} in {c} when every trade is a day late, against {_sh(check)} on time. It must keep at least half."),
        lucky,
        _gate("copy", worst is None or close[worst] < COPY_LIMIT,
              (f"Its daily results in {c} are {close[worst]:.2f} alike to {S.get(worst).name}, the closest built-in strategy. The limit is {COPY_LIMIT:g}."
               if worst else f"Its value never moved in {c}, so it copies nothing.")),
    ]


def built_in_runs(frames: dict[str, pd.DataFrame], check: tuple[str, str] | None = None) -> dict[str, pd.Series]:
    """Every built-in strategy's value over CHECK, three rooms together: what the copy gate compares an idea with.
    They are the same for every idea, so the command line keeps them with the day's prices instead of redoing them."""
    check = tuple(check or CHECK)
    runs = together(list(S.STRATEGIES.values()), cut(frames, check[1]), *check)
    return {s.id: r.nav for s, r in zip(S.STRATEGIES.values(), runs)}


def evaluate(spec, frames: dict[str, pd.DataFrame], n_trials: int, proposed_by: str = DEFAULT_BY,
             fit: tuple[str, str] | None = None, check: tuple[str, str] | None = None, built_in: dict[str, pd.Series] | None = None) -> dict:
    """Test one idea on FIT and CHECK and put it through every gate. Returns the trial: the numbers, the gates and the verdict.

    `frames` is what backtest.load_history() returns. `n_trials` is how many ideas the lab has tested, this one
    included. Nothing dated after CHECK's end is ever looked at: the first thing done is to cut it off.
    `built_in` is built_in_runs() for the same prices and CHECK, when the caller already has it."""
    spec, fit, check = validate(spec), tuple(fit or FIT), tuple(check or CHECK)
    if not pd.Timestamp(fit[0]) <= pd.Timestamp(fit[1]) < pd.Timestamp(check[0]) <= pd.Timestamp(check[1]) < pd.Timestamp(BT.TEST_START):
        raise ValueError("FIT must end before CHECK starts, and CHECK must end before the holdout starts")
    frames = cut(frames, check[1])                    # first, before anything else: no later price is read on the way to a verdict
    strat, built_in = SpecStrategy(spec), built_in_runs(frames, check) if built_in is None else built_in
    pair = [strat, S.get(HELD)]                       # the idea, and holding the same stocks equally through the same book
    (on_fit, held_fit), (on_check, held_check) = together(pair, frames, *fit), together(pair, frames, *check)
    if set(built_in) != set(S.STRATEGIES) or not all(nav.index.equals(on_check.nav.index) for nav in built_in.values()):
        raise ValueError("the built-in runs are for different strategies or different days than this test")
    costly, held_costly = together(pair, frames, *check, cost_bps=BT.COST_BPS * COST_TIMES, borrow_pct=BT.BORROW_PCT * COST_TIMES)
    late = together([strat], frames, *check, lag=1)[0]
    both = joined(on_fit.nav, on_check.nav)
    equal_fit, equal_check = equal_together(frames, on_fit.nav.index), equal_together(frames, on_check.nav.index)
    years = (both.index[-1] - both.index[0]).days / 365.25
    m = {"fit": numbers(on_fit.nav, on_fit.trades, on_fit.changes), "check": numbers(on_check.nav, on_check.trades, on_check.changes),
         "equal_fit": numbers(equal_fit), "equal_check": numbers(equal_check),
         "check_costly": numbers(costly.nav, costly.trades), "check_late": numbers(late.nav, late.trades), "both": numbers(both),
         "alike": {sid: alike(on_check.nav, built_in[sid]) for sid in S.STRATEGIES},
         "n_trials": int(n_trials), "luck_bar": round(luck_bar(n_trials, years), 2), "years": round(years, 2),
         "periods": {"fit": list(fit), "check": list(check)},
         # added later: holding the same stocks equally through the idea's own book, and both holding lines over FIT and CHECK together
         "held_fit": numbers(held_fit.nav), "held_check": numbers(held_check.nav), "held_costly": numbers(held_costly.nav),
         "equal_both": numbers(joined(equal_fit, equal_check)), "held_both": numbers(joined(held_fit.nav, held_check.nav)),
         "prices_id": prices_id(frames)}
    gates = judge(m)
    failed = next((g for g in gates if not g["passed"]), None)
    f, c = span(fit), span(check)
    reason = (f"Killed by the {failed['gate']} check: {failed['detail']}" if failed else
              f"It passed all {len(gates)} checks on {f} and {c} with {int(n_trials)} idea{'' if int(n_trials) == 1 else 's'} tried so far, "
              "which is not proof it will keep working.")
    name, summary, rules = describe(spec)
    return {"id": spec_id(spec), "spec": spec, "name": name, "summary": summary, "rules": rules,
            "proposed_by": " ".join(str(proposed_by).split())[:40] or DEFAULT_BY, **m, "gates": gates,
            "verdict": "killed" if failed else "survived", "killed_by": failed["gate"] if failed else None, "reason": reason}


def holdout(spec, frames: dict[str, pd.DataFrame], start: str | None = None, n_trials: int | None = None,
            proposed_by: str | None = None) -> dict:
    """The later period for one idea, three rooms together, in the exact shape of backtest.record().

    Run it only for a survivor and only after its verdict is final. Nothing in this file reads the result back.
    `n_trials` is how many ideas had been tested when this one was kept, so the note can say it was picked out of
    that many. `proposed_by` is who proposed it: for a model the note says why this period is not a clean test."""
    strat, start = SpecStrategy(spec), start or BT.TEST_START
    run, late = together([strat], frames, start)[0], together([strat], frames, start, lag=1)[0]
    plain = together([strat], frames, start, risk=False)[0]       # the same run without the risk officer, reported beside it
    dates = run.nav.index
    picked = (f"It is one of {int(n_trials)} idea{'' if int(n_trials) == 1 else 's'} the idea lab had tested" if n_trials else
              "It is one of the ideas the idea lab tested")
    rec = BT.record(strat, run.nav, run.trades, run.traded, run.costs, run.borrow, frames[R.BENCH]["Close"].reindex(dates),
                    equal_together(frames, dates), late.nav, None, "all three rooms", plain.nav,
                    how_chosen=f"{picked}, and it was kept because of how it did on earlier prices. This later period had no say in that.")
    return {**rec, "note": rec["note"] + (MODEL_NOTE if by_model(proposed_by) else "") + HOLDOUT_NOTE}


# ---- what a proposer may see ------------------------------------------------------------------------------------
def brief(trials: list[dict], limit: int = 8) -> str:
    """What a proposer may be shown about past ideas: each spec, its FIT and CHECK numbers, and why it died.

    It is built only from the fields named in this function. A trial's holdout is never read, so no holdout number
    can reach whoever proposes the next idea. An entry that is not a trial at all is left out."""
    trials = [t for t in trials if isinstance(t, dict)]
    part = lambda t, key: t.get(key) if isinstance(t.get(key), dict) else {}
    alive = sum(1 for t in trials if t.get("verdict") == "survived")
    lines = [f"Ideas tested so far: {len(trials)}. Survived: {alive}. Killed: {len(trials) - alive}.",
             "Every idea tested raises the bar the next one has to beat, and an idea that was already tested is refused.",
             "So is a tested idea with every weight made larger or smaller by the same amount: it ranks the stocks the same way."]
    for t in trials[-limit:] if limit > 0 else []:
        lines.append(f"- {t.get('id')} from {t.get('proposed_by')}: {json.dumps(t.get('spec'), sort_keys=True)}")
        for key, equal in (("fit", "equal_fit"), ("check", "equal_check")):
            p, e = part(t, key), part(t, equal)
            if p:
                lines.append(f"  {str(p.get('start'))[:4]} to {str(p.get('end'))[:4]}: Sharpe {_sh(p.get('sharpe'))} against {_sh(e.get('sharpe'))} "
                             f"for holding the same stocks equally, return {p.get('return_pct')}%, worst drop {p.get('max_drawdown_pct')}%.")
        lines.append(f"  {str(t.get('verdict', 'no verdict')).capitalize()}. {t.get('reason', '')}".rstrip())
    return "\n".join(lines)


# ---- the saved list of every idea ever tested -----------------------------------------------------------------
def _read(path: Path) -> dict | None:
    """The saved lab as it is on disk, or None when there is no file or it is not a lab file. Every trial must be an
    object with a text id: the number of trials sets the luck bar, so an entry that is not a trial must not count as one."""
    try:
        d = BT._clean(json.loads(Path(path).read_text()))
    except (OSError, ValueError, RecursionError):
        return None
    whole = (isinstance(d, dict) and isinstance(d.get("trials"), list) and isinstance(d.get("survivors", []), list)
             and all(isinstance(t, dict) and isinstance(t.get("id"), str) for t in d["trials"]))
    return d if whole else None


def _ids(state: dict) -> set:
    return {t["id"] for t in state.get("trials", []) if isinstance(t, dict) and isinstance(t.get("id"), str)}


def _ranking(trial) -> str | None:
    """A saved trial's ranking_key, or None when its spec is missing or outside the grammar."""
    try:
        return ranking_key(trial.get("spec")) if isinstance(trial, dict) else None
    except ValueError:
        return None


def _rankings(state: dict) -> set:
    return {key for t in state.get("trials", []) if (key := _ranking(t)) is not None}


def tested_as(state: dict, spec) -> str | None:
    """The id of the earlier trial that is this same idea, or None when the idea is new. The same idea means the same
    id, or the same ranking_key: the same score with every weight scaled, which trades exactly alike."""
    sid, key = spec_id(spec), ranking_key(spec)
    return next((str(t.get("id")) for t in state.get("trials", []) if isinstance(t, dict) and (t.get("id") == sid or _ranking(t) == key)), None)


def load(path: Path) -> dict:
    """The saved lab, or an empty one when there is no readable file. Keys this code does not know are kept."""
    d = _read(path) or {}
    return {**d, "version": d.get("version", VERSION), "trials": list(d.get("trials", [])), "survivors": list(d.get("survivors", []))}


def save(path: Path, state: dict) -> None:
    """Write the lab in one step, so a reader never sees half a file. It refuses to replace a file holding a trial this
    state does not have (or a file it cannot read): the count of ideas tested sets the luck bar and must never go down."""
    path = Path(path)
    if path.exists():
        old = _read(path)
        if old is None:
            raise ValueError(f"not replacing {path}: it cannot be read as a lab file")
        if not _ids(old) <= _ids(state):
            raise ValueError(f"not replacing {path}: it holds ideas this list does not")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")       # this process's own, so two writers never share one
    tmp.write_text(json.dumps(BT._clean(state), allow_nan=False))
    tmp.replace(path)


def count(state: dict) -> int:
    """How many ideas have been tested so far, kept or killed."""
    return len(state.get("trials", []))


def add_trial(state: dict, trial: dict) -> dict:
    """Add a tested idea to the list. An idea that was already tested is refused: a repeat is not a new idea and is not
    counted. So is one that ranks every stock the same way as an earlier idea (see ranking_key)."""
    if not isinstance(trial, dict) or not isinstance(trial.get("id"), str):
        raise ValueError("a trial must be an object with a text id")
    if trial["id"] in _ids(state):
        raise ValueError(f"{trial['id']} was already tested")
    key = _ranking(trial)
    twin = next((t.get("id") for t in state.get("trials", []) if key is not None and _ranking(t) == key), None)
    if twin is not None:
        raise ValueError(f"{trial['id']} ranks every stock the same way as {twin}, which was already tested")
    state.setdefault("trials", []).append(trial)
    if trial.get("verdict") == "survived":
        state.setdefault("survivors", []).append(trial["id"])
    return state


def fingerprint() -> str:
    """Changes whenever the code that tests an idea changes, so a saved trial says which rules judged it."""
    return hashlib.sha1((BT.fingerprint() + hashlib.sha1(Path(__file__).read_bytes()).hexdigest()).encode()).hexdigest()[:12]


# ---- the command line ---------------------------------------------------------------------------------------------
def _saved(cache: Path) -> dict:
    """What the cache file holds, or nothing when there is no file yet. A file that is there but is not a price cache
    of this program is refused with ValueError, so that history() never writes over somebody else's file."""
    if not Path(cache).exists():
        return {}
    try:
        with open(cache, "rb") as f:
            saved = pickle.load(f)
    except Exception:
        saved = None
    if not (isinstance(saved, dict) and isinstance(saved.get("day"), str) and isinstance(saved.get("frames"), dict)):
        raise ValueError(f"not replacing {cache}: it is not a price cache this program wrote")
    return saved


def _saved_today(cache: Path) -> dict:
    """What the cache file holds if it was written today. Nothing when it is missing or from another day."""
    saved = _saved(cache)
    return saved if saved and saved["day"] == time.strftime("%Y-%m-%d") and R.BENCH in saved["frames"] else {}


def history(cache: Path | None = None) -> tuple[dict[str, pd.DataFrame], dict[str, pd.Series]]:
    """(prices, built_in_runs) for today. Prices are backtest.load_history(). With a `cache` file both are kept there for
    the rest of the day as a pickle, so only the first run of a day downloads anything. An older cache is replaced.
    Any other file at that path is left alone and ValueError is raised before anything is downloaded."""
    saved = _saved_today(cache) if cache is not None else {}
    made_with = [BT.fingerprint(), *CHECK]
    frames = saved.get("frames") or BT.load_history()
    runs = saved["built_in"] if saved.get("made_with") == made_with and "built_in" in saved else built_in_runs(frames)
    if cache is not None and (saved.get("made_with") != made_with or "frames" not in saved):
        cache = Path(cache)
        cache.parent.mkdir(parents=True, exist_ok=True)
        tmp = cache.with_name(f"{cache.name}.{os.getpid()}.tmp")
        with open(tmp, "wb") as f:
            pickle.dump({"day": time.strftime("%Y-%m-%d"), "frames": frames, "built_in": runs, "made_with": made_with}, f)
        tmp.replace(cache)
    return frames, runs


def report(trial: dict) -> str:
    rows = [f"{trial['id']}  {trial['name']}  (from {trial['proposed_by']}, idea number {trial['n_trials']})", trial["summary"]]
    rows += [f"  {'pass' if g['passed'] else 'FAIL'}  {g['gate']:<7} {g['detail']}" for g in trial["gates"]]
    rows.append(f"{trial['verdict'].upper()}. {trial['reason']}")
    if trial.get("holdout"):
        rows.append("Holdout, never used to decide: " + trial["holdout"]["note"])
    return "\n".join(rows)


def parse_spec(text: str) -> dict:
    """The --spec text as a valid idea. Raises ValueError with a plain message for anything else, including text that
    is not JSON and JSON nested too deeply to read."""
    try:
        return validate(json.loads(text))
    except json.JSONDecodeError as e:
        raise ValueError(f"it is not JSON ({e})") from None
    except (RecursionError, OverflowError):
        raise ValueError("it is nested too deeply to be an idea") from None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Test one strategy idea on old prices and record whether it survived. Paper only.")
    ap.add_argument("--spec", help="the idea as JSON, in the grammar of SPEC_SCHEMA. Left out: the next idea of the built-in walk")
    ap.add_argument("--by", default=DEFAULT_BY, help="who proposed it. Recorded with the trial")
    ap.add_argument("--state", required=True, help="the file that lists every idea ever tested, for example <DATA_DIR>/lab.json")
    ap.add_argument("--history", help="a file to keep today's price history in, so the next run today needs no download")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args(argv)
    path = Path(a.state).expanduser()
    if path.exists() and _read(path) is None:
        print(f"{path} cannot be read as a lab file. Nothing was tested and nothing was changed.", file=sys.stderr)
        return 3
    try:
        spec = parse_spec(a.spec) if a.spec is not None else next_idea(load(path))
    except ValueError as e:
        print(f"Not a valid idea: {e}", file=sys.stderr)
        return 2
    twin = tested_as(load(path), spec)
    if twin is not None:
        same = "was already tested" if twin == spec_id(spec) else f"ranks every stock the same way as {twin}, which was already tested"
        print(f"{spec_id(spec)} {same}. A repeat is not a new idea, so nothing was recorded.", file=sys.stderr)
        return 3
    try:
        frames, built_in = history(Path(a.history).expanduser() if a.history else None)
    except Exception as e:
        print(f"Could not load the price history, so nothing was tested: {e}", file=sys.stderr)
        return 1
    trial = evaluate(spec, frames, count(load(path)) + 1, a.by, built_in=built_in)
    if trial["verdict"] == "survived":                 # only now, with the verdict final, is the later period run
        trial["holdout"] = holdout(spec, frames, n_trials=trial["n_trials"], proposed_by=trial["proposed_by"])
    trial.update(tested_at=time.time(), code=fingerprint())
    try:
        save(path, add_trial(load(path), trial))       # read again first, so a trial saved meanwhile is not lost
    except ValueError as e:
        print(f"Nothing was recorded: {e}", file=sys.stderr)
        return 3
    if not a.quiet:
        print(report(trial))
    return 0


if __name__ == "__main__":
    sys.exit(main())
