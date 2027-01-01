"""The risk officer: looks at the target weights a strategy asks for and may shrink them. It can only ever say "smaller".

A strategy says what share of the room each stock should be. Before anything trades, review() checks two things and
may scale every target down by one number between 0 and 1:

  the volatility rule   the room's forecast yearly swing is over TARGET_VOL: scale down until it is TARGET_VOL
  the drawdown brake    the room's value is well below its own peak of the past year: cut exposure by the factor in BRAKES

  review()   the weights after both rules, with the forecast, each cut and its reason, and flags for a person to read
  RULES      the rules in plain English, for the room's rules board
  say()      one or two sentences about a review, using only numbers that are in it

What this file never does: raise a weight, turn a long into a short or a short into a long, or open a position the
strategy did not ask for. It never trades, never reads a file, the clock or the network, and never calls a model. It
is arithmetic on the view it is handed, so the live floor and the backtests get the same answer from the same input.

No hindsight: the only prices it reads are in the view, which ends at the decision close. The days it reads are the
benchmark's last VOL_DAYS + 1 days, so a row dated after the benchmark's last day is never looked at, in any stock.
`nav` and `peak` are the room's value at that same close and the highest such value of the PEAK_DAYS days up to then
(fund.Fund.book_at keeps it). Nothing later can reach it.

Bad input. A target that is not a finite number stops the review with a ValueError: there is no smaller version of it
to hand back, and passing it on would put it in the book. Messy prices and room values do not stop the room: of a
date that appears twice the last row is used; a stock with missing closes or no Close column is counted as the most
volatile stock held, and a flag says so; a room value or peak that is not a usable number means the drawdown brake
is skipped, and a flag says so.

Hand review() the strategy's own targets, once. Its answer is rounded to 4 places, so the forecast of that answer can
sit a hair (about a hundredth of a percentage point) over the limit. A cut too small to move any weight at 4 places
is not reported as a cut.

The numbers below are standard round numbers, written down before any backtest was run with them, and are not to be
adjusted after seeing results. There is one exception, stated here so nobody has to find it. The peak was first the
highest value ever, which could hold a room at half size for years: too small to climb back, so never released. That
was noticed in the 2019-2026 results. The one replacement tried was PEAK_DAYS, and it was adopted on 2006-2018 alone,
under a rule set before that run: keep it if the average Sharpe ratio of the five strategies is no worse (it was 0.62
against 0.53). So results from 2019 onward are no longer a clean test of this one rule.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:                       # only for the type hints, so this file stays plain arithmetic with nothing else loaded
    import pandas as pd

    from strategies import View

# A room's forecast yearly swing above this is scaled down to it. Why 20%: the US stock market itself has swung roughly
# 15 to 20% a year over long periods, so a room may be about as rough as the index it is compared with, and no rougher.
TARGET_VOL = 0.20
# The daily moves the forecast is made from. Why 60: about three months of trading, long enough to be a steady measure
# and short enough to notice when a quiet market turns rough.
VOL_DAYS = 60
# Room value this far below its peak: exposure is multiplied by this. Why these: 10% down is the usual line for a
# "correction" and 20% for a "bear market". Half the size at the first, a quarter at the second.
BRAKES = [(-0.10, 0.5), (-0.20, 0.25)]
# How far back the peak looks, in calendar days. Why a year: the usual "52-week high". An older high is let go, so a
# room that has been cut for a long time gets its full size back. See the note at the top for how this was chosen.
PEAK_DAYS = 365
# A one-day move bigger than this in a held stock is flagged for a person to look at. A flag, never a change. Why 25%:
# a large company almost never moves that far in a day, so it is usually a split, bad data or real news.
GAP = 0.25
YEAR = 252               # trading days in a year, to turn a daily swing into a yearly one
NO_FORECAST = "Too little price history to forecast the room's swing, so the volatility rule was skipped."
BAD_FORECAST = "The forecast of the room's swing did not come out as a number, so the volatility rule was skipped. Check the targets and prices."
BAD_VALUE = "The room's value or its peak is not a usable number, so the drawdown brake was skipped."

RULES: list[str] = [
    "Risk can only shrink a target. It never adds a position, grows one or turns a long into a short.",
    f"It forecasts the room's yearly swing from the last {VOL_DAYS} daily moves of the stocks it is about to hold.",
    f"A forecast above {TARGET_VOL:.0%} a year: every target is scaled down until the forecast is {TARGET_VOL:.0%}.",
    f"Room {-BRAKES[0][0]:.0%} below its past-year peak: targets cut to {BRAKES[0][1]:.0%}. " + " ".join(f"{-a:.0%} below: cut to {b:.0%}." for a, b in BRAKES[1:]),
    "When both apply they multiply. A stock too new to measure counts as the room's most volatile stock.",
    f"A held stock that moved more than {GAP:.0%} in a day is flagged for a person to check. The flag changes nothing.",
]


@dataclass
class Review:
    """What the risk officer did to one set of target weights, and why."""
    weights: dict[str, float]                            # after risk. Never larger than `before`, never a different sign
    before: dict[str, float]                             # what the strategy asked for
    scale: float = 1.0                                   # every target was multiplied by this. 1.0 = untouched
    forecast_vol: float | None = None                    # forecast yearly swing of `before`. None when it cannot be forecast
    forecast_vol_after: float | None = None              # the same forecast for `weights`
    drawdown: float | None = None                        # nav / peak - 1, or None when either was not given
    actions: list[dict] = field(default_factory=list)    # each cut: {"rule", "detail" (one sentence with the numbers), "scale"}
    flags: list[str] = field(default_factory=list)       # things for a person to read. A flag never changes a weight


# ---- what it is handed ------------------------------------------------------------------------------
def _number(x) -> float | None:
    """`x` as a plain float, or None when it is missing or is not a finite number."""
    try:
        y = float(x)
    except (TypeError, ValueError, OverflowError):
        return None
    return y if np.isfinite(y) else None


def _targets(weights: dict[str, float]) -> dict[str, float]:
    """The strategy's targets as plain floats. One that is not a finite number stops the review: it cannot be made smaller."""
    out = {t: _number(x) for t, x in weights.items()}
    bad = sorted(str(t) for t, x in out.items() if x is None)
    if bad:
        raise ValueError(f"Risk cannot review a target that is not a number: {', '.join(bad)}. It has no smaller version to hand back.")
    return out


# ---- the forecast -----------------------------------------------------------------------------------
def _once(index: pd.Index) -> np.ndarray:
    """True for the rows to keep so that every date appears once. Of a repeated date the last row is kept."""
    return ~index.duplicated(keep="last")


def _window(view: View) -> pd.DatetimeIndex | None:
    """The benchmark's last VOL_DAYS + 1 trading days, which give VOL_DAYS daily moves. Fewer when the view is shorter.

    These are the only days anything in this file reads. None when the view has no benchmark.
    """
    cal = view.frames.get(view.bench)
    return None if cal is None else cal.index[_once(cal.index)][-(VOL_DAYS + 1):]


def _closes(view: View, days: pd.DatetimeIndex, tickers: list[str]) -> dict[str, np.ndarray]:
    """Each stock's close on each of `days`. A day with no usable close (not listed yet, did not trade) is NaN."""
    out = {}
    for t in tickers:
        f = view.frames.get(t)
        if f is not None and "Close" in f:
            c = f["Close"][_once(f.index)].reindex(days).to_numpy(dtype=float)
            out[t] = np.where(np.isfinite(c) & (c > 0), c, np.nan)
    return out


def _moves(closes: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    """Daily moves of the stocks that have a close on every day of a full window. The rest are too new to measure."""
    return {t: c[1:] / c[:-1] - 1 for t, c in closes.items() if len(c) > VOL_DAYS and np.isfinite(c).all()}


def _most_volatile(moves: dict[str, np.ndarray], weights: dict[str, float]) -> str | None:
    """The held stock with the biggest measured swing, or None when no held stock can be measured."""
    known = sorted(t for t, w in weights.items() if w and t in moves)                        # A to Z, so ties do not depend on dict order
    return max(known, key=lambda t: float(np.var(moves[t], ddof=1))) if known else None


def _forecast(weights: dict[str, float], moves: dict[str, np.ndarray], top: str | None) -> float | None:
    """Forecast yearly swing of a room holding `weights`: how its stocks moved together over the window, times the weights.

    A held stock with no measured moves is counted as swinging exactly like `top`, the most volatile stock the strategy
    asked for, in whichever direction makes the forecast bigger. That is the cautious choice: a stock nobody can measure
    is never counted as calm, and never as a hedge. Returns None when there is no `top` to stand in for it. A sum that
    breaks (a weight or a price too large to multiply) comes back as it is, not a number, and never as "no swing".
    """
    held = sorted(t for t, w in weights.items() if w)                # A to Z, so the order of the dict cannot change the sum
    if not held:
        return 0.0
    if top is None:
        return None
    known = sorted({top, *(t for t in held if t in moves)})
    cov = np.atleast_2d(np.cov(np.array([moves[t] for t in known])))
    w = np.array([weights.get(t, 0.0) for t in known], dtype=float)
    unknown = sum(abs(weights[t]) for t in held if t not in moves)
    sides = []
    for side in ((1.0, -1.0) if unknown else (0.0,)):
        v = w.copy()
        v[known.index(top)] += side * unknown
        with np.errstate(all="ignore"):                              # a sum that overflows is reported by review(), not warned about here
            sides.append(float(v @ cov @ v))
    worst = float(np.max(sides))                                     # np.max keeps a NaN, where the built-in max would hide it
    return float(np.sqrt(np.clip(worst, 0.0, None) * YEAR))          # the clip only removes a rounding speck below zero


def _gap_flags(days: pd.DatetimeIndex, closes: dict[str, np.ndarray]) -> list[str]:
    """One flag per held stock that moved more than GAP between the closes of two days next to each other in the window.

    It needs only two closes, so it also runs when the window is too short to forecast. A change across days with no
    close is not a one-day move and is not counted: that stock is already flagged as having too little history.
    """
    out = []
    for t in sorted(closes):
        r = closes[t][1:] / closes[t][:-1] - 1                       # not a number wherever either day has no close
        big = np.flatnonzero(np.abs(r) > GAP)
        if len(big):
            k = int(big[np.argmax(np.abs(r[big]))])
            size, day = f"{r[k] * 100:+.1f}%", days[k + 1].date()
            what = (f"{t} moved {size} in one day on {day}, more than {GAP:.0%}." if len(big) == 1 else
                    f"{t} moved more than {GAP:.0%} in a day on {len(big)} days, the biggest {size} on {day}.")
            out.append(what + " Check for a split, bad data or news. Risk changed nothing because of it.")
    return out


# ---- the two rules ----------------------------------------------------------------------------------
def _drawdown(nav: float | None, peak: float | None) -> float | None:
    """How far the room is below the peak it is handed, as nav / peak - 1. None when either is missing or is not a usable number."""
    now, top = _number(nav), _number(peak)
    return None if now is None or top is None or top <= 0 else now / top - 1


def _brake(drawdown: float | None) -> tuple[float, float] | None:
    """The deepest brake line the room has reached, as (line, factor). Exactly on a line counts as reached."""
    hit = [b for b in BRAKES if drawdown is not None and round(drawdown, 9) <= b[0]]
    return min(hit) if hit else None


def _shrink(before: dict[str, float], scale: float) -> dict[str, float]:
    """Every weight times `scale`, rounded to 4 places like fund.apply_limits. Rounding may never make a weight bigger."""
    if scale >= 1.0:
        return dict(before)
    out = {}
    for t, x in before.items():
        y = round(x * scale, 4) + 0.0                                # + 0.0 turns a rounded "-0.0" into plain 0.0
        out[t] = y if abs(y) <= abs(x) else x
    return out


def review(weights: dict[str, float], view: View, nav: float | None = None, peak: float | None = None) -> Review:
    """Check a strategy's target weights and return them the same or smaller.

    `weights` are the strategy's own targets. Raises ValueError if one of them is not a finite number. `view` must
    already end at the decision close. `nav` is the room's value at that close and `peak` the highest such value of the
    past year. Leave either out (None) and the drawdown brake is skipped. Give both and one is not a usable number (not finite,
    or a peak that is not above zero): the brake is skipped and a flag says so.
    """
    before = _targets(weights)
    held = sorted(t for t, x in before.items() if x)
    dd = _drawdown(nav, peak)
    scale, actions = 1.0, []
    flags = [BAD_VALUE] if dd is None and nav is not None and peak is not None else []
    if not held:                                                     # nothing to hold is nothing to shrink
        return Review(dict(before), before, 1.0, 0.0, 0.0, dd, actions, flags)
    days = _window(view)
    closes = _closes(view, days, held) if days is not None else {}
    moves = _moves(closes)
    top = _most_volatile(moves, before)
    vol = _forecast(before, moves, top)
    if vol is None:
        flags.append(NO_FORECAST)
    elif not np.isfinite(vol):
        vol = None
        flags.append(BAD_FORECAST)
    elif vol > TARGET_VOL:
        s = TARGET_VOL / vol
        actions.append({"rule": "volatility", "scale": s, "detail": f"Forecast swing {_swing(vol)} a year is over the "
                        f"{TARGET_VOL:.0%} limit, so every target is cut to {_share(s)} of its size."})
        scale *= s
    brake = _brake(dd)
    if brake:
        actions.append({"rule": "drawdown", "scale": brake[1], "detail": f"The room is {-dd * 100:.1f}% below its past-year peak, which reaches the "
                        f"{-brake[0]:.0%} line, so every target is cut to {brake[1]:.0%} of its size."})
        scale *= brake[1]
    new = [t for t in held if t not in moves]
    if new and top:
        flags.append(f"Too little price history for {', '.join(new)}: counted as swinging like {top}, the most volatile stock held.")
    if days is not None:
        flags += _gap_flags(days, closes)
    after = _shrink(before, scale)
    if after == before:                                              # a cut too small to move any weight at 4 places is not a cut
        scale, actions = 1.0, []
    return Review(after, before, scale, vol, None if vol is None else _forecast(after, moves, top), dd, actions, flags)


# ---- in words ---------------------------------------------------------------------------------------
def _share(scale: float) -> str:
    """A cut as a whole percentage. A cut too small to show that way gets one decimal, so it never reads as 100%."""
    return f"{scale * 100:.0f}%" if scale < 0.995 else f"{min(scale * 100, 99.9):.1f}%"


def _swing(vol: float) -> str:
    """A yearly swing as a percentage with one decimal. One just over the limit gets two, so it never reads as the limit itself."""
    one = f"{vol * 100:.1f}%"
    return f"{vol * 100:.2f}%" if vol > TARGET_VOL and one == f"{TARGET_VOL * 100:.1f}%" else one


def say(review: Review) -> str:
    """One or two plain sentences about a review. Every number in them is in the review, or is the fixed limit."""
    why, notes = [], len(review.flags)
    for a in review.actions:
        if a["rule"] == "volatility":
            why.append(f"forecast swing {_swing(review.forecast_vol)} a year against a {TARGET_VOL:.0%} limit")
        elif a["rule"] == "drawdown":
            why.append(f"the room is {-review.drawdown * 100:.1f}% below its past-year peak")
    if why:
        lead = f"Risk cut the room to {_share(review.scale)} of its targets: {' and '.join(why)}."
    elif not any(review.before.values()):
        lead = "Risk has no objection: the room holds nothing."
    elif review.forecast_vol is None:
        lead = "Risk could not forecast the room's swing, so it changed nothing."
        notes -= sum(f in (NO_FORECAST, BAD_FORECAST) for f in review.flags)                 # the lead already says what those flags say
    else:
        lead = f"Risk has no objection: forecast swing {review.forecast_vol * 100:.1f}% a year."
    return lead + (f" It left {notes} note{'s' if notes > 1 else ''} for a person to check." if notes else "")
