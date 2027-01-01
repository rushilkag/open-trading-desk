"""The strategies a room can run. The live floor (app.py) and the backtests (backtest.py) call the same code here.

Every strategy has one job: look at prices up to a close and say what share of the room each stock should be.

  make_view()         cuts the history a strategy is allowed to see: rows up to the decision close, nothing later
  Strategy.weights()  signed target weight per stock (+ long, - short, 0 none), before the book's limits
  final_weights()     those weights through fund.apply_limits() and then past the risk officer (risk.review)
  Strategy.decide()   the final weights, the risk officer's review, and what each desk says and shows about them
  STRATEGIES          the ones the owner can pick from. DEFAULT is the floor's original rules

A weight goes strategy -> the book's limits -> the risk officer, and only then is anything said about it. Every size
a desk mentions is the final one, so the talk cannot describe a position the book does not trade. The risk officer
can only shrink a target: a stock the strategy left at zero stays at zero.

No hindsight: decide() is handed a view that ends at the decision close, and `book`, the room's value at that same
close and its highest such value so far (fund.Fund.book_at). Nothing later can reach a weight or a word.

Nothing here trades, and nothing here calls a model. fund.py does the paper fills and enforces the limits again.

The `settings` of each strategy were chosen on 2006-2018 only, by `python backtest.py --select`, from the short
list in its `grid`. Results are reported on 2019 onward, which had no say in the choice. They were chosen before the
risk officer existed and have not been changed since. `--select` now runs with it on and marks where its pick differs.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

import fund as F
import research as R
import risk as K

LOOKBACK = 400        # rows of history a strategy is handed, live and in backtests alike
MIN_ROWS = 280        # a stock needs this many closes before a strategy will touch it (a year, plus a month to skip)
SLOT = 0.15           # six names at this size use the room's whole 90% limit
DEFAULT = "house"
LIMITS_RULE = "Limits: at most 18% of the room in one stock and 90% in total. Decided on the last full close."
RISK_ON = True        # the risk officer reviews every decision. A backtest passes risk=False to decide() to show the result without it
RISK_RULE = (f"Risk officer: targets are cut if forecast swing tops {K.TARGET_VOL:.0%} a year or the room is "
             f"{-K.BRAKES[0][0]:.0%} below its past-year peak.")
pct = R.pct


def book_rules() -> list[str]:
    """The lines every strategy's rules end with: the book's limits, then the risk officer while it is switched on."""
    return [LIMITS_RULE, RISK_RULE] if RISK_ON else [LIMITS_RULE]


@dataclass
class View:
    """What a strategy may look at: each stock's rows up to and including the decision close."""
    tickers: list[str]                                   # the room's stocks with enough history to judge
    frames: dict[str, pd.DataFrame]                      # ticker (and the benchmark) -> Close and Volume
    info: dict[str, dict] = field(default_factory=dict)  # company figures. Always empty in a backtest
    style: str = ""
    bench: str = R.BENCH

    @property
    def date(self) -> pd.Timestamp:
        return self.frames[self.bench].index[-1]

    def close(self, t: str) -> np.ndarray:
        return self.frames[t]["Close"].to_numpy()


def make_view(frames: dict[str, pd.DataFrame], tickers: list[str], info: dict | None = None, style: str = "",
              bench: str = R.BENCH) -> View:
    """`frames` must already end at the decision close. Stocks that are too new, or did not trade that day, are left out."""
    cut = {t: frames[t].iloc[-LOOKBACK:] for t in [*tickers, bench] if t in frames}
    day = cut[bench].index[-1]
    ok = [t for t in tickers if t in cut and len(cut[t]) >= MIN_ROWS and cut[t].index[-1] == day]
    return View(ok, cut, {t: (info or {}).get(t) or {} for t in ok}, style, bench)


@dataclass
class Decision:
    weights: dict[str, float]                            # final: after the book's limits and the risk officer
    theses: dict[str, dict] = field(default_factory=dict)  # per stock: the call, and what each desk says and shows
    risk: K.Review | None = None                         # what the risk officer did and why. None when it is switched off


def _is_number(x) -> bool:
    try:
        return bool(np.isfinite(float(x)))
    except (TypeError, ValueError, OverflowError):
        return False


class Refused(ValueError):
    """A strategy's targets could not be reviewed. Whoever asked keeps what the room holds and does not trade."""


def final_weights(view: View, asked: dict[str, float], book: dict | None = None, risk: bool | None = None) -> tuple[dict[str, float], K.Review | None]:
    """A strategy's weights as the book will trade them: through the book's limits, then past the risk officer.

    `book` is {"nav", "peak"}: the room's value at the decision close and its highest such value of the past year, from
    fund.Fund.book_at(). With None there is no drawdown to brake on and only the volatility rule runs. `risk` False
    skips the risk officer, True runs it, and None leaves it to the RISK_ON switch.

    Raises Refused when a target is not a finite number: the limits would turn it into a full position.
    """
    bad = sorted(str(t) for t, x in asked.items() if not _is_number(x))
    if bad:
        raise Refused(f"The strategy's target for {', '.join(bad)} is not a number, so the room does not trade.")
    w = F.apply_limits({**{t: 0.0 for t in view.tickers}, **asked})
    if not (RISK_ON if risk is None else risk):
        return w, None
    try:
        review = K.review(w, view, (book or {}).get("nav"), (book or {}).get("peak"))
    except ValueError as e:
        raise Refused(str(e)) from e
    return review.weights, review


def note_cuts(theses: dict[str, dict], review: K.Review | None) -> dict[str, dict]:
    """Add to each thesis what the strategy asked for before risk, and where risk cut it, have the MD's desk say so."""
    for t, th in theses.items():
        w = th.get("weight", 0.0)
        asked = review.before.get(t, w) if review else w
        th["weight_before_risk"] = asked
        md = th.get("desk", {}).get("md")
        if md and asked != w:
            cut = f"The strategy asked for {abs(asked) * 100:.1f}% and the risk officer cut it to {abs(w) * 100:.1f}%."
            md["say"] = f"{md['say']} {cut}"
            md["lines"] = md["lines"] + [cut]
            md["rows"] = md["rows"] + [["Before risk", f"{asked * 100:+.1f}% of the room"]]
    return theses


class Strategy:
    id = name = summary = ""
    settings: dict = {}                  # what the live floor runs
    grid: list[dict] = []                # the candidates backtest.py chooses between, on the earlier period only
    uses_company_figures = False         # True means it cannot be fully backtested
    activity = {"tape": ("pulling the {t} tape", "charting {t}"), "book": ("pulling {t} risk numbers", "checking {t} risk"),
                "md": "reading up on {t}", "board": "going through {t} at the board"}

    def __init__(self, **settings):
        if set(settings) - set(self.settings):
            raise ValueError(f"unknown settings for {self.id}: {sorted(set(settings) - set(self.settings))}")
        self.s = {**self.settings, **settings}

    def rules(self) -> list[str]:
        raise NotImplementedError

    def weights(self, view: View) -> dict[str, float]:
        raise NotImplementedError

    def explain(self, view: View, weights: dict[str, float]) -> dict[str, dict]:
        raise NotImplementedError

    def decide(self, view: View, explain: bool = True, book: dict | None = None, risk: bool | None = None) -> Decision:
        """The room's final weights at this view's close, and the talk about them. See final_weights() for `book` and `risk`."""
        w, review = final_weights(view, self.weights(view), book, risk)
        return Decision(w, note_cuts(self.explain(view, w), review) if explain else {}, review)

    def describe(self) -> dict:
        return {"id": self.id, "name": self.name, "summary": self.summary, "rules": self.rules()}


def _desk(th: dict, tape: dict, book: dict, md_say: str, md_rows: list) -> dict:
    """What the three kinds of desk say and put on screen for one stock. app.py shows it and never rewrites a number.
    `stand` is where the book desk's numbers leave it against the tape desk: agree, differ, flag (a risk warning) or clear."""
    return {"tape": {"say": tape["say"], "lines": tape["points"], "rows": tape["rows"]},
            "book": {"say": book["say"], "lines": book["points"], "rows": book["rows"], "stand": book["stand"]},
            "md": {"say": md_say, "lines": [th["headline"], f"Wrong if: {th['wrong_if']}", f"Risk: {th['risk']}"], "rows": md_rows}}


# ---- the default: the floor's original rules --------------------------------------------------------
class House(Strategy):
    id, name = "house", "House rules"
    summary = "The floor's original rules: a trend score and a value score per stock, cut back for risk, sized by conviction."
    uses_company_figures = True
    activity = {"tape": ("pulling the {t} tape", "charting {t} against its averages"),
                "book": ("pulling {t} filings", "checking {t} valuation and risk"),
                "md": "reading up on {t}", "board": "debating {t} at the board"}

    def rules(self) -> list[str]:
        return ["Trend score: 12-1 momentum, the 50- and 200-day averages, and 3 months against the S&P 500.",
                "Value score: P/E against the room, revenue growth, and how stretched the price is (RSI).",
                "The call is 55% trend and 45% value, cut back when the stock is volatile.",
                "A score of +0.22 or more is LONG, -0.22 or less is SHORT, anything between is WATCH with no position.",
                "Size is 4% of the room plus 2.5% per conviction point (1 to 5), tilted by the room's style.",
                *book_rules()]

    def _theses(self, view: View) -> dict[str, dict]:
        m = {t: R.metrics(view.frames[t], view.frames[view.bench]) for t in view.tickers}
        out = {}
        for t in view.tickers:
            tr, va, ri = R.trend_note(t, m[t], m), R.value_note(t, m[t], view.info[t], view.info), R.risk_note(t, m[t])
            out[t] = R.thesis(t, m[t], view.info[t], tr, va, ri)
        return out

    def weights(self, view: View) -> dict[str, float]:
        return F.room_weights(self._theses(view), view.style)

    def decide(self, view: View, explain: bool = True, book: dict | None = None, risk: bool | None = None) -> Decision:
        theses = self._theses(view)
        w, review = final_weights(view, F.room_weights(theses, view.style), book, risk)
        if not explain:
            return Decision(w, risk=review)
        for t, th in theses.items():
            tr, va, ri = th["notes"]["trend"], th["notes"]["value"], th["notes"]["risk"]
            tape = {**tr, "rows": [["Trend score", f"{tr['score']:+.2f}"]]}
            book = {"say": f"{va['say']}. Risk is {ri['level']}.", "points": va["points"] + ri["points"],
                    "rows": [["Value score", f"{va['score']:+.2f}"], ["Risk", ri["level"]]],
                    "stand": "agree" if (tr["score"] > 0) == (va["score"] > 0) else "differ"}
            head = th["headline"].split(": ", 1)[-1]
            th.update(weight=w[t], strategy=self.id)
            th["desk"] = _desk(th, tape, book, f"{th['stance']} {t}, conviction {th['conviction']}/5. {head[:1].upper() + head[1:]}.",
                               [["Call", th["stance"]], ["Conviction", f"{th['conviction']}/5"], ["Score", f"{th['score']:+.2f}"],
                                ["Target", f"{w[t] * 100:+.1f}% of the room"]])
        return Decision(w, note_cuts(theses, review), review)


# ---- rule strategies: prices only -------------------------------------------------------------------
class RuleStrategy(Strategy):
    """A strategy whose weights come from one number per stock (`signals`). Everything said about a call is built from
    that same number, so the talk cannot drift from the trade."""

    def signals(self, view: View) -> dict[str, float]:
        raise NotImplementedError

    def weights_from(self, sig: dict[str, float]) -> dict[str, float]:
        raise NotImplementedError

    def read(self, t: str, m: dict, sig: dict[str, float], w: float, view: View) -> dict:
        """The tape desk's reading of one stock: score, say, points, rows, headline, wrong_if."""
        raise NotImplementedError

    def weights(self, view: View) -> dict[str, float]:
        return self.weights_from(self.signals(view))

    def explain(self, view: View, weights: dict[str, float]) -> dict[str, dict]:
        sig, out = self.signals(view), {}
        for t in view.tickers:
            m, w = R.metrics(view.frames[t], view.frames[view.bench]), weights.get(t, 0.0)
            risk, r = R.risk_note(t, m), self.read(t, m, sig, w, view)
            stance = "LONG" if w > 0 else "SHORT" if w < 0 else "WATCH"
            name = view.info[t].get("shortName", t)
            tape = {"role": "trend", "score": round(float(r["score"]), 2), "say": r["say"], "points": r["points"], "rows": r["rows"]}
            book = {"role": "value", "score": 0.0, "say": f"{risk['say']}. The rule sets the size, so this is a check and not a vote.",
                    "points": risk["points"] + [f"{self.name} does not use valuation or company figures"],
                    "rows": [["Risk", risk["level"]], ["Volatility", pct(m["vol"], False)]],
                    "stand": "flag" if risk["level"] == "high" else "clear"}
            th = {"ticker": t, "name": name, "stance": stance, "score": round(float(r["score"]), 2),
                  "conviction": int(min(5, max(1, round(abs(w) / F.MAX_NAME * 5)))), "headline": f"{name}: {r['headline']}",
                  "for": r["points"][:2] if r["score"] > 0 else [], "wrong_if": r["wrong_if"], "risk": risk["level"],
                  "against": (r["points"][:2] if r["score"] <= 0 else []) + ([risk["points"][0]] if risk["level"] != "low" else []),
                  "price": round(m["price"], 2), "as_of": m["date"], "ret_3m": round(m["ret_3m"], 4),
                  "notes": {"trend": tape, "value": book, "risk": risk}, "market_cap": view.info[t].get("marketCap"),
                  "weight": w, "strategy": self.id}
            head = r["headline"][:1].upper() + r["headline"][1:]
            say = f"{stance} {t} at {abs(w) * 100:.0f}% of the room. {head}." if w else f"No position in {t}. {head}."
            th["desk"] = _desk(th, tape, book, say, [["Call", stance], ["Target", f"{w * 100:+.1f}% of the room"], ["Strategy", self.name]])
            out[t] = th
        return out


def _ends(ranked: list[str], n: int = 2) -> int:
    """How many names to take from each end of a ranking: two, or fewer when the room is short of rankable stocks."""
    return n if len(ranked) >= 2 * n else len(ranked) // 2


class Momentum(RuleStrategy):
    id = "momentum"
    settings = {"months": 6, "short": False}          # chosen on 2006-2018: Sharpe 0.52, against 0.51 for 12 months (0.62 and 0.53 with risk on)
    grid = [{"months": m, "short": s} for m in (6, 12) for s in (False, True)]
    activity = {"tape": ("pulling a year of {t} closes", "ranking {t} on momentum"), "book": ("pulling {t} risk numbers", "checking {t} risk"),
                "md": "reading the momentum ranking", "board": "placing {t} in the ranking"}

    @property
    def name(self) -> str:
        return f"{self.s['months']}-1 momentum"

    @property
    def summary(self) -> str:
        return (f"Once a month, buy the two stocks in the room that rose most over {self.s['months']} months, ignoring the latest month"
                + (", and short the two that rose least." if self.s["short"] else "."))

    def rules(self) -> list[str]:
        k = self.s["months"]
        return [f"At each month-end, rank the room's six stocks by their {k}-month return, leaving out the most recent month.",
                "Buy the top two at 18% of the room each.",
                "Short the bottom two at 18% each." if self.s["short"] else "Hold nothing else. There are no shorts.",
                "Keep those positions until the next month-end ranking.",
                *book_rules()]

    def signals(self, view: View) -> dict[str, float]:
        month, out = view.date.replace(day=1).normalize(), {}
        for t in view.tickers:
            c = view.close(t)
            k = int(view.frames[t].index.searchsorted(month)) - 1          # the last close of the previous month
            lo = k - 21 * self.s["months"]
            if lo >= 0:
                out[t] = float(c[k - 21] / c[lo] - 1)
        return out

    def weights_from(self, sig: dict[str, float]) -> dict[str, float]:
        ranked = sorted(sig, key=sig.get, reverse=True)
        n = _ends(ranked)
        w = {t: F.MAX_NAME for t in ranked[:n]}
        if self.s["short"] and n:
            w.update({t: -F.MAX_NAME for t in ranked[-n:]})
        return w

    def read(self, t: str, m: dict, sig: dict[str, float], w: float, view: View) -> dict:
        if t not in sig:
            return {"score": 0.0, "say": f"{t} is too new to rank.", "points": [f"{t} has too little history for {self.name}"], "rows": [],
                    "headline": "too new to rank", "wrong_if": "it can be ranked once it has enough history"}
        x, n = sig[t], len(sig)
        rank = sorted(sig, key=sig.get, reverse=True).index(t) + 1
        both = " and the bottom two shorted" if self.s["short"] else ""
        return {"score": np.tanh(x / 0.30), "say": f"{t} {self.name} is {pct(x)}, #{rank} of {n} in this room.",
                "points": [f"{self.s['months']}-month return to the last month-end, skipping the latest month: {pct(x)}",
                           f"Rank {rank} of {n} in the room. The top two are bought{both}",
                           "The ranking is redone once a month, on the first close after a month-end"],
                "rows": [[self.name, pct(x)], ["Rank in room", f"{rank} of {n}"]],
                "headline": f"#{rank} of {n} on {self.name}, {pct(x)}",
                "wrong_if": ("it drops out of the top two at the next monthly ranking" if w > 0 else
                             "it climbs out of the bottom two at the next monthly ranking" if w < 0 else
                             "it reaches the top two" + (" or the bottom two" if self.s["short"] else "") + " at the next monthly ranking")}


class Trend(RuleStrategy):
    id = "trend"
    settings = {"window": 200, "short": False}        # chosen on 2006-2018: Sharpe 0.87 (0.86 with risk on, against 0.84 for 50 days)
    grid = [{"window": n, "short": s} for n in (50, 100, 200) for s in (False, True)]
    activity = {"tape": ("pulling the {t} tape", "checking {t} against its average"), "book": ("pulling {t} risk numbers", "checking {t} risk"),
                "md": "reading the trend sheet", "board": "checking which side of the line {t} is on"}

    @property
    def name(self) -> str:
        return f"{self.s['window']}-day trend"

    @property
    def summary(self) -> str:
        return (f"Hold each stock while it is above its {self.s['window']}-day average price, and "
                + ("short it while it is below." if self.s["short"] else "hold cash instead while it is below."))

    def rules(self) -> list[str]:
        n = self.s["window"]
        return [f"Every day, compare each stock's close with its average close over the last {n} trading days.",
                "Above the average: hold it at 15% of the room.",
                "Below the average: short it at 15% of the room." if self.s["short"] else "Below the average: sell it and hold cash.",
                "Each stock is judged on its own, so the room can be anywhere from all cash to fully invested.",
                *book_rules()]

    def signals(self, view: View) -> dict[str, float]:
        n = self.s["window"]
        return {t: float(c[-1] / c[-n:].mean() - 1) for t in view.tickers if len(c := view.close(t)) >= n}

    def weights_from(self, sig: dict[str, float]) -> dict[str, float]:
        return {t: SLOT if x > 0 else -SLOT if self.s["short"] else 0.0 for t, x in sig.items()}

    def read(self, t: str, m: dict, sig: dict[str, float], w: float, view: View) -> dict:
        n, x = self.s["window"], sig[t]
        ma, side = m["price"] / (1 + x), "above" if x > 0 else "below"
        return {"score": np.tanh(x / 0.10), "say": f"{t} closed {pct(abs(x), False)} {side} its {n}-day average.",
                "points": [f"Close {m['price']:,.2f} against a {n}-day average of {ma:,.2f}, {pct(x)}",
                           f"The rule asks for 15% above the average and {'a 15% short' if self.s['short'] else 'cash'} below it",
                           f"3-month return {pct(m['ret_3m'])}"],
                "rows": [[f"Against {n}-day average", pct(x)], [f"{n}-day average", f"${ma:,.2f}"]],
                "headline": f"{pct(abs(x), False)} {side} its {n}-day average",
                "wrong_if": f"a daily close {'under' if x > 0 else 'back over'} the {n}-day average ({ma:,.2f})"}


class Reversion(RuleStrategy):
    id = "reversion"
    # Chosen on 2006-2018: Sharpe 0.16. Every version with shorts lost money. With the risk officer on it scores 0.05 and
    # 3 days scores 0.06, which is noise, so --select now marks 3 days. Kept at 10: a change is the owner's call, not a tweak.
    settings = {"days": 10, "short": False}
    grid = [{"days": d, "short": s} for d in (3, 5, 10) for s in (False, True)]
    activity = {"tape": ("pulling this week's {t} closes", "ranking {t} on its latest drop"), "book": ("pulling {t} risk numbers", "checking {t} risk"),
                "md": "reading the reversal ranking", "board": "placing {t} among the week's losers and winners"}

    @property
    def name(self) -> str:
        return f"{self.s['days']}-day reversal"

    @property
    def summary(self) -> str:
        return (f"Every day, buy the two stocks in the room that fell most over the last {self.s['days']} trading days, betting on a bounce"
                + (", and short the two that rose most." if self.s["short"] else "."))

    def rules(self) -> list[str]:
        d = self.s["days"]
        return [f"Every day, rank the room's six stocks by their return over the last {d} trading days.",
                "Buy the two weakest at 18% of the room each, betting they bounce.",
                "Short the two strongest at 18% each, betting they give some back." if self.s["short"] else "Hold nothing else. There are no shorts.",
                "Redo the ranking every day, so positions often last only a few days and trading costs add up.",
                *book_rules()]

    def signals(self, view: View) -> dict[str, float]:
        d = self.s["days"]
        return {t: float(c[-1] / c[-1 - d] - 1) for t in view.tickers if len(c := view.close(t)) > d}

    def weights_from(self, sig: dict[str, float]) -> dict[str, float]:
        ranked = sorted(sig, key=sig.get)                                    # weakest first
        n = _ends(ranked)
        w = {t: F.MAX_NAME for t in ranked[:n]}
        if self.s["short"] and n:
            w.update({t: -F.MAX_NAME for t in ranked[-n:]})
        return w

    def read(self, t: str, m: dict, sig: dict[str, float], w: float, view: View) -> dict:
        d, x, n = self.s["days"], sig[t], len(sig)
        rank = sorted(sig, key=sig.get).index(t) + 1
        where = "one of the two weakest" if w > 0 else "one of the two strongest" if w < 0 else "not at either end"
        return {"score": np.tanh(-x / 0.05), "say": f"{t} is {pct(x)} over {d} days, {where} in this room.",
                "points": [f"{d}-day return {pct(x)}, rank {rank} of {n} counting from the weakest",
                           "The two weakest are bought" + (" and the two strongest shorted" if self.s["short"] else ""),
                           f"RSI 14 is {m['rsi']:.0f} and the 1-month return is {pct(m['ret_1m'])}"],
                "rows": [[f"{d}-day return", pct(x)], ["Rank, weakest first", f"{rank} of {n}"]],
                "headline": f"{where} over {d} days at {pct(x)}" + (", bought for a bounce" if w > 0 else ", shorted for a pullback" if w < 0 else ""),
                "wrong_if": ("it keeps falling. The room sells once it is no longer one of the two weakest" if w > 0 else
                             "it keeps rising. The room covers once it is no longer one of the two strongest" if w < 0 else
                             f"it becomes one of the two weakest{' or strongest' if self.s['short'] else ''} over {d} days")}


class EqualWeight(RuleStrategy):
    id, name = "equal", "Equal-weight hold"
    summary = "Hold all six stocks in equal amounts and do nothing clever. The plain comparison for every other strategy."
    activity = {"tape": ("pulling the {t} tape", "updating the {t} chart"), "book": ("pulling {t} risk numbers", "checking {t} risk"),
                "md": "checking the room is evenly spread", "board": "confirming the {t} holding"}

    def rules(self) -> list[str]:
        return ["Hold each of the room's six stocks at 15% of the room, which uses the whole 90% limit.",
                "Never short and never sell on a signal.",
                "Trade only to bring each holding back to 15% after prices move.",
                *book_rules()]

    def signals(self, view: View) -> dict[str, float]:
        return {t: 1.0 for t in view.tickers}

    def weights_from(self, sig: dict[str, float]) -> dict[str, float]:
        return {t: SLOT for t in sig}

    def read(self, t: str, m: dict, sig: dict[str, float], w: float, view: View) -> dict:
        return {"score": 0.5, "say": f"{t} is {pct(m['ret_3m'])} in 3 months. We hold it either way.",
                "points": [f"3-month return {pct(m['ret_3m'])}, 12-month return {pct(m['ret_12m'])}",
                           "The rule asks for all six stocks at 15% each whatever the chart says",
                           f"Price is {pct(m['vs_ma200'])} against its 200-day average"],
                "rows": [["3-month return", pct(m["ret_3m"])], ["12-month return", pct(m["ret_12m"])]],
                "headline": f"held at {abs(w) * 100:.0f}% like the other five" if w else "not held: the target was cut to nothing",
                "wrong_if": "nothing. This strategy holds all six whatever happens"}


STRATEGIES: dict[str, Strategy] = {s.id: s for s in (House(), Momentum(), Trend(), Reversion(), EqualWeight())}


def get(sid: str) -> Strategy:
    return STRATEGIES[sid]


def menu() -> list[dict]:
    return [{"id": s.id, "name": s.name, "summary": s.summary} for s in STRATEGIES.values()]
