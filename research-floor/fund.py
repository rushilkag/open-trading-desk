"""The paper book: one $1,000,000 fund split evenly across the rooms.

Paper only. There is no broker, no exchange key and no order routing in this file or anywhere
else in the project: a "fill" is a line added to a list in memory.

  room_weights()   turns the house strategy's theses into signed target weights
  apply_limits()   the limits every strategy's target weights go through
  Fund.rebalance() moves each name toward its target with paper fills
  Fund.mark()      sets the price every position is valued at
  Fund.to_dict()   / Fund.from_dict() save and restore the book, so the track record survives a restart
"""
from __future__ import annotations

import threading
import time

START_AUM = 1_000_000.00
MAX_GROSS = 0.90         # a room's longs plus shorts, as a share of its NAV
MAX_NAME = 0.18          # one name, as a share of room NAV
MIN_NOTIONAL = 400.0     # smaller trades are ignored
KEEP_FILLS, SHOW_FILLS = 200, 40
KEEP_HISTORY, SHOW_HISTORY = 5000, 400


def apply_limits(weights: dict[str, float]) -> dict[str, float]:
    """The book's limits, whatever strategy asked for the weights: at most MAX_NAME in one name, then at most MAX_GROSS in all."""
    w = {t: max(-MAX_NAME, min(MAX_NAME, float(x))) for t, x in weights.items()}
    gross = sum(abs(x) for x in w.values())
    if gross > MAX_GROSS:
        w = {t: x * MAX_GROSS / gross for t, x in w.items()}
    return {t: round(x, 4) for t, x in w.items()}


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
        self.rooms = {r: {"start": (each + (extra if i == 0 else 0)) / 100, "cash": (each + (extra if i == 0 else 0)) / 100,
                          "positions": {}} for i, r in enumerate(rooms)}
        self.marks: dict[str, float] = {}
        self.prev: dict[str, float] = {}
        self.fills: list[dict] = []
        self.history: list[list[float]] = [[time.time(), float(start)]]      # [time, AUM] each time AUM changes

    # ---- saving ----
    def to_dict(self) -> dict:
        with self.lock:
            return {"start": self.start, "rooms": self.rooms, "marks": self.marks, "prev": self.prev,
                    "fills": self.fills, "history": self.history}

    @classmethod
    def from_dict(cls, d: dict, rooms: list[str]) -> "Fund":
        """Rebuild a saved book. Raises ValueError if it was saved for a different set of rooms."""
        if sorted(d.get("rooms", {})) != sorted(rooms):
            raise ValueError("saved book has different rooms")
        f = cls(rooms, float(d["start"]))
        f.rooms = {r: {"start": float(d["rooms"][r]["start"]), "cash": float(d["rooms"][r]["cash"]),
                       "positions": {t: {"qty": int(x["qty"]), "avg": float(x["avg"])} for t, x in d["rooms"][r]["positions"].items()}}
                   for r in rooms}
        f.marks, f.prev = dict(d.get("marks", {})), dict(d.get("prev", {}))
        f.fills, f.history = list(d.get("fills", []))[-KEEP_FILLS:], [list(x) for x in d.get("history", [])][-KEEP_HISTORY:] or f.history
        return f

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

    def charge(self, room: str, amount: float) -> None:
        """Take a cost out of a room's cash. The live floor charges nothing; backtest.py uses this for trading and borrow costs."""
        with self.lock:
            self.rooms[room]["cash"] = round(self.rooms[room]["cash"] - float(amount), 2)
            self._record()

    def rebalance(self, room: str, weights: dict[str, float], prices: dict[str, float], who: dict | None = None) -> list[dict]:
        """Move each name toward weight * room NAV / price, filling at prices[ticker]. Sells go first to free cash.

        The weights go through apply_limits() first. Sizes are worked out from `prices`, the same closes the calls were
        made on and the fills happen at, never from a later mark: a size must not depend on a move it could not have seen.
        """
        with self.lock:
            weights, book, orders = apply_limits(weights), self.rooms[room], []
            nav = book["cash"] + sum(p["qty"] * prices.get(t, self.marks.get(t, p["avg"])) for t, p in book["positions"].items())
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
            return out

    # ---- valuation ----
    def room_nav(self, room: str) -> float:
        b = self.rooms[room]
        return b["cash"] + sum(p["qty"] * self.marks.get(t, p["avg"]) for t, p in b["positions"].items())

    def snapshot(self) -> dict:
        with self.lock:
            rooms, day = {}, 0.0
            for r, b in self.rooms.items():
                pos = []
                for t, p in sorted(b["positions"].items()):
                    m = self.marks.get(t, p["avg"])
                    pos.append({"ticker": t, "qty": p["qty"], "avg": round(p["avg"], 4), "mark": round(m, 4),
                                "value": round(p["qty"] * m, 2), "pnl": round(p["qty"] * (m - p["avg"]), 2)})
                    day += p["qty"] * (m - self.prev.get(t, m))
                nav = self.room_nav(r)
                rooms[r] = {"start": b["start"], "cash": b["cash"], "nav": round(nav, 2), "pnl": round(nav - b["start"], 2),
                            "gross": round(sum(abs(x["value"]) for x in pos), 2), "positions": pos}
            aum = round(sum(x["nav"] for x in rooms.values()), 2)
            return {"aum": aum, "start": self.start, "pnl": round(aum - self.start, 2), "day_pnl": round(day, 2),
                    "cash": round(sum(x["cash"] for x in rooms.values()), 2), "rooms": rooms, "fills": self.fills[-SHOW_FILLS:],
                    "history": self.history[-SHOW_HISTORY:]}
