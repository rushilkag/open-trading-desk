"""Paper book tests. No network: every price is typed in here.

  python -m pytest research-floor/tests/test_fund.py     (or: python tests/test_fund.py)
"""
import datetime
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fund import MAX_GROSS, MAX_NAME, RESTATED, Fund, apply_limits, room_weights  # noqa: E402

ROOMS = ["tech", "energy", "banks"]


def test_starts_at_one_million():
    f = Fund(ROOMS)
    s = f.snapshot()
    assert s["aum"] == 1_000_000.00 and s["pnl"] == 0.0 and s["cash"] == 1_000_000.00
    assert [s["rooms"][r]["start"] for r in ROOMS] == [333_333.34, 333_333.33, 333_333.33]   # leftover cent in room 1


def test_buy_then_mark_up():
    f = Fund(ROOMS)
    assert f.fill("tech", "AAPL", 100, 200.0)["side"] == "buy"
    f.mark({"AAPL": 210.0})
    s = f.snapshot()
    assert s["rooms"]["tech"]["pnl"] == 1000.0 and s["pnl"] == 1000.0
    assert s["rooms"]["tech"]["cash"] == 333_333.34 - 20_000 and s["rooms"]["tech"]["positions"][0]["pnl"] == 1000.0


def test_short_then_cover():
    f = Fund(ROOMS)
    assert f.fill("banks", "BAC", -200, 50.0)["side"] == "short"
    f.mark({"BAC": 45.0})
    assert f.snapshot()["rooms"]["banks"]["pnl"] == 1000.0            # short 200, price fell 5
    assert f.fill("banks", "BAC", 200, 45.0)["side"] == "cover"
    f.mark({"BAC": 80.0})                                             # flat now, so this changes nothing
    s = f.snapshot()["rooms"]["banks"]
    assert s["positions"] == [] and s["pnl"] == 1000.0 and s["cash"] == 333_333.33 + 1000.0


def test_rooms_cannot_take_each_others_names():
    f = Fund(ROOMS)
    assert f.fill("tech", "AAPL", 10, 200.0)
    assert f.fill("banks", "AAPL", 10, 200.0) is None
    assert f.fill("banks", "AAPL", -10, 200.0) is None
    assert f.owner_of("AAPL") == "tech" and f.snapshot()["rooms"]["banks"]["positions"] == []


def test_fill_does_not_overwrite_the_mark():
    f = Fund(ROOMS)
    f.mark({"XOM": 160.0})
    f.fill("energy", "XOM", 100, 150.0)                               # filled at the prior close
    s = f.snapshot()["rooms"]["energy"]
    assert f.marks["XOM"] == 160.0 and s["positions"][0]["mark"] == 160.0 and s["pnl"] == 1000.0


def test_small_trades_cash_limit_and_average_price():
    f = Fund(ROOMS)
    assert f.fill("tech", "AAPL", 1, 200.0) is None                   # $200 is under the $400 minimum
    assert f.fill("tech", "NVDA", 10_000, 100.0)["qty"] == 3333       # clipped to the cash the room has
    g = Fund(ROOMS)
    g.fill("tech", "AMD", 10, 100.0); g.fill("tech", "AMD", 10, 200.0)
    assert g.rooms["tech"]["positions"]["AMD"]["avg"] == 150.0        # adding blends
    g.fill("tech", "AMD", -5, 300.0)
    assert g.rooms["tech"]["positions"]["AMD"]["avg"] == 150.0        # reducing leaves it
    g.fill("tech", "AMD", -25, 300.0)
    assert g.rooms["tech"]["positions"]["AMD"] == {"qty": -10, "avg": 300.0}   # a flip resets it


def test_weights_and_rebalance():
    th = lambda stance, conv, trend=0.5, value=0.5: {"stance": stance, "conviction": conv,
                                                     "notes": {"trend": {"score": trend}, "value": {"score": value}}}
    w = room_weights({"A": th("LONG", 2), "B": th("SHORT", 1, trend=-0.5), "C": th("WATCH", 1)}, "momentum")
    assert w == {"A": round(0.09 * 1.15, 4), "B": round(-0.065 * 0.85, 4), "C": 0.0}
    big = room_weights({k: th("LONG", 5) for k in "ABCDEF"}, "trend")
    assert abs(sum(big.values()) - MAX_GROSS) < 1e-3 and max(big.values()) <= MAX_NAME
    f = Fund(ROOMS)
    f.mark({"A": 100.0, "B": 50.0, "C": 10.0})
    fills = f.rebalance("tech", w, {"A": 100.0, "B": 50.0, "C": 10.0}, who={"long": "L", "short": "S"})
    pos = f.rooms["tech"]["positions"]
    assert pos["A"]["qty"] == int(w["A"] * 333_333.34 / 100) and pos["B"]["qty"] == int(w["B"] * 333_333.34 / 50) and "C" not in pos
    assert {x["who"] for x in fills} == {"L", "S"} and f.rebalance("tech", w, {"A": 100.0, "B": 50.0, "C": 10.0}) == []


def test_book_survives_a_save_and_load():
    f = Fund(ROOMS)
    f.mark({"AAPL": 210.0, "BAC": 45.0}, prev={"AAPL": 200.0, "BAC": 50.0})
    f.fill("tech", "AAPL", 100, 200.0, "L"); f.fill("banks", "BAC", -200, 50.0, "S")
    g = Fund.from_dict(json.loads(json.dumps(f.to_dict())), ROOMS)
    assert g.snapshot()["rooms"] == f.snapshot()["rooms"] and g.snapshot()["aum"] == 1_002_000.0
    assert [x["ticker"] for x in g.fills] == ["AAPL", "BAC"] and g.history[-1][1] == 1_002_000.0 and g.history[0][1] == 1_000_000.0
    try:
        Fund.from_dict(f.to_dict(), ["tech", "crypto"])
        assert False, "a book saved for other rooms must be refused"
    except ValueError:
        pass


def test_limits_apply_to_any_weights_however_they_were_made():
    assert apply_limits({"A": 0.5, "B": -0.5, "C": 0.1}) == {"A": MAX_NAME, "B": -MAX_NAME, "C": 0.1}      # one name is capped first
    six = apply_limits({k: 1.0 for k in "ABCDEF"})
    assert abs(sum(six.values()) - MAX_GROSS) < 1e-3 and max(six.values()) <= MAX_NAME                    # then the total
    assert apply_limits({"A": 0.15, "B": -0.1}) == {"A": 0.15, "B": -0.1}                                 # inside the limits: untouched
    f = Fund(ROOMS)
    f.rebalance("tech", {"A": 0.9, "B": -0.9}, {"A": 100.0, "B": 100.0})                                  # the book enforces them too
    pos = f.rooms["tech"]["positions"]
    assert pos["A"]["qty"] == int(MAX_NAME * 333_333.34 / 100) and pos["B"]["qty"] == -pos["A"]["qty"]


def test_trade_sizes_never_depend_on_a_later_price():
    """Calls are made on one close and valued at the next. The size of a trade may only use the first."""
    w, decided_on = {"A": 0.15, "B": -0.1}, {"A": 100.0, "B": 50.0}
    books = []
    for later in ({"A": 100.0, "B": 50.0}, {"A": 180.0, "B": 20.0}, {"A": 40.0, "B": 95.0}):              # three different next days
        f = Fund(ROOMS)
        f.mark(later)
        f.rebalance("tech", w, decided_on)
        books.append(f)
    sizes = [{t: p["qty"] for t, p in f.rooms["tech"]["positions"].items()} for f in books]
    assert sizes[0] == sizes[1] == sizes[2] == {"A": int(0.15 * 333_333.34 / 100), "B": int(-0.1 * 333_333.34 / 50)}
    assert [x["price"] for x in books[1].fills] == [50.0, 100.0]                                           # filled at the decision close
    assert books[1].snapshot()["rooms"]["tech"]["pnl"] != books[2].snapshot()["rooms"]["tech"]["pnl"]      # only the valuation differs
    again = books[1].rebalance("tech", w, decided_on)                                                      # same decision, same book: no trade
    assert again == []


def test_a_cost_comes_out_of_cash():
    f = Fund(ROOMS)
    paid = f.charge("tech", 12.345)
    assert abs(f.rooms["tech"]["cash"] - (333_333.34 - 12.345)) < 0.006                                   # kept to the cent
    assert abs(f.snapshot()["pnl"] + 12.345) < 0.006 and f.rooms["banks"]["cash"] == 333_333.33
    assert paid == round(333_333.34 - f.rooms["tech"]["cash"], 2) and abs(paid - 12.345) < 0.006          # it reports what really left the cash
    assert f.rooms["tech"]["costs"] == {"trading": 0.0, "borrow": 0.0}                                    # a cost with no kind is in no tally
    assert f.charge("tech", 0.10, "borrow") == 0.1 and f.rooms["tech"]["costs"] == {"trading": 0.0, "borrow": 0.1}


# ---- costs, borrow and the peak: charged by the book itself, the same way live and in a backtest ----
OLD_ROOM_KEYS = {"start", "cash", "nav", "pnl", "gross", "positions"}
OLD_SNAPSHOT_KEYS = {"aum", "start", "pnl", "day_pnl", "cash", "rooms", "fills", "history"}
OLD_BOOK = {"start": 1000000.0, "marks": {"AAPL": 200.0, "BAC": 50.0}, "prev": {"AAPL": 198.0},           # exactly what the floor saved before
            "history": [[1798700000.0, 1000000.0], [1798700100.0, 1001000.0]],                           # peaks and costs existed
            "fills": [{"t": 1798700050.0, "room": "tech", "ticker": "AAPL", "qty": 100, "price": 190.0, "who": "Priya", "side": "buy"}],
            "rooms": {"tech": {"start": 333333.34, "cash": 314333.34, "positions": {"AAPL": {"qty": 100, "avg": 190.0}}},
                      "energy": {"start": 333333.33, "cash": 333333.33, "positions": {}},
                      "banks": {"start": 333333.33, "cash": 343333.33, "positions": {"BAC": {"qty": -200, "avg": 50.0}}}}}


def cents(book: dict) -> dict:
    """A {"nav", "peak"} answer to the cent, so it can be compared with numbers typed in here."""
    return {k: round(v, 2) for k, v in book.items()}


def refused(fn, *args, **kwargs) -> str:
    try:
        fn(*args, **kwargs)
    except ValueError as e:
        return str(e)
    assert False, "this must be refused"


def test_a_trading_cost_is_charged_exactly_once_on_the_fills_a_rebalance_makes():
    w, px = {"A": 0.15, "B": -0.10, "C": 0.0}, {"A": 100.0, "B": 50.0, "C": 10.0}
    free, paid = Fund(ROOMS), Fund(ROOMS)
    free.rebalance("tech", w, px)                                                                         # no rate given: nothing is charged
    fills = paid.rebalance("tech", w, px, cost_bps=5.0)
    assert [(f["ticker"], f["qty"]) for f in fills] == [("B", -666), ("A", 500)] == [(f["ticker"], f["qty"]) for f in free.fills]
    assert [f["cost"] for f in fills] == [16.65, 25.0] and [f["cost"] for f in free.fills] == [0.0, 0.0]  # 5 bp of 33,300 and of 50,000
    assert paid.rooms["tech"]["costs"] == {"trading": 41.65, "borrow": 0.0} and free.rooms["tech"]["costs"] == {"trading": 0.0, "borrow": 0.0}
    assert round(free.rooms["tech"]["cash"] - paid.rooms["tech"]["cash"], 2) == 41.65                     # the cost is all that differs
    assert paid.rooms["tech"]["positions"] == free.rooms["tech"]["positions"]                             # sizes were set before any cost
    assert paid.rebalance("tech", w, px, cost_bps=5.0) == [] and paid.rooms["tech"]["costs"]["trading"] == 41.65      # no fill, no cost
    assert paid.fills[-1]["cost"] == 25.0 and paid.rooms["banks"]["costs"]["trading"] == 0.0              # and never another room's
    more = paid.rebalance("tech", {"A": 0.10, "B": -0.10}, px, cost_bps=5.0)                              # a trim pays on the trim alone
    assert [(f["ticker"], f["qty"], f["cost"]) for f in more] == [("A", -167, 8.35)] and paid.rooms["tech"]["costs"]["trading"] == 50.0
    for bad in (-1.0, float("nan"), "free", None):
        before = (dict(paid.rooms["tech"]["positions"]), paid.rooms["tech"]["cash"])
        assert "trading cost" in refused(paid.rebalance, "tech", {"A": 0.0}, px, cost_bps=bad)
        assert (dict(paid.rooms["tech"]["positions"]), paid.rooms["tech"]["cash"]) == before              # a bad rate trades nothing


def test_short_borrow_is_charged_per_calendar_day_and_only_once_per_date():
    f = Fund(ROOMS)
    f.fill("banks", "BAC", -1000, 50.0); f.fill("banks", "JPM", 100, 200.0)                               # $50,000 short, $20,000 long
    cash = f.rooms["banks"]["cash"]
    assert f.accrue_borrow("banks", "2026-12-28", 0.5) == 0.0 and f.rooms["banks"]["cash"] == cash        # the first call only starts the clock
    assert f.rooms["banks"]["borrow_through"] == "2026-12-28"
    fee = f.accrue_borrow("banks", "2026-12-29", 0.5)
    assert fee == 0.68 == round(50_000 * 0.005 / 365, 2) and round(cash - f.rooms["banks"]["cash"], 2) == 0.68        # one night, on the short only
    for again in ("2026-12-29", "2026-12-28", "2026-01-01"):                                              # the same date, or an earlier one
        assert f.accrue_borrow("banks", again, 0.5) == 0.0
    assert round(cash - f.rooms["banks"]["cash"], 2) == 0.68 and f.rooms["banks"]["borrow_through"] == "2026-12-29"
    assert f.accrue_borrow("banks", datetime.date(2027, 1, 4), 0.5) == round(50_000 * 0.005 * 6 / 365, 2) == 4.11     # six nights, weekend and holiday too
    assert f.rooms["banks"]["costs"] == {"trading": 0.0, "borrow": 4.79} and f.rooms["banks"]["borrow_through"] == "2027-01-04"
    assert f.accrue_borrow("tech", "2027-01-04", 0.5) == 0.0 and f.accrue_borrow("tech", "2027-01-05", 0.5) == 0.0    # no shorts, no fee
    assert f.rooms["tech"]["costs"]["borrow"] == 0.0 and f.rooms["tech"]["borrow_through"] == "2027-01-05"
    g = Fund.from_dict(json.loads(json.dumps(f.to_dict())), ROOMS)            # the date is saved with the book
    assert g.rooms["banks"]["borrow_through"] == "2027-01-04" and g.accrue_borrow("banks", "2027-01-04", 0.5) == 0.0
    assert g.accrue_borrow("banks", "2027-01-05 00:00:00", 0.5) == 0.68 and g.rooms["banks"]["costs"]["borrow"] == 5.47
    assert "date" in refused(g.accrue_borrow, "banks", "tomorrow", 0.5) and "borrow rate" in refused(g.accrue_borrow, "banks", "2027-01-06", -0.5)
    assert g.rooms["banks"]["borrow_through"] == "2027-01-05" and g.rooms["banks"]["costs"]["borrow"] == 5.47         # a refused call changes nothing


def test_a_rooms_peak_only_moves_at_a_decision_and_a_fall_leaves_it():
    f = Fund(ROOMS)
    assert f.rooms["tech"]["peak"] is None and f.snapshot()["rooms"]["tech"]["peak"] == 333_333.34        # no decision yet: its value stands in
    assert cents(f.book_at("tech", {}, "2026-12-30")) == {"nav": 333_333.34, "peak": 333_333.34}
    f.fill("tech", "A", 1000, 100.0)
    assert cents(f.book_at("tech", {"A": 110.0}, "2026-12-30")) == {"nav": 343_333.34, "peak": 343_333.34}              # a new high
    assert cents(f.book_at("tech", {"A": 70.0}, "2026-12-30")) == {"nav": 303_333.34, "peak": 343_333.34}               # a fall leaves the peak
    f.mark({"A": 500.0})                                                                                  # a later price is not a decision
    assert round(f.rooms["tech"]["peak"], 2) == 343_333.34 and f.snapshot()["rooms"]["tech"]["peak"] == 343_333.34
    assert cents(f.book_at("tech", {"A": 70.0}, "2026-12-30")) == {"nav": 303_333.34, "peak": 343_333.34}
    assert f.rooms["banks"]["peak"] is None                                                               # each room has its own
    g = Fund.from_dict(json.loads(json.dumps(f.to_dict())), ROOMS)
    assert g.rooms["tech"]["peak"] == f.rooms["tech"]["peak"] and g.book_at("tech", {"A": 70.0}, "2026-12-30") == f.book_at("tech", {"A": 70.0}, "2026-12-30")


def test_a_peak_is_let_go_after_a_year_so_a_cut_room_can_recover():
    f = Fund(ROOMS)
    f.fill("tech", "A", 1000, 100.0)
    at = lambda day, price: round(f.book_at("tech", {"A": price}, day)["peak"] - 233_333.34)             # cash left: the rest is 1,000 shares
    assert at("2025-01-02", 200.0) == 200_000 and at("2025-06-02", 120.0) == 200_000 and at("2025-07-01", 150.0) == 200_000
    assert at("2026-01-02", 110.0) == 200_000                                                             # 365 days later it still counts
    assert at("2026-01-03", 110.0) == 150_000                                                             # a day more and it does not
    assert at("2026-01-03", 105.0) == 150_000 and at("2026-01-05", 130.0) == 150_000
    g = Fund.from_dict(json.loads(json.dumps(f.to_dict())), ROOMS)                                       # the dates survive a restart
    assert g.rooms["tech"]["highs"] == f.rooms["tech"]["highs"] and cents(g.book_at("tech", {"A": 90.0}, "2026-07-02"))["peak"] == 363_333.34
    # the same answer as looking back over every value, whatever the prices do
    import random
    r, h, seen, day = random.Random(3), Fund(ROOMS), [], datetime.date(2024, 1, 1)
    h.fill("tech", "A", 1000, 100.0)
    for _ in range(900):
        day += datetime.timedelta(days=r.choice([0, 1, 1, 3]))
        b = h.book_at("tech", {"A": r.uniform(50, 150)}, day)
        seen.append((day, b["nav"]))
        assert b["peak"] == max(v for d, v in seen if (day - d).days <= 365)
    assert "date" in refused(h.book_at, "tech", {"A": 1.0}, "someday")


def test_a_peak_saved_before_its_date_was_kept_still_counts_for_a_year():
    old = json.loads(json.dumps(Fund(ROOMS).to_dict()))
    old["rooms"]["tech"]["peak"] = 400_000.0
    del old["rooms"]["tech"]["highs"]
    for highs in (None, "junk", [[1, 2, 3]], [["2026-01-02", 5.0], ["2026-01-01", 9.0]]):                 # missing or unreadable: never fatal
        old["rooms"]["tech"]["highs"] = highs
        f = Fund.from_dict(json.loads(json.dumps(old)), ROOMS)
        assert f.book_at("tech", {}, "2027-01-04")["peak"] == 400_000.0 and f.book_at("tech", {}, "2028-01-04")["peak"] == 400_000.0
        assert cents(f.book_at("tech", {}, "2028-01-05"))["peak"] == 333_333.34


def test_no_hindsight_the_peak_the_fee_and_the_cost_never_use_a_later_price():
    """The closes a decision is made on are handed in. Whatever the book is marked at afterwards must change none of them."""
    decided_on, results = {"A": 100.0, "B": 50.0}, []
    for later in ({"A": 100.0, "B": 50.0}, {"A": 300.0, "B": 5.0}, {"A": 20.0, "B": 140.0}):              # three different next days
        f = Fund(ROOMS)
        f.rebalance("tech", {"A": 0.15, "B": -0.10}, decided_on, cost_bps=5.0)
        f.accrue_borrow("tech", "2026-12-28", 2.0, decided_on)
        f.mark(later)                                                                                     # the latest close arrives
        fee = f.accrue_borrow("tech", "2026-12-29", 2.0, decided_on)
        book = f.book_at("tech", decided_on, "2026-12-30")
        fills = f.rebalance("tech", {"A": 0.18, "B": -0.05}, decided_on, cost_bps=5.0)
        results.append((fee, book, [(x["ticker"], x["qty"], x["price"], x["cost"]) for x in fills], f.rooms["tech"]["cash"],
                        dict(f.rooms["tech"]["costs"]), f.rooms["tech"]["peak"], f.snapshot()["rooms"]["tech"]["nav"]))
    assert results[0][:6] == results[1][:6] == results[2][:6] and results[0][0] == 1.82 and results[0][2]
    assert len({r[6] for r in results}) == 3                                                              # only what the book is worth moved


def test_an_old_saved_book_still_loads_with_no_costs_no_borrow_date_and_no_drawdown():
    f = Fund.from_dict(json.loads(json.dumps(OLD_BOOK)), ROOMS)
    snap = f.snapshot()
    assert snap["aum"] == 1_001_000.0 and snap["rooms"]["tech"]["positions"][0]["qty"] == 100 and len(f.fills) == 1
    assert snap["costs"] == {"trading": 0.0, "borrow": 0.0}
    for r in ROOMS:
        assert f.rooms[r]["peak"] is None and f.rooms[r]["borrow_through"] is None and f.rooms[r]["costs"] == {"trading": 0.0, "borrow": 0.0}
        assert snap["rooms"][r]["peak"] == snap["rooms"][r]["nav"]                                        # peak = what the room is worth now
    for prices in ({"AAPL": 150.0}, {"AAPL": 200.0}, {"AAPL": 260.0}):                                    # whatever the first decision's closes are,
        g = Fund.from_dict(json.loads(json.dumps(OLD_BOOK)), ROOMS)                                       # the old book starts with no drawdown
        book = g.book_at("tech", prices, "2026-12-30")
        assert book["nav"] == book["peak"] and round(book["nav"], 2) == 314_333.34 + 100 * prices["AAPL"]
    assert f.accrue_borrow("banks", "2026-12-30", 0.5) == 0.0 and f.accrue_borrow("banks", "2026-12-31", 0.5) == 0.14     # 200 short at 50
    damaged = json.loads(json.dumps(OLD_BOOK))                                                            # new fields that cannot be read are
    damaged["rooms"]["tech"].update(peak="high", costs=[1, 2], borrow_through={"day": 3})                 # treated as missing, never fatal
    damaged["rooms"]["banks"].update(peak=float("nan"), costs={"trading": "lots", "borrow": -4}, borrow_through="2026-13-45")
    damaged["rooms"]["energy"].update(peak=-5, costs={"trading": 12.5}, borrow_through="2026-12-30")
    h = Fund.from_dict(damaged, ROOMS)
    assert h.snapshot()["aum"] == 1_001_000.0 and [h.rooms[r]["peak"] for r in ROOMS] == [None, None, None]
    assert h.rooms["tech"]["costs"] == h.rooms["banks"]["costs"] == {"trading": 0.0, "borrow": 0.0}
    assert h.rooms["energy"]["costs"] == {"trading": 12.5, "borrow": 0.0} and h.rooms["energy"]["borrow_through"] == "2026-12-30"
    assert h.rooms["tech"]["borrow_through"] is None and h.rooms["banks"]["borrow_through"] is None


def test_the_snapshot_adds_costs_and_the_peak_and_keeps_every_old_field():
    f = Fund(ROOMS)
    px = {"A": 100.0, "B": 50.0}
    f.accrue_borrow("tech", "2026-12-28", 0.5, px)
    f.rebalance("tech", {"A": 0.15, "B": -0.10}, px, cost_bps=5.0)
    f.rebalance("banks", {"JPM": 0.18}, {"JPM": 200.0}, cost_bps=5.0)
    f.accrue_borrow("tech", "2026-12-31", 0.5, px)
    s = f.snapshot()
    assert OLD_SNAPSHOT_KEYS <= set(s) and all(OLD_ROOM_KEYS <= set(r) for r in s["rooms"].values())
    assert s["rooms"]["tech"]["costs"] == {"trading": 41.65, "borrow": 1.37} and s["rooms"]["banks"]["costs"] == {"trading": 29.9, "borrow": 0.0}
    assert s["rooms"]["energy"]["costs"] == {"trading": 0.0, "borrow": 0.0} and s["costs"] == {"trading": 71.55, "borrow": 1.37}
    assert s["pnl"] == round(-(71.55 + 1.37), 2) == round(s["aum"] - 1_000_000, 2)                        # at flat prices the costs are the whole loss
    assert s["rooms"]["tech"]["borrow_through"] == "2026-12-31" and s["rooms"]["banks"]["borrow_through"] is None
    assert all(f["cost"] > 0 for f in s["fills"]) and round(sum(f["cost"] for f in s["fills"]), 2) == s["costs"]["trading"]
    g = Fund.from_dict(json.loads(json.dumps(f.to_dict())), ROOMS)            # and all of it is saved
    assert g.snapshot()["rooms"] == s["rooms"] and g.snapshot()["costs"] == s["costs"]


# ---- added after the review: a split or a dividend restates the whole price series ----
def test_a_restated_series_changes_the_shares_and_prices_and_never_what_the_book_is_worth():
    f = Fund(ROOMS)
    f.fill("tech", "AAPL", 100, 200.0)
    f.fill("banks", "BAC", -300, 50.0)
    f.mark({"AAPL": 210.0, "BAC": 48.0}, prev={"AAPL": 208.0, "BAC": 49.0})
    before = f.snapshot()
    f.restate("AAPL", 0.5)                                            # a 2-for-1 split: every earlier close is halved
    tech = f.snapshot()["rooms"]["tech"]
    assert [(p["qty"], p["avg"], p["mark"], p["value"], p["pnl"]) for p in tech["positions"]] == [(200, 100.0, 105.0, 21_000.0, 1_000.0)]
    assert f.prev["AAPL"] == 104.0 and tech["nav"] == before["rooms"]["tech"]["nav"] and tech["cash"] == before["rooms"]["tech"]["cash"]
    f.restate("BAC", 0.99)                                            # a 1% dividend: the short owes it, as 3.03 more shares
    banks = f.snapshot()["rooms"]["banks"]
    assert banks["positions"][0]["qty"] == -303 and abs(banks["positions"][0]["avg"] - 49.5) < 1e-9
    assert banks["nav"] == before["rooms"]["banks"]["nav"]             # the 0.03 of a share is settled in cash, to the cent
    assert banks["cash"] == round(before["rooms"]["banks"]["cash"] - 0.030303030303 * 47.52, 2)
    assert f.snapshot()["aum"] == before["aum"] and abs(f.snapshot()["day_pnl"] - before["day_pnl"]) < 0.05
    assert len(f.fills) == 2 and f.fills[0]["price"] == 200.0          # what was filled is history and is not rewritten
    for bad in (0, -1, float("nan"), None, "half"):
        assert "factor" in refused(f.restate, "AAPL", bad)
    f.restate("NVDA", 0.5)                                            # a stock the book does not hold: nothing to do
    assert f.snapshot()["aum"] == before["aum"]
    small = Fund(ROOMS)
    small.fill("tech", "AAPL", 3, 200.0)
    small.restate("AAPL", 8.0)                                        # a reverse split that leaves under half a share
    assert small.rooms["tech"]["positions"] == {} and small.snapshot()["aum"] == 1_000_000.0


def test_rebase_restates_only_when_a_finished_close_was_changed_by_more_than_a_basis_point():
    f = Fund(ROOMS)
    f.fill("tech", "AAPL", 100, 200.0)
    f.fill("energy", "XOM", 100, 100.0)
    day1 = {"AAPL": {"2026-12-28": 198.0, "2026-12-29": 200.0}, "XOM": {"2026-12-28": 99.0, "2026-12-29": 100.0}, "SPY": {"2026-12-29": 600.0}}
    assert f.rebase(day1) == {} and f.basis["AAPL"] == {"date": "2026-12-29", "close": 200.0}    # the first look only starts it
    wobble = {"AAPL": {"2026-12-29": 200.0 * (1 + RESTATED / 100), "2026-12-30": 204.0}, "XOM": {"2026-12-29": 100.0, "2026-12-30": 101.0}}
    assert f.rebase(wobble) == {} and f.rooms["tech"]["positions"]["AAPL"]["qty"] == 100         # a millionth is not a restatement
    assert f.basis["AAPL"]["date"] == "2026-12-30" and f.basis["SPY"] == {"date": "2026-12-29", "close": 600.0}
    split = {"AAPL": {"2026-12-29": 100.0, "2026-12-30": 102.0, "2026-12-31": 103.0}, "XOM": {"2026-12-30": 100.495, "2026-12-31": 100.0},
             "SPY": {"2026-12-29": 597.0, "2026-12-30": 599.0}, "JUNK": {"never": 1.0, "2026-12-30": float("nan")}}
    moved = f.rebase(split)
    assert set(moved) == {"AAPL", "XOM", "SPY"} and moved["AAPL"] == 0.5 and abs(moved["XOM"] - 0.995) < 1e-12 and moved["SPY"] == 0.995
    assert f.rooms["tech"]["positions"]["AAPL"] == {"qty": 200, "avg": 100.0} and f.rooms["energy"]["positions"]["XOM"]["qty"] == 101
    assert f.basis["AAPL"] == {"date": "2026-12-31", "close": 103.0} and "JUNK" not in f.basis
    assert f.rebase(split) == {}                                      # the same download again changes nothing
    g = Fund.from_dict(json.loads(json.dumps(f.to_dict())), ROOMS)    # the closes kept are saved with the book
    assert g.basis == f.basis and g.rebase(split) == {}
    old = Fund.from_dict(json.loads(json.dumps(OLD_BOOK)), ROOMS)     # a book saved before this existed starts on its first look
    assert old.basis == {} and old.rebase(split) == {} and old.basis["AAPL"]["close"] == 103.0
    damaged = Fund.from_dict({**json.loads(json.dumps(f.to_dict())), "basis": {"AAPL": "x", "XOM": {"date": "soon", "close": 1}, "SPY": {"date": "2026-12-30", "close": -1}}}, ROOMS)
    assert damaged.basis == {}


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("ok", t.__name__)
    print(len(tests), "passed")
