"""Scorecards: the fund's memory of who called what, and whether they were right.

A room makes the same calls on the same close over and over all day. The ledger here writes each call down once, per
room, stock and decision close, and scores it when later closes exist. It also keeps the fund's track record: one row
per market date.

  Ledger.record_calls()  write down the calls a room made on one close. The last version before scoring is the one kept
  Ledger.score()         score every call that now has a later close: 1, 5 and 21 trading days after the decision
  Ledger.card()          one person's record: right, wrong, passes, hit rate, basis points, streak, last five calls
  Ledger.memory()        the same record as two or three plain sentences, for a prompt or a monitor
  Ledger.room_record()   a room's calls split by the strategy that made them
  Ledger.names()         every name with a call on record, so a new hire can be given one that has no card yet
  Ledger.record_day()    one row of the fund's track record. Ledger.track() lists them, Ledger.performance() sums them up
  Ledger.restate()       after a split or a dividend: put open calls and SPY's closes in the restated prices (see below)
  Ledger.to_dict()       / Ledger.from_dict() / Ledger.save() keep it in one JSON file, written whole or not at all

What "right" means. A call made on close D is judged on the move from the price it was made at to the first close
dated after D. A person is a name in a role in a room, and each role answers for something different:

  md      the call. LONG and the stock rose, or SHORT and it fell, is right. WATCH is a pass: not right, not wrong.
  tape    the read. The sign of the tape score against the direction of the move. A score of zero is a pass.
  book    the check. "agree" and "clear" back the tape read and are right when it was right. "differ" and "flag"
          doubt it and are right when it was wrong. If the tape had no read, the book's check is a pass too.
  long    only the calls the room went long on (weight above zero). Right when the stock rose.
  short   only the calls the room went short on (weight below zero). Right when the stock fell.

A stock that closed exactly where it was called is a pass for everyone. A hit rate counts right against right plus
wrong and leaves passes out. `bp` is the direction of the call times the move, in basis points (100 bp is 1%).
`edge_bp` is the same thing measured against the average move of the room's other recorded stocks for that close,
so a day when everything rose does not make every long look clever. Only stocks scored with a close of the same
date are in that average, so a one-day move is never set against a two-day one.

`bp` and the hit rate include whatever the whole market did that day: on a day every stock rose, every long is
"right". So a card also counts the calls again against the room: `edge_right` when the call beat the average move of
the room's other stocks its way, `edge_wrong` when it did not, and `edge_hit_pct` from those two. The memory sentence
gives both totals for the same reason.

A name, a role and a room are all the ledger knows of a person. It cannot tell two people with one name apart, so a
hire given a name that already has calls on record in that seat would start with the fired person's card. Whoever
hires must hand out a name that names() does not list. A call belongs to whoever sat at the desk when the close was
first written down: recording the close again with new names changes the call and never who answers for it, so a
new hire starts with the next close and is never handed the calls of the person they replaced.

No hindsight. A call is stored as it was made and no later step rewrites it. Scoring reads only closes dated after
the decision date. The price of a close on or before it is never read. Its date is: the stock's dates must include
the decision date itself, or the first later close might not be the next trading day and the call waits. The first
later close the stock has is its next trading day, so a stock with a day missing from its prices is scored a day
late, and `date_1d` says which close was used. A score is kept once it is made, so pass score() finished closes
only: on the live floor that is the same iloc[:-1] cut the strategies see, because the newest row can be a day still
in progress. A finished day of the track record is never rewritten either.

One exception, and it is a change of units, not of the record. After a split or a dividend Yahoo restates a stock's
whole price series, so the price a waiting call was made at and the closes it will be scored with are no longer in
the same units: a 2-for-1 split would read as a 50% fall. restate() multiplies the price of every call still waiting
for a score by the factor the series moved by, and keeps the price as first written under `price_as_called`. It does
the same to the SPY closes in the track record (`spy_as_recorded`), so the fund and SPY are both measured with
dividends. A score already made, a stance, a weight and the fund's own value are never touched by it.

A room's close is shut once the ledger has seen what came after it: when any of the room's calls for that close has
a score, or the room has a call for a later close. From then on no call for it is added or reworded, because whoever
sent it could already know how the day turned out. A date later than tomorrow by this machine's clock is refused
too: it cannot be a market date, and one stray future date would shut every real one behind it.

What this file never does: it never picks a trade, a price or a weight, never decides what a strategy does next,
never calls a model and never uses the network. It only keeps the record and adds it up. Paper only, like the rest.

The limits below were fixed before any result was seen and are not tuned to make anyone look good:
  MIN_JUDGED            5 right-or-wrong calls before a hit rate is shown. Fewer is a coin toss with a percent sign.
  MIN_DAYS_FOR_SHARPE   20 days, about a month, before a Sharpe ratio is shown. Under that it swings on one day.
  HORIZONS              1, 5 and 21 trading days: the next day, a week and a month.
  YEAR                  252 market days. A step of the track record that crosses weekdays with no row (a holiday, or a
                        day the server did not run) counts as that many days, so the yearly swing and the Sharpe ratio
                        of a record with gaps are not worked out as if every step were one day.
Three more were added after a review of the code, each for the reason given and none from a result of the fund:
  A Sharpe ratio is also left out when the yearly volatility beside it rounds to 0.00%. The ratio divides by that
  spread, and dividing by next to nothing gives a figure in the millions that says nothing about the fund.
  FUTURE_SLACK_DAYS     1 day past this machine's date is still taken, so a clock in another time zone is no trouble.
  MAX_DEPTH             100 levels of lists inside lists. The ledger's own file is 4 deep. Deeper is a damaged file.
"""
from __future__ import annotations

import copy
import json
import math
import statistics
import threading
import time
from bisect import bisect_left
from datetime import date, timedelta
from pathlib import Path

VERSION = 1
HORIZONS = (1, 5, 21)        # trading days after the decision close: the next day, a week, a month
KEEP_CALLS = 20_000          # about four years of 18 calls a day
KEEP_DAYS = 5_000            # about twenty years of market dates
SHOW_LAST = 5                # scored calls listed on a card, newest first
MIN_JUDGED = 5               # right-or-wrong calls needed before a hit rate is shown
MIN_DAYS_FOR_SHARPE = 20     # days of track record needed before a Sharpe ratio is shown
FUTURE_SLACK_DAYS = 1        # a date this far past the machine's own date is still taken as a market date
MAX_DEPTH = 100              # a saved field nested deeper than this is a damaged file, not a ledger
YEAR = 252                   # trading days in a year
ROLES = ("tape", "book", "long", "short", "md")
STANCES = {"LONG": 1, "SHORT": -1, "WATCH": 0}
BACKS, DOUBTS = ("agree", "clear"), ("differ", "flag")
NOUNS = {"md": "calls", "tape": "reads", "book": "checks", "long": "longs", "short": "shorts"}
SCORE_KEYS = ("bp", "edge_bp", "others_1d")
TOP_KEYS = ("version", "saved_at", "calls", "days")          # the top of the file as this version writes it


# ---- plain values ------------------------------------------------------------------------------------
def _day(x) -> str | None:
    """A date as YYYY-MM-DD, from a string, a date or a pandas Timestamp. None if it is not a date."""
    try:
        return date.fromisoformat(str(x)[:10]).isoformat()
    except ValueError:
        return None


def _num(x, default: float | None = None) -> float | None:
    """A finite number, or `default`. NaN and infinity are never stored."""
    try:
        v = float(x)
    except (TypeError, ValueError, OverflowError):           # OverflowError: a whole number too long to be a price
        return default
    return v if math.isfinite(v) else default


def _text(x) -> str:
    """A name or a label as text. Anything that is not a plain value is no name at all."""
    return str(x) if isinstance(x, (str, int, float)) and not isinstance(x, bool) else ""


def _plain(x, depth: int = 0):
    """A field this version does not know, kept as plain JSON. NaN, infinity and anything that is not JSON become
    null, so a save never fails on it. Nesting past MAX_DEPTH is a damaged file and raises RecursionError."""
    if depth > MAX_DEPTH:
        raise RecursionError("nested too deep to be a ledger")
    if isinstance(x, dict):
        return {k: _plain(v, depth + 1) for k, v in x.items() if isinstance(k, str)}
    if isinstance(x, (list, tuple)):
        return [_plain(v, depth + 1) for v in x]
    if isinstance(x, float) and not math.isfinite(x):
        return None
    return x if isinstance(x, (str, int, float, bool)) else None


def _today() -> date:
    """This machine's date. Only used to refuse a date that cannot have happened yet."""
    return date.today()


def _not_yet(day: str) -> bool:
    """True for a date later than tomorrow by this machine's clock: no market has closed on it."""
    return day > (_today() + timedelta(days=FUTURE_SLACK_DAYS)).isoformat()


def _weekdays(after: str, upto: str) -> int:
    """How many market days one step of the track record covers: the weekdays after `after` up to and including
    `upto`, and never fewer than one. Holidays are not known here, so a step across one counts it as a day."""
    a, b = date.fromisoformat(after), date.fromisoformat(upto)
    return max(1, sum((a + timedelta(days=k)).weekday() < 5 for k in range(1, (b - a).days + 1)))


def _sign(x: float) -> int:
    return (x > 0) - (x < 0)


def _key(rec: dict) -> str:
    return f"{rec['room']}|{rec['ticker']}|{rec['as_of']}"


def _call(room_id, strategy_id, day: str, c) -> dict | None:
    """One call as the ledger keeps it: a copy in plain types. None if it has no stock, no known stance or no usable price."""
    if not isinstance(c, dict):
        return None
    room, ticker, stance, price = _text(room_id), _text(c.get("ticker")), _text(c.get("stance")).upper(), _num(c.get("price"))
    if not room or not ticker or stance not in STANCES or price is None or price <= 0:
        return None
    who = c.get("people") if isinstance(c.get("people"), dict) else {}
    return {"room": room, "strategy": _text(strategy_id), "as_of": day, "ticker": ticker, "stance": stance,
            "weight": _num(c.get("weight"), 0.0), "price": price, "tape_score": _num(c.get("tape_score"), 0.0),
            "book_stand": _text(c.get("book_stand")).lower(), "risk": _text(c.get("risk")).lower(),
            "people": {r: _text(who.get(r)) for r in ROLES if _text(who.get(r))}}


def _saved_call(raw) -> dict | None:
    """A call read back from a file. An unreadable one is dropped, and so is a score dated on or before its decision.
    Fields this version does not know are kept as they are."""
    day = _day(raw.get("as_of")) if isinstance(raw, dict) else None
    base = _call(raw.get("room"), raw.get("strategy"), day, raw) if day else None
    if base is None:
        return None
    rec, scored = {**_plain(raw), **base}, True
    for h in HORIZONS:
        r, d = _num(raw.get(f"ret_{h}d")), _day(raw.get(f"date_{h}d"))
        scored = scored and r is not None and d is not None and d > day      # no 5-day score without a 1-day one
        if scored:
            rec[f"ret_{h}d"], rec[f"date_{h}d"] = r, d
        else:
            rec.pop(f"ret_{h}d", None)
            rec.pop(f"date_{h}d", None)
    for k in SCORE_KEYS:                                                      # worked out again from the returns
        rec.pop(k, None)
    return rec


def _row(as_of, aum, rooms, spy_close) -> dict | None:
    """One day of the track record in plain types. None without a date or a fund value above zero."""
    day, value = _day(as_of), _num(aum)
    if day is None or value is None or value <= 0:
        return None
    navs = {_text(r): round(v, 2) for r, x in (rooms.items() if isinstance(rooms, dict) else []) if _text(r) and (v := _num(x)) is not None}
    spy = _num(spy_close)
    return {"date": day, "aum": round(value, 2), "rooms": navs, "spy": round(spy, 4) if spy and spy > 0 else None}


def _closes(x) -> tuple[list[str], list[float | None]]:
    """One stock's closes as dates and prices, oldest first, from {date: close} or a DataFrame with a Close column.
    A date whose price cannot be used is kept, with None for its price: which days there are does not depend on
    what any price was."""
    try:
        pairs = zip(x.index, x["Close"].to_numpy()) if hasattr(x, "columns") else x.items()
        rows = {d: c if (c := _num(b)) and c > 0 else None for a, b in pairs if (d := _day(a))}
    except (AttributeError, KeyError, TypeError):
        return [], []
    return sorted(rows), [rows[d] for d in sorted(rows)]


# ---- right and wrong ---------------------------------------------------------------------------------
def role_sign(call: dict, role: str) -> int | None:
    """Which way `role` leaned on a call: +1 up, -1 down, 0 no view. None when the call is not theirs to answer for."""
    tape = _sign(call["tape_score"])
    if role == "md":
        return STANCES[call["stance"]]
    if role == "tape":
        return tape
    if role == "book":
        return tape if call["book_stand"] in BACKS else -tape if call["book_stand"] in DOUBTS else 0
    if role == "long":
        return 1 if call["weight"] > 0 else None
    if role == "short":
        return -1 if call["weight"] < 0 else None
    return None


def verdict(lean: int | None, move: float) -> str | None:
    """"right", "wrong" or "pass". A pass is no view, or a stock that closed exactly flat: nobody was right or wrong."""
    if lean is None:
        return None
    return "pass" if lean == 0 or move == 0 else "right" if lean * move > 0 else "wrong"


def _bp(lean: int, move: float) -> float:
    return round(lean * move * 10_000, 1) + 0.0                               # + 0.0 so a pass reads 0.0 and never -0.0


def _score_call(rec: dict, dates: list[str], prices: list[float | None]) -> list[int]:
    """Fill in the returns a call can now have, and say which horizons were new. Only closes dated after the decision
    are read. A return that is already there is left alone."""
    at = bisect_left(dates, rec["as_of"])
    if at == len(dates) or dates[at] != rec["as_of"]:
        return []                                            # the decision date is not among the dates: wait, do not guess
    later = [k for k in range(at + 1, len(dates)) if prices[k] is not None]     # every usable close dated after the decision
    got = []
    for h in HORIZONS:
        if f"ret_{h}d" in rec:
            continue
        if h > len(later):
            break                                            # no 5-day score before the 1-day one
        k = later[h - 1]
        rec[f"ret_{h}d"], rec[f"date_{h}d"] = round(prices[k] / rec["price"] - 1, 6), dates[k]
        got.append(h)
    return got


def _entry(rec: dict, role: str, lean: int) -> dict:
    """One scored call as a card shows it. `bp` and `edge_bp` are signed the way this role leaned."""
    move, others = rec["ret_1d"], rec.get("others_1d")
    return {"as_of": rec["as_of"], "ticker": rec["ticker"], "stance": rec["stance"], "weight": rec["weight"], "price": rec["price"],
            "lean": lean, "book_stand": rec["book_stand"], "scored_on": rec["date_1d"], "ret_1d": move,
            "ret_5d": rec.get("ret_5d"), "ret_21d": rec.get("ret_21d"), "result": verdict(lean, move), "bp": _bp(lean, move),
            "edge_bp": None if others is None else _bp(lean, move - others)}


def _tally(recs: list[dict], role: str) -> dict:
    """Add up one role's record over `recs`, oldest first. Every figure on a card and in a memory line comes from here."""
    out = {"calls": 0, "right": 0, "wrong": 0, "passes": 0, "hit_pct": None, "bp": 0.0, "edge_bp": 0.0, "streak": 0,
           "pending": 0, "since": None, "scored": [], "edge_right": 0, "edge_wrong": 0, "edge_hit_pct": None}
    for rec in recs:
        lean = role_sign(rec, role)
        if lean is None:
            continue
        out["since"] = out["since"] or rec["as_of"]
        if "ret_1d" not in rec:
            out["pending"] += 1
            continue
        e = _entry(rec, role, lean)
        out["scored"].append(e)
        out[{"right": "right", "wrong": "wrong", "pass": "passes"}[e["result"]]] += 1
        out["bp"] += e["bp"]
        out["edge_bp"] += e["edge_bp"] or 0.0
        out["edge_right"] += bool(e["edge_bp"] and e["edge_bp"] > 0)          # the call beat the room's other stocks its way
        out["edge_wrong"] += bool(e["edge_bp"] and e["edge_bp"] < 0)
    judged = [e["result"] for e in reversed(out["scored"]) if e["result"] != "pass"]          # newest first
    run = next((i for i, r in enumerate(judged) if r != judged[0]), len(judged))
    out.update(calls=len(out["scored"]), bp=round(out["bp"], 1) + 0.0, edge_bp=round(out["edge_bp"], 1) + 0.0,
               streak=run if judged and judged[0] == "right" else -run,
               hit_pct=round(100 * out["right"] / len(judged), 1) if len(judged) >= MIN_JUDGED else None)
    against = out["edge_right"] + out["edge_wrong"]
    out["edge_hit_pct"] = round(100 * out["edge_right"] / against, 1) if against >= MIN_JUDGED else None
    return out


def _did(role: str, e: dict) -> str:
    """What this role did on one call, in words."""
    if role == "md":
        return "you had it on WATCH" if e["stance"] == "WATCH" else f"you called it {e['stance']}"
    if role == "tape":
        return "you had no read on it" if not e["lean"] else f"you read it {'up' if e['lean'] > 0 else 'down'}"
    if role == "book":
        if not e["lean"]:
            return "there was no tape read for you to check"
        backed = e["book_stand"] in BACKS
        tape_up = (e["lean"] > 0) == backed
        return f"you {'backed' if backed else 'doubted'} the tape's read that it would {'rise' if tape_up else 'fall'}"
    return "you were long" if role == "long" else "you were short"


def _moved(move: float) -> str:
    size = abs(move) * 100
    return "closed flat" if move == 0 else "barely moved" if size < 0.05 else f"{'rose' if move > 0 else 'fell'} {size:.1f}%"


# ---- the ledger --------------------------------------------------------------------------------------
class Ledger:
    """Every call and every day, in memory and (with a `path`) in one JSON file. Safe to use from several threads."""

    def __init__(self, path: Path | None = None):
        self.lock = threading.RLock()
        self.path = Path(path) if path else None             # None: memory only, nothing is ever written
        self.calls: dict[str, dict] = {}                     # "room|ticker|as_of" -> the call and, later, its scores
        self.days: list[dict] = []                           # the track record, oldest first
        self.version = VERSION                               # the file's own number when a later version wrote it
        self.extra: dict = {}                                # top fields of the file this version does not know: kept, written back
        self._index: dict | None = None                      # calls sorted per person and per room, rebuilt after a change
        if self.path:
            self._read()

    # ---- saving ----
    def _read(self) -> None:
        """Load the file. A missing one is an empty ledger. So is one that cannot be read as JSON or is nested
        absurdly deep, and that one is moved beside itself as .corrupt-<time>. A ledger with parts this version cannot
        read (calls that are not a list, a call with no price) is moved aside the same way before its readable part
        is saved, so nothing is ever written over what could not be read. A readable file that is not a ledger
        belongs to something else: it is left exactly as it is, and this ledger then lives in memory only."""
        try:
            d = json.loads(self.path.read_text())
        except OSError:
            return
        except (ValueError, RecursionError):
            self._set_aside()
            return
        if not isinstance(d, dict) or ("calls" not in d and "days" not in d):
            self.path = None
            return
        try:
            unread = self._load(d)
        except RecursionError:
            self._empty()
            self._set_aside()
            return
        if unread and self._set_aside():
            self.save()

    def _set_aside(self) -> bool:
        """Move the file out of the way under a name no earlier copy has. If it cannot be moved the ledger lives in
        memory only, so the file is never written over."""
        stamp = time.strftime("%Y%m%d-%H%M%S")
        for n in range(1, 1000):
            to = self.path.with_name(f"{self.path.name}.corrupt-{stamp}" + (f"-{n}" if n > 1 else ""))
            if not to.exists():
                try:
                    self.path.replace(to)
                    return True
                except OSError:
                    break
        self.path = None
        return False

    def _empty(self) -> None:
        self.calls, self.days, self.version, self.extra, self._index = {}, [], VERSION, {}, None

    def _load(self, d: dict) -> int:
        """Take in everything that can be read. Returns how many parts could not be: a `calls` or `days` that is not
        a list, a call or a day that is not one."""
        calls, days = d.get("calls"), d.get("days")
        unread = sum(k in d and not isinstance(d[k], list) for k in ("calls", "days"))
        for raw in calls if isinstance(calls, list) else []:
            rec = _saved_call(raw)
            if rec:
                self.calls[_key(rec)] = rec
            unread += rec is None
        rows = {}
        for raw in days if isinstance(days, list) else []:
            row = _row(raw.get("date"), raw.get("aum"), raw.get("rooms"), raw.get("spy")) if isinstance(raw, dict) else None
            if row:
                rows[row["date"]] = {**_plain(raw), **row}
            unread += row is None
        self.days = [rows[d] for d in sorted(rows)]
        v = d.get("version")
        self.version = max(VERSION, v) if isinstance(v, int) and not isinstance(v, bool) else VERSION
        self.extra = {k: _plain(x) for k, x in d.items() if isinstance(k, str) and k not in TOP_KEYS}
        self._trim()
        self._edges(None)
        return unread

    def to_dict(self) -> dict:
        """Everything the ledger holds, as plain JSON types. A copy: changing it changes nothing here."""
        with self.lock:
            return {"version": self.version, "calls": copy.deepcopy(list(self.calls.values())), "days": copy.deepcopy(self.days),
                    **copy.deepcopy(self.extra)}

    @classmethod
    def from_dict(cls, d: dict, path: Path | None = None) -> "Ledger":
        """Rebuild a ledger from to_dict(). Anything unreadable in `d` is left out, never raised. `path` is where it saves next."""
        out = cls()
        try:
            if isinstance(d, dict):
                out._load(d)
        except RecursionError:
            out._empty()
        out.path = Path(path) if path else None
        return out

    def save(self) -> bool:
        """Write the whole ledger to its file, by writing a new file and swapping it in. False with no path or no disk."""
        if self.path is None:
            return False
        with self.lock:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.path.with_suffix(".tmp")
                tmp.write_text(json.dumps({"version": self.version, "saved_at": time.time(), "calls": list(self.calls.values()),
                                           "days": self.days, **self.extra}, allow_nan=False))
                tmp.replace(self.path)
                return True
            except (OSError, ValueError, TypeError, RecursionError):
                return False                                 # a read-only folder just means no record is kept on disk

    def _trim(self) -> None:
        """Keep the newest calls and days. A room's calls for one close stay or go together, so a call that is kept
        never loses the stocks its edge was measured against."""
        if len(self.calls) > KEEP_CALLS:
            group = lambda r: (r["as_of"], r["room"])
            recs = sorted(self.calls.values(), key=group)
            cut = whole = len(recs) - KEEP_CALLS
            while whole < len(recs) and group(recs[whole]) == group(recs[whole - 1]):
                whole += 1                                   # the oldest group left would be a part: it goes too
            cut = whole if whole < len(recs) else cut        # unless one room's close alone is over the limit
            self.calls = {_key(r): r for r in recs[cut:]}
            if cut != whole:
                self._edges({(recs[cut]["room"], recs[cut]["as_of"])})
        del self.days[:-KEEP_DAYS]

    def _changed(self) -> None:
        """After any change, with the lock held: keep the newest records, forget the worked-out cards, save."""
        self._trim()
        self._index = None
        self.save()

    # ---- calls ----
    def record_calls(self, room_id: str, strategy_id: str, as_of: str, calls: list[dict]) -> int:
        """Write down the calls a room made on the close dated `as_of`. Returns how many records were new or replaced.

        Each call is {"ticker", "stance" (LONG/SHORT/WATCH), "weight" (signed share of the room), "price" (the decision
        close), "tape_score" (its sign is the tape read, 0 is no read), "book_stand" (agree/differ/flag/clear), "risk",
        "people": {"tape", "book", "long", "short", "md": names}}. There is one record per room, stock and close.
        Recording the same one again replaces it while it has no score, because the call standing at the end of the
        day is the one the book carries overnight. Who answers for it is not replaced: the names stay the ones the
        close was first written down with. Once it has a score it is ignored: a judged call cannot be reworded.
        A repeat that changes nothing still counts in the number returned, and writes nothing to disk. A call with no
        stock, no known stance or no price above zero cannot be scored and is left out.

        Nothing is added or reworded for a close the room has already seen past: one where any of the room's calls
        has a score, or one older than the room's newest call. A date later than tomorrow is refused as well.
        """
        day, n, changed = _day(as_of), 0, False
        if day is None or _not_yet(day) or not isinstance(calls, (list, tuple)):
            return 0
        with self.lock:
            seen = self._sorted()["seen"].get(_text(room_id))
            if seen and (day < seen["newest"] or day <= seen["scored"]):
                return 0                                     # the room knows what came after this close
            for c in calls:
                new = _call(room_id, strategy_id, day, c)
                old = self.calls.get(_key(new)) if new else None
                if new is None or (old is not None and "ret_1d" in old):
                    continue
                n += 1
                if old is not None:
                    new["people"] = old["people"]            # whoever sat there when the close was first written down answers for it
                if old is None or any(old.get(k) != v for k, v in new.items()):
                    self.calls[_key(new)] = {**new, "recorded_at": round(time.time(), 1)}
                    changed = True
            if changed:
                self._changed()
        return n

    def score(self, closes: dict) -> int:
        """Score every call that now has a later close. Returns how many records gained a score.

        `closes` is {ticker: {date: close}} or {ticker: DataFrame with a Close column and dates as its index}. Pass
        finished closes only (see the top of this file). A call made on close D gets `ret_1d` from the first close
        dated after D, and `ret_5d` and `ret_21d` from the 5th and 21st when they exist, each measured from the price
        the call was made at. Nothing dated on or before D is read, and nothing about the call itself is changed.
        """
        gained, rooms, series = 0, set(), {}
        closes = closes if isinstance(closes, dict) else {}
        with self.lock:
            for rec in self.calls.values():
                t = rec["ticker"]
                if f"ret_{HORIZONS[-1]}d" in rec or t not in closes:
                    continue
                if t not in series:
                    series[t] = _closes(closes[t])
                got = _score_call(rec, *series[t])
                gained += bool(got)
                if 1 in got:
                    rooms.add((rec["room"], rec["as_of"]))
            if rooms:
                self._edges(rooms)
            if gained:
                self._changed()
        return gained

    def restate(self, factors: dict, benchmark: str | None = None) -> int:
        """Put what is still open in a restated price series. Returns how many records and rows were changed.

        `factors` is {ticker: restated close / the same day's close as it was}, as fund.Fund.rebase() works it out
        after a split or a dividend. Every call of that stock still waiting for a score has its price multiplied by
        the factor, and keeps the price as first written under `price_as_called`. With `benchmark` among the factors,
        the SPY close of every day of the track record is multiplied too and kept under `spy_as_recorded`. Nothing
        else is touched: not a score already made, not a stance, a weight or a name, and not the fund's value.
        """
        ok = {t: f for t, x in (factors.items() if isinstance(factors, dict) else []) if (f := _num(x)) and f > 0 and f != 1.0}
        n = 0
        with self.lock:
            for rec in self.calls.values():
                f = ok.get(rec["ticker"])
                if f is None or f"ret_{HORIZONS[-1]}d" in rec:
                    continue
                rec.setdefault("price_as_called", rec["price"])
                rec["price"] = round(rec["price"] * f, 6)
                n += 1
            for row in self.days if benchmark in ok else []:
                if row.get("spy"):
                    row.setdefault("spy_as_recorded", row["spy"])
                    row["spy"] = round(row["spy"] * ok[benchmark], 4)
                    n += 1
            if n:
                self._changed()
        return n

    def _edges(self, rooms: set | None) -> None:
        """Set bp, and the move against the room's other stocks for the same close that were scored on the same later
        date, on every scored call in `rooms` (a set of (room, close date), or None for all of them)."""
        groups: dict[tuple, list[dict]] = {}
        for rec in self.calls.values():
            g = (rec["room"], rec["as_of"])
            if "ret_1d" in rec and (rooms is None or g in rooms):
                groups.setdefault(g, []).append(rec)
        for recs in groups.values():
            for r in recs:
                lean = STANCES[r["stance"]]
                others = [o["ret_1d"] for o in recs if o is not r and o["date_1d"] == r["date_1d"]]
                r["others_1d"] = round(sum(others) / len(others), 6) if others else None
                r["bp"] = _bp(lean, r["ret_1d"])
                r["edge_bp"] = None if r["others_1d"] is None else _bp(lean, r["ret_1d"] - r["others_1d"])

    # ---- reading the record ----
    def _sorted(self) -> dict:
        """The calls oldest first, per person and per room and strategy, and how far each room has seen: its newest
        close with a call and its newest close with a score. Call with the lock held."""
        if self._index is None:
            idx = {"people": {}, "rooms": {}, "cards": {}, "seen": {}}
            for rec in sorted(self.calls.values(), key=lambda r: r["as_of"]):
                idx["rooms"].setdefault(rec["room"], {}).setdefault(rec["strategy"], []).append(rec)
                seen = idx["seen"].setdefault(rec["room"], {"newest": "", "scored": ""})
                seen["newest"] = rec["as_of"]
                if "ret_1d" in rec:
                    seen["scored"] = rec["as_of"]
                for role, name in rec["people"].items():
                    idx["people"].setdefault((name, role, rec["room"]), []).append(rec)
            self._index = idx
        return self._index

    def card(self, name: str, role: str, room_id: str) -> dict:
        """One person's record. A person is a name in a role in a room, so a new hire starts with an empty card.

        "calls" is how many of their calls are scored: "right" + "wrong" + "passes". "hit_pct" is right out of right
        plus wrong, and None until there are MIN_JUDGED of those. "bp" and "edge_bp" are totals. "streak" is +n for n
        right in a row up to now, -n for n wrong, passes skipped. "pending" calls wait for a later close. "since" is
        the date of their first call. "last" is up to five scored calls, newest first. "edge_right", "edge_wrong" and
        "edge_hit_pct" count the same calls against the room's other stocks, so a day everything rose proves nothing.
        """
        with self.lock:
            idx, who = self._sorted(), (name, role, room_id)
            if who not in idx["cards"]:
                t = _tally(idx["people"].get(who, []), role)
                idx["cards"][who] = {**{k: v for k, v in t.items() if k != "scored"}, "last": t["scored"][::-1][:SHOW_LAST]}
            return copy.deepcopy(idx["cards"][who])

    def names(self) -> set[str]:
        """Every name with a call on record, in any role and any room. A new hire given one of these would start
        with that person's card, so whoever hires should pick a name that is not in this set."""
        with self.lock:
            return {name for name, _, _ in self._sorted()["people"]}

    def memory(self, name: str, role: str, room_id: str, ticker: str) -> list[str]:
        """What this person should remember before speaking about `ticker`: up to three short sentences. Every number
        in them is a count, a date or a move taken from the ledger. The total is the card's `bp` as it stands, with
        its tenth of a basis point when it has one, never rounded again. It includes the market's own move, so when
        any call could be set against the room's other stocks the card's `edge_bp` is given beside it."""
        with self.lock:
            mine = self._sorted()["people"].get((name, role, room_id), [])
            every, one = _tally(mine, role), _tally([r for r in mine if r["ticker"] == ticker], role)
        if not every["calls"]:
            wait = every["pending"]
            return ["No scored calls yet."] + ([f"{wait} {'call is' if wait == 1 else 'calls are'} waiting for a later close."] if wait else [])
        noun, judged = NOUNS.get(role, "calls"), every["right"] + every["wrong"]
        bp = lambda x: f"{x:+.1f}".removesuffix(".0")
        against = (f" and {bp(every['edge_bp'])} bp measured against the room's other stocks" if every["edge_right"] + every["edge_wrong"] else "")
        lines = [f"Your record: {every['right']} of {judged} {noun} right, {bp(every['bp'])} bp in total{against}." if judged else
                 f"Your record: {every['passes']} scored, all passes, so nothing right or wrong yet."]
        if not one["calls"]:
            return lines + [f"No scored calls on {ticker} yet."]
        judged = one["right"] + one["wrong"]
        last = one["scored"][-1]
        return lines + [f"On {ticker} you are {one['right']} of {judged}." if judged else f"On {ticker} you have nothing right or wrong yet.",
                        f"Last time ({last['as_of']}) {_did(role, last)} and it {_moved(last['ret_1d'])}."]

    def room_record(self, room_id: str) -> dict:
        """A room's calls by the strategy that made them, judged the way the MD is: {strategy id: {"calls", "right",
        "wrong", "passes", "hit_pct", "bp", "edge_bp", "pending", "since", "edge_right", "edge_wrong", "edge_hit_pct"}}."""
        with self.lock:
            by = self._sorted()["rooms"].get(room_id, {})
            return {sid: {k: v for k, v in _tally(recs, "md").items() if k not in ("scored", "streak")} for sid, recs in by.items()}

    # ---- the fund's track record ----
    def record_day(self, as_of: str, aum: float, rooms: dict[str, float], spy_close: float | None = None) -> bool:
        """Write the fund's value for the market date `as_of`. True if the track record changed.

        There is one row per date. A later call for the newest date overwrites it, since that day is not over until
        the next date appears. A date before the newest row is refused: a finished day is never rewritten. So is a
        date later than tomorrow, which would make every real date after it look finished.
        """
        row = _row(as_of, aum, rooms, spy_close)
        with self.lock:
            if row is None or _not_yet(row["date"]) or (self.days and row["date"] < self.days[-1]["date"]):
                return False
            if self.days and self.days[-1]["date"] == row["date"]:
                if self.days[-1] == row:
                    return False
                self.days[-1] = row
            else:
                self.days.append(row)
            self._changed()
            return True

    def track(self) -> list[dict]:
        """The track record, oldest first: {"date", "aum", "rooms": {room id: value}, "spy"}."""
        with self.lock:
            return copy.deepcopy(self.days)

    def performance(self, room_id: str | None = None) -> dict:
        """The track record in a few numbers, for the fund or (with `room_id`) one room.

        Everything is measured from the first recorded day ("since"), not from the day the fund started. A step is
        from one recorded date to the next, so days the server did not see are folded into the step after them.
        "sharpe" is None under MIN_DAYS_FOR_SHARPE days, and when "vol_pct" rounds to 0.00 because the value barely
        moved from one day to the next. "note" says in plain words how far to trust the rest.

        "vol_pct" and "sharpe" are yearly figures. A step counts as the weekdays it crosses (at least one), and a
        year is YEAR market days, so "steps_per_year" is YEAR only when no weekday is missing. "days_missed" is how
        many weekdays in the span have no row. "best_day_pct" and "worst_day_pct" are the best and worst step, which
        is more than one day wherever a day is missing.
        """
        with self.lock:
            rows = [r for r in self.days if (r["aum"] if room_id is None else r["rooms"].get(room_id, 0)) > 0]
            nav = [r["aum"] if room_id is None else r["rooms"][room_id] for r in rows]
            dates, spy = [r["date"] for r in rows], [r["spy"] for r in rows]
        n, steps = len(nav), [b / a - 1 for a, b in zip(nav, nav[1:])]
        crossed = sum(_weekdays(a, b) for a, b in zip(dates, dates[1:]))
        per_year = YEAR * len(steps) / crossed if crossed else None
        pct = lambda x: None if x is None else round(x * 100, 2) + 0.0
        sd = statistics.stdev(steps) if len(steps) > 1 else None
        peak, drop = 0.0, 0.0
        for v in nav:
            peak = max(peak, v)
            drop = min(drop, v / peak - 1)
        note = ("No days recorded yet." if n == 0 else
                "1 day recorded. There is nothing to compare it with yet." if n == 1 else
                f"{n} days recorded. That is too few to mean anything, and no Sharpe ratio is shown under {MIN_DAYS_FOR_SHARPE} days."
                if n < MIN_DAYS_FOR_SHARPE else
                f"{n} days recorded. That is under a year, so read every number here as early." if n < YEAR else f"{n} days recorded.")
        vol = pct(sd * math.sqrt(per_year)) if sd is not None else None
        if n >= MIN_DAYS_FOR_SHARPE and not vol:
            note += " The value barely moved from day to day, so no Sharpe ratio is shown."
        missed = crossed - len(steps)
        if missed:
            note += (f" {missed} {'weekday' if missed == 1 else 'weekdays'} in that span {'has' if missed == 1 else 'have'} no row "
                     "(a holiday, or a day the server did not run). A step across them counts as that many days.")
        return {"days": n, "since": dates[0] if n else None, "through": dates[-1] if n else None,
                "return_pct": pct(nav[-1] / nav[0] - 1) if n else None,
                "spy_pct": pct(spy[-1] / spy[0] - 1) if n and spy[0] and spy[-1] else None,
                "max_drawdown_pct": pct(drop) if n else None,
                "vol_pct": vol,
                "sharpe": round(statistics.mean(steps) / sd * math.sqrt(per_year), 2) if n >= MIN_DAYS_FOR_SHARPE and vol else None,
                "best_day_pct": pct(max(steps)) if steps else None, "worst_day_pct": pct(min(steps)) if steps else None,
                "too_few_days": n < MIN_DAYS_FOR_SHARPE, "note": note,
                "steps_per_year": round(per_year, 1) if per_year else None, "days_missed": missed}
