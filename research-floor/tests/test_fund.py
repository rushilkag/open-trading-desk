"""Paper book tests. No network: every price is typed in here.

  python -m pytest research-floor/tests/test_fund.py     (or: python tests/test_fund.py)
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fund import MAX_GROSS, MAX_NAME, Fund, apply_limits, room_weights  # noqa: E402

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
    import json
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
    f.charge("tech", 12.345)
    assert abs(f.rooms["tech"]["cash"] - (333_333.34 - 12.345)) < 0.006                                   # kept to the cent
    assert abs(f.snapshot()["pnl"] + 12.345) < 0.006 and f.rooms["banks"]["cash"] == 333_333.33


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("ok", t.__name__)
    print(len(tests), "passed")
