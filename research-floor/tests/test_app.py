"""Floor rules: hits, strikes and replacements. No network and no saved book is touched.

  python -m pytest research-floor/tests/test_app.py     (or: python tests/test_app.py)
"""
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agents  # noqa: E402
import app as A  # noqa: E402

agents._env = lambda name: ""                                   # rules desk: never call a model from a test
A.STATE_FILE = Path(tempfile.mkdtemp()) / "book.json"           # never the real data/book.json


def fresh():
    A.FUND = A.F.Fund(list(A.R.ROOMS))
    for r in A.rooms.values():
        r["theses"], r["targets"] = {}, {}
        for p in r["people"]:
            p.update(shame=0, hires=0, place="board", out_until=0.0, joined_at=0.0, flinch_until=0.0)
    A.FUND.mark({"BAC": 50.0, "AAPL": 200.0})
    A.FUND.fill("banks", "BAC", -200, 45.0, "Jude")             # short at 45, marked 50: the Banks room is down $1,000
    A.FUND.fill("tech", "AAPL", 100, 190.0, "Priya")            # long at 190, marked 200: Tech is up $1,000


def person(pid):
    return next(p for r in A.rooms.values() for p in r["people"] if p["id"] == pid)


def test_green_desk_pushes_back():
    fresh()
    r = A.hit(A.Hit(id="tech-md"))
    assert r["ok"] and not r["shamed"] and not r["fired"] and r["shame"] == 0 and r["line"] in A.OK_LINES
    assert person("tech-md")["place"] == "board" and person("tech-md")["flinch_until"] > time.time()


def test_red_desk_is_shamed_then_fired_on_the_third_strike():
    fresh()
    md, name = person("banks-md"), person("banks-md")["name"]
    r1, r2 = A.hit(A.Hit(id="banks-md")), A.hit(A.Hit(id="banks-md"))
    assert r1["shamed"] and r1["shame"] == 1 and r1["line"] in A.SHAME_LINES and md["place"] == "desk" and not r2["fired"]
    r3 = A.hit(A.Hit(id="banks-md"))
    assert r3["fired"] and r3["shame"] == 3 and r3["line"] in A.FIRED_LINES and md["place"] == "exit"
    A.setp(md, "board", "debating")                             # the room's schedule cannot pull them back
    assert md["place"] == "exit" and not A.hit(A.Hit(id="banks-md"))["shamed"]
    A.replace(A.rooms["banks"], md)
    assert md["name"] != name and md["name"] in A.SPARE_NAMES and md["shame"] == 0 and md["hires"] == 1 and md["place"] == "desk"
    assert A.feed[-1]["who"] == "HR" and name in A.feed[-1]["text"]
    first_day = A.hit(A.Hit(id="banks-md"))                     # same losing book, but a new hire gets a grace period
    assert not first_day["shamed"] and first_day["line"] in A.FIRST_DAY_LINES and md["shame"] == 0
    assert A.FUND.snapshot()["rooms"]["banks"]["pnl"] == -1000.0   # firing never touches the book


def test_traders_are_scored_on_their_own_side_and_unknown_ids_404():
    fresh()
    A.score_room(A.rooms["banks"], A.FUND.snapshot())
    assert person("banks-short")["score"] == -1000.0 and person("banks-long")["score"] == 0.0
    assert person("banks-long")["red"] and person("banks-short")["red"]          # room is red, so both traders are
    A.score_room(A.rooms["tech"], A.FUND.snapshot())
    assert person("tech-long")["score"] == 1000.0 and not person("tech-long")["red"]
    try:
        A.hit(A.Hit(id="nobody"))
        assert False
    except A.HTTPException as e:
        assert e.status_code == 404


def test_saved_floor_comes_back():
    fresh()
    A.hit(A.Hit(id="banks-short"))
    A.save_state()
    aum = A.FUND.snapshot()["aum"]
    fresh(); A.FUND = A.F.Fund(list(A.R.ROOMS))
    assert A.load_state() and A.FUND.snapshot()["aum"] == aum and person("banks-short")["shame"] == 1


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("ok", t.__name__)
    print(len(tests), "passed")
