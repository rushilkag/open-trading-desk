"""The paper book: one $1,000,000 fund split evenly across the rooms.

Paper only. There is no broker, no exchange key and no order routing in this file or anywhere
else in the project: a "fill" is a line added to a list in memory.

  room_weights()        turns the house strategy's theses into signed target weights
  apply_limits()        the limits every strategy's target weights go through
  Fund.accrue_borrow()  charges a room for borrowing its shorts, by the calendar day, once per date
  Fund.book_at()        a room's value at a set of closes and its highest such value of the past year: what the risk officer is handed
  Fund.rebalance()      moves each name toward its target with paper fills, and charges the trading cost on them
  Fund.mark()           sets the price every position is valued at
  Fund.rebase()         notices that a stock's price series was restated (a split, a dividend) and calls Fund.restate()
  Fund.to_dict()        / Fund.from_dict() save and restore the book, so the track record survives a restart

One decision, in this order, on the live floor and in a backtest alike. `closes` are the closes the decision is made on:

  accrue_borrow(room, date of those closes, yearly rate, closes)    the nights since the last decision are paid for
  book_at(room, closes, date of those closes)                       the room's value and past-year peak, for the risk officer
  rebalance(room, the decided weights, closes, cost_bps=...)        fills at those closes, and the cost of each fill

No hindsight: all three are handed the decision's own closes and use them, never a later mark. So a size, a cost and
the peak never depend on a price the decision could not have seen. mark() is the only place a later close comes in,
and it only changes what the book is worth.

Restated prices. With adjusted prices, a split or a dividend makes Yahoo restate every earlier close of the stock.
A book that kept its shares and its average price in the old series would then be valued in the new one: a 2-for-1
split would look like half the position lost. rebase() remembers one finished close per stock (`basis`), compares it
with the same day's close in each new download, and when they differ by more than RESTATED it restates the position:
shares divided by the factor, every price of the stock multiplied by it, so the position is worth what it was. That
is also how the live book earns a dividend, exactly as the backtests' adjusted prices do: as more shares. It reads
only finished closes the book already traded on, in their new units. No later price comes into it.

Costs are charged only at the rates the caller passes (backtest.COST_BPS and backtest.BORROW_PCT are the project's).
They leave the room's cash to the cent and are added up per room in `costs`.
"""
from __future__ import annotations

import datetime
import math
import threading
import time

import risk as K

START_AUM = 1_000_000.00
MAX_GROSS = 0.90         # a room's longs plus shorts, as a share of its NAV
MAX_NAME = 0.18          # one name, as a share of room NAV
MIN_NOTIONAL = 400.0     # smaller trades are ignored
KEEP_FILLS, SHOW_FILLS = 200, 40
KEEP_HISTORY, SHOW_HISTORY = 5000, 400
# A finished close that differs by more than this share between two downloads was restated. Why one basis point: the
# same close differs by about a millionth from one download to the next, and a dividend smaller than a basis point of
# the price is not worth a trade's rounding. Fixed before any restatement was seen. A smaller dividend is not noticed.
RESTATED = 1e-4


def apply_limits(weights: dict[str, float]) -> dict[str, float]:
    """The book's limits, whatever strategy asked for the weights: at most MAX_NAME in one name, then at most MAX_GROSS in all."""
    w = {t: max(-MAX_NAME, min(MAX_NAME, float(x))) for t, x in weights.items()}
    gross = sum(abs(x) for x in w.values())
    if gross > MAX_GROSS:
        w = {t: x * MAX_GROSS / gross for t, x in w.items()}
    return {t: round(x, 4) for t, x in w.items()}


def _number(x) -> float | None:
    """`x` as a plain float, or None when it is missing or is not a finite number."""
    try:
        y = float(x)
    except (TypeError, ValueError, OverflowError):
        return None
    return y if math.isfinite(y) else None


def _day(x) -> datetime.date | None:
    """`x` (a date, a timestamp or 'YYYY-MM-DD' text) as a calendar date, or None when it is not one."""
    try:
        return datetime.date.fromisoformat(str(x)[:10])
    except ValueError:
        return None


def _rate(x, what: str) -> float:
    """A cost rate as a float. A rate that is negative or not a number is a mistake by the caller, never a rebate."""
    y = _number(x)
    if y is None or y < 0:
        raise ValueError(f"{what} must be a number that is zero or more, not {x!r}")
    return y


def room_weights(theses: dict[str, dict], style: str) -> dict[str, float]:
    """Signed target weight per ticker. WATCH is 0, LONG positive, SHORT negative."""
    w = {}
    for t, th in theses.items():
        if th["stance"] == "WATCH":
            w[t] = 0.0
            continue
        mag = 0.04 + 0.025 * th["conviction"]
        if style == "momentum":
            mag *= 1.15 if th["notes"]["trend"]["score"] > 0 else 0.85
        elif style == "value":
            mag *= 1.15 if th["notes"]["value"]["score"] > 0 else 0.85
        elif style == "trend":
            mag *= 1.1
        w[t] = mag * (1 if th["stance"] == "LONG" else -1)
    return apply_limits(w)


class Fund:
    def __init__(self, rooms: list[str], start: float = START_AUM):
        self.lock = threading.RLock()
        cents = int(round(start * 100))
        each, extra = divmod(cents, len(rooms))          # leftover cents go to the first room
        self.start = start
        # peak: the room's highest value at a decision close in the past risk.PEAK_DAYS days (book_at). None until its first decision
        # highs: the [date, value] pairs that are, or can still become, that peak: dates going up, values going down
        # costs: dollars this room has paid. borrow_through: the last date its shorts are paid up to, None before the first
        self.rooms = {r: {"start": (each + (extra if i == 0 else 0)) / 100, "cash": (each + (extra if i == 0 else 0)) / 100,
                          "positions": {}, "peak": None, "highs": [], "costs": {"trading": 0.0, "borrow": 0.0}, "borrow_through": None}
                      for i, r in enumerate(rooms)}
        self.marks: dict[str, float] = {}
        self.prev: dict[str, float] = {}
        self.fills: list[dict] = []
        self.history: list[list[float]] = [[time.time(), float(start)]]      # [time, AUM] each time AUM changes
        self.basis: dict[str, dict] = {}                 # ticker -> {"date", "close"}: one finished close in the series the book is in

    # ---- saving ----
    def to_dict(self) -> dict:
        with self.lock:
            return {"start": self.start, "rooms": self.rooms, "marks": self.marks, "prev": self.prev,
                    "fills": self.fills, "history": self.history, "basis": self.basis}

    @classmethod
    def from_dict(cls, d: dict, rooms: list[str]) -> "Fund":
        """Rebuild a saved book. Raises ValueError if it was saved for a different set of rooms.

        A book saved before peaks and costs existed loads with no costs paid, no borrow date and no peak. A room with no
        peak takes its value at its first decision as the peak, so an old book starts with no drawdown. Any of the three
        that cannot be read is treated as missing. It never stops the book from loading.
        """
        if sorted(d.get("rooms", {})) != sorted(rooms):
            raise ValueError("saved book has different rooms")
        f = cls(rooms, float(d["start"]))
        f.rooms = {r: {"start": float(d["rooms"][r]["start"]), "cash": float(d["rooms"][r]["cash"]),
                       "positions": {t: {"qty": int(x["qty"]), "avg": float(x["avg"])} for t, x in d["rooms"][r]["positions"].items()},
                       **cls._added_later(d["rooms"][r])}
                   for r in rooms}
        f.marks, f.prev = dict(d.get("marks", {})), dict(d.get("prev", {}))
        f.fills, f.history = list(d.get("fills", []))[-KEEP_FILLS:], [list(x) for x in d.get("history", [])][-KEEP_HISTORY:] or f.history
        f.basis = cls._saved_basis(d.get("basis"))           # missing in older books: the first rebase() starts it
        return f

    @staticmethod
    def _saved_basis(saved) -> dict:
        """The saved reference closes, read leniently: one that is not a date and a price above zero is left out."""
        out = {}
        for t, x in (saved.items() if isinstance(saved, dict) else []):
            day, close = (_day(x.get("date")), _number(x.get("close"))) if isinstance(x, dict) else (None, None)
            if day and close and close > 0:
                out[str(t)] = {"date": day.isoformat(), "close": close}
        return out

    @staticmethod
    def _added_later(saved: dict) -> dict:
        """A saved room's peak, costs and borrow date, read leniently: each is missing in older files."""
        peak, paid, through = _number(saved.get("peak")), saved.get("costs"), _day(saved.get("borrow_through"))
        paid = paid if isinstance(paid, dict) else {}
        highs = saved.get("highs") if isinstance(saved.get("highs"), list) else []
        highs = [(_day(x[0]), _number(x[1])) for x in highs if isinstance(x, (list, tuple)) and len(x) == 2]
        highs = [[d.isoformat(), v] for d, v in highs if d and v and v > 0]
        if any(a[0] >= b[0] or a[1] <= b[1] for a, b in zip(highs, highs[1:])):
            highs = []                                       # not a list this file wrote: start again from the saved peak
        return {"peak": peak if peak and peak > 0 else None, "highs": highs,
                "costs": {k: round(max(0.0, _number(paid.get(k)) or 0.0), 2) for k in ("trading", "borrow")},
                "borrow_through": through.isoformat() if through else None}

    def _record(self) -> None:
        aum = round(sum(self.room_nav(r) for r in self.rooms), 2)
        if aum != self.history[-1][1]:
            self.history.append([time.time(), aum])
            del self.history[:-KEEP_HISTORY]

    # ---- prices ----
    def mark(self, prices: dict[str, float], prev: dict[str, float] | None = None) -> None:
        with self.lock:
            self.marks.update({t: float(p) for t, p in prices.items()})
            if prev:
                self.prev.update({t: float(p) for t, p in prev.items()})
            self._record()

    def restate(self, ticker: str, factor: float) -> None:
        """Put one stock in a restated price series: every price of it the book holds is multiplied by `factor` and
        the shares are divided by it, so the position is worth exactly what it was at its mark.

        A 2-for-1 split is a factor of 0.5: twice the shares at half the price. A dividend is a factor just under 1:
        a few more shares, which is the dividend reinvested (a short pays it the same way). Shares stay whole. The
        part of a share left over is settled in cash at the restated mark. Fills already listed are history and are
        left as they were made.
        """
        f = _number(factor)
        if f is None or f <= 0:
            raise ValueError(f"a price series is restated by a factor above zero, not {factor!r}")
        with self.lock:
            for held in (self.marks, self.prev):
                if ticker in held:
                    held[ticker] = held[ticker] * f
            for book in self.rooms.values():
                pos = book["positions"].get(ticker)
                if pos is None:
                    continue
                exact, avg = pos["qty"] / f, pos["avg"] * f
                qty = int(round(exact))
                book["cash"] = round(book["cash"] + (exact - qty) * self.marks.get(ticker, avg), 2)
                if qty:
                    book["positions"][ticker] = {"qty": qty, "avg": avg}
                else:
                    del book["positions"][ticker]
            self._record()

    def rebase(self, closes: dict[str, dict[str, float]]) -> dict[str, float]:
        """Compare a new download with the one the book is in, restate what moved, and return {ticker: factor}.

        `closes` is {ticker: {"YYYY-MM-DD": close}} and must hold finished closes only. For each stock the close kept
        from the last call is compared with the same date's close now. A difference above RESTATED means the series
        was restated by new / old, and restate() is called with that factor. The newest date given then becomes the
        close kept for next time. The first call for a stock only starts it: a book saved before this existed cannot
        know whether its prices were restated while it was not running.
        """
        moved = {}
        with self.lock:
            for t, series in closes.items():
                dated = {d.isoformat(): c for a, b in series.items() if (d := _day(a)) and (c := _number(b)) and c > 0}
                if not dated:
                    continue
                kept = self.basis.get(t)
                now = dated.get(kept["date"]) if kept else None
                if now is not None and abs(now / kept["close"] - 1) > RESTATED:
                    moved[t] = now / kept["close"]
                    self.restate(t, moved[t])
                newest = max(dated)
                self.basis[t] = {"date": newest, "close": dated[newest]}
        return moved

    # ---- trading ----
    def owner_of(self, ticker: str) -> str | None:
        return next((r for r, b in self.rooms.items() if ticker in b["positions"]), None)

    def fill(self, room: str, ticker: str, qty: int, price: float, who: str = "") -> dict | None:
        """Buy (qty > 0) or sell/short (qty < 0) whole shares at `price`. Returns the fill, or None if refused."""
        with self.lock:
            qty, price, book = int(qty), float(price), self.rooms[room]
            if self.owner_of(ticker) not in (None, room):
                return None                                   # another room already has this name
            if qty > 0:
                qty = min(qty, int(book["cash"] // price))    # a buy cannot spend more cash than the room has
            if qty == 0 or abs(qty * price) < MIN_NOTIONAL:
                return None
            pos = book["positions"].get(ticker, {"qty": 0, "avg": 0.0})
            old, new = pos["qty"], pos["qty"] + qty
            if new == 0:
                book["positions"].pop(ticker, None)
            else:
                if old == 0 or (old > 0) == (qty > 0):        # opening or adding: blend the average
                    avg = (abs(old) * pos["avg"] + abs(qty) * price) / abs(new)
                elif (new > 0) != (old > 0):                  # flipped through zero: start again at this price
                    avg = price
                else:                                         # reducing: the average does not move
                    avg = pos["avg"]
                book["positions"][ticker] = {"qty": new, "avg": avg}
            book["cash"] = round(book["cash"] - qty * price, 2)
            self.marks.setdefault(ticker, price)              # a fill never overwrites an existing mark
            f = {"t": time.time(), "room": room, "ticker": ticker, "qty": qty, "price": round(price, 4), "who": who,
                 "side": ("buy" if old >= 0 else "cover") if qty > 0 else ("sell" if old > 0 else "short")}
            self.fills.append(f)
            del self.fills[:-KEEP_FILLS]
            self._record()
            return f

    def charge(self, room: str, amount: float, kind: str | None = None) -> float:
        """Take a cost out of a room's cash, to the cent, and return what was taken.

        rebalance() and accrue_borrow() charge through here, on the live floor and in backtests alike, and name the
        `kind` ("trading" or "borrow") so the room's `costs` add up to exactly what left its cash.
        """
        with self.lock:
            book = self.rooms[room]
            before = book["cash"]
            book["cash"] = round(before - float(amount), 2)
            paid = round(before - book["cash"], 2)
            if kind is not None:
                book["costs"][kind] = round(book["costs"][kind] + paid, 2)
            self._record()
            return paid

    def value_at(self, room: str, prices: dict[str, float]) -> float:
        """What a room is worth at `prices`: cash plus every position. A position with no price there keeps its last mark."""
        book = self.rooms[room]
        return book["cash"] + sum(p["qty"] * prices.get(t, self.marks.get(t, p["avg"])) for t, p in book["positions"].items())

    def book_at(self, room: str, prices: dict[str, float], day) -> dict:
        """{"nav", "peak"}: the room's value at the closes a decision is made on, and its highest such value of the past year.

        `day` is the date of those closes. A value more than risk.PEAK_DAYS calendar days older than it no longer counts.

        This is what the risk officer's drawdown brake is handed (Strategy.decide(view, book=...)). Call it once per
        decision with the decision's own closes, after accrue_borrow() and before rebalance(). It is the only place the
        peak moves, so the peak never holds a price from after a decision. A room with no peak yet starts one here. A
        peak saved before its date was kept is counted from the first decision after loading.
        """
        with self.lock:
            book, nav = self.rooms[room], self.value_at(room, prices)
            now = _day(day)
            if now is None:
                raise ValueError(f"book_at needs the date of the closes, not {day!r}")
            highs, today = book["highs"], now.isoformat()
            if not highs and book["peak"] is not None:
                highs.append([today, book["peak"]])
            while highs and highs[-1][1] <= nav:             # a lower, older value can never be the peak again
                highs.pop()
            if not highs or highs[-1][0] < today:            # a later pass on the same close keeps that close's highest value
                highs.append([today, nav])
            oldest = (now - datetime.timedelta(days=K.PEAK_DAYS)).isoformat()
            while len(highs) > 1 and highs[0][0] < oldest:
                highs.pop(0)
            book["peak"] = max(highs[0][1], nav)
            return {"nav": nav, "peak": book["peak"]}

    def accrue_borrow(self, room: str, day, annual_pct: float, prices: dict[str, float] | None = None) -> float:
        """Charge a room for borrowing its shorts over the calendar days since it last paid, up to `day`. Returns the fee.

        `day` is the date of the closes a decision is made on, and `prices` those closes: the shorts are valued there
        (at the marks when no prices are given). The fee is short value * annual_pct / 100 * days / 365, weekends and
        holidays included. Once per date: a second call for the same date, or an earlier one, charges nothing. The
        first call ever only starts the clock, because nobody knows how long an old book has been short.
        """
        with self.lock:
            book, rate, today = self.rooms[room], _rate(annual_pct, "the yearly borrow rate"), _day(day)
            if today is None:
                raise ValueError(f"borrow is charged up to a date, not {day!r}")
            last = _day(book["borrow_through"])
            if last is not None and today <= last:
                return 0.0
            book["borrow_through"] = today.isoformat()
            if last is None:
                return 0.0
            short = sum(-p["qty"] * (prices or {}).get(t, self.marks.get(t, p["avg"])) for t, p in book["positions"].items() if p["qty"] < 0)
            return self.charge(room, short * rate / 100 * (today - last).days / 365, "borrow")

    def rebalance(self, room: str, weights: dict[str, float], prices: dict[str, float], who: dict | None = None,
                  cost_bps: float = 0.0) -> list[dict]:
        """Move each name toward weight * room NAV / price, filling at prices[ticker]. Sells go first to free cash.

        The weights go through apply_limits() first. Sizes are worked out from `prices`, the same closes the calls were
        made on and the fills happen at, never from a later mark: a size must not depend on a move it could not have seen.

        `cost_bps` is the trading cost in basis points of each fill's value. It is charged once, on the fills made here,
        after the last of them, and each fill returned carries its own `cost` in dollars. No fill, no cost.
        """
        with self.lock:
            weights, book, orders, rate = apply_limits(weights), self.rooms[room], [], _rate(cost_bps, "the trading cost")
            nav = self.value_at(room, prices)
            for t, w in weights.items():
                if t not in prices or prices[t] <= 0:
                    continue
                target = int(w * nav / prices[t])
                orders.append((target - book["positions"].get(t, {"qty": 0})["qty"], t, w))
            out = []
            for delta, t, w in sorted(orders):
                f = self.fill(room, t, delta, prices[t], (who or {}).get("long" if w >= 0 else "short", "")) if delta else None
                if f:
                    out.append(f)
            for f in out:
                f["cost"] = self.charge(room, abs(f["qty"] * f["price"]) * rate / 10_000, "trading")
            return out

    # ---- valuation ----
    def room_nav(self, room: str) -> float:
        b = self.rooms[room]
        return b["cash"] + sum(p["qty"] * self.marks.get(t, p["avg"]) for t, p in b["positions"].items())

    def snapshot(self) -> dict:
        with self.lock:
            rooms, day, kinds = {}, 0.0, ("trading", "borrow")
            for r, b in self.rooms.items():
                pos = []
                for t, p in sorted(b["positions"].items()):
                    m = self.marks.get(t, p["avg"])
                    pos.append({"ticker": t, "qty": p["qty"], "avg": round(p["avg"], 4), "mark": round(m, 4),
                                "value": round(p["qty"] * m, 2), "pnl": round(p["qty"] * (m - p["avg"]), 2)})
                    day += p["qty"] * (m - self.prev.get(t, m))
                nav = self.room_nav(r)
                rooms[r] = {"start": b["start"], "cash": b["cash"], "nav": round(nav, 2), "pnl": round(nav - b["start"], 2),
                            "gross": round(sum(abs(x["value"]) for x in pos), 2), "positions": pos,
                            # added later. peak: highest value at a decision close, or today's value before the first decision
                            "peak": round(nav if b["peak"] is None else b["peak"], 2), "costs": {k: round(b["costs"][k], 2) for k in kinds},
                            "borrow_through": b["borrow_through"]}
            aum = round(sum(x["nav"] for x in rooms.values()), 2)
            return {"aum": aum, "start": self.start, "pnl": round(aum - self.start, 2), "day_pnl": round(day, 2),
                    "cash": round(sum(x["cash"] for x in rooms.values()), 2), "rooms": rooms, "fills": self.fills[-SHOW_FILLS:],
                    "history": self.history[-SHOW_HISTORY:],
                    "costs": {k: round(sum(x["costs"][k] for x in rooms.values()), 2) for k in kinds}}
