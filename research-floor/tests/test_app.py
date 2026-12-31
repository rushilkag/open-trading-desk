"""Floor rules: hits, strikes, replacements and switching strategies. No network and no saved book is touched.

  python -m pytest research-floor/tests/test_app.py     (or: python tests/test_app.py)
"""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agents  # noqa: E402
import app as A  # noqa: E402
import fake_prices as fake  # noqa: E402

agents._env = lambda name: ""                                   # rules desk: never call a model from a test
TMP = Path(tempfile.mkdtemp())
A.STATE_FILE, A.BACKTEST_FILE = TMP / "book.json", TMP / "backtests.json"      # never the real data/ folder
A.PACE = 0                                                      # a pass runs without its pauses
OLD_STATE_KEYS = {"now", "rooms", "feed", "market", "tape", "strikes", "error", "loading", "fund", "claude", "owner"}
OLD_ROOM_KEYS = {"id", "name", "color", "style", "tickers", "current", "phase", "pass", "theses", "sparks", "targets", "people"}


def fresh():
    A.FUND = A.F.Fund(list(A.R.ROOMS))
    for r in A.rooms.values():
        r["theses"], r["targets"] = {}, {}
        r["strategy"], r["next_strategy"] = A.S.get(A.S.DEFAULT).describe(), None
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


# ---- strategies ----
def market(frames):
    """Put made-up prices where the data worker would put Yahoo's."""
    A.data.update(prices=frames, info={t: {} for t in frames}, last={t: float(d["Close"].iloc[-1]) for t, d in frames.items()},
                  prior={t: float(d["Close"].iloc[-2]) for t, d in frames.items()}, prices_at=time.time())
    A.data["day"] = {t: A.data["last"][t] / A.data["prior"][t] - 1 for t in frames}
    A.FUND = A.F.Fund(list(A.R.ROOMS))
    A.FUND.mark(A.data["last"], prev=A.data["prior"])


def state():
    return json.loads(A.state().body)


def test_state_keeps_every_old_field_and_adds_the_strategy_ones():
    fresh()
    s = state()
    assert OLD_STATE_KEYS <= set(s) and all(OLD_ROOM_KEYS <= set(r) for r in s["rooms"])
    for r in s["rooms"]:
        assert r["strategy"]["id"] == "house" and r["strategy"]["name"] and r["strategy"]["summary"] and len(r["strategy"]["rules"]) >= 3
        assert [x["id"] for x in r["strategies"]] == list(A.S.STRATEGIES) and len(r["strategies"]) >= 4
        assert all({"id", "name", "summary", "return_pct", "benchmark_pct", "max_drawdown_pct"} <= set(x) for x in r["strategies"])
        assert r["next_strategy"] is None and "backtest" in r and r["backtest_status"] in ("missing", "running", "ready", "failed")
    assert s["backtests"]["status"] in ("missing", "running", "ready", "failed")


def test_picking_a_strategy_rejects_unknown_ids_and_waits_for_the_next_pass():
    fresh()
    for bad in (A.Pick(room="tech", strategy="martingale"), A.Pick(room="crypto", strategy="trend"), A.Pick(room="tech", strategy="")):
        try:
            A.pick_strategy(bad)
            assert False, "unknown ids must be rejected"
        except A.HTTPException as e:
            assert e.status_code == 404
    assert all(r["next_strategy"] is None for r in A.rooms.values())
    r = A.pick_strategy(A.Pick(room="tech", strategy="trend"))
    assert r == {"ok": True, "room": "tech", "strategy": "house", "next_strategy": "trend"}
    tech = next(x for x in state()["rooms"] if x["id"] == "tech")
    assert tech["strategy"]["id"] == "house" and tech["next_strategy"] == "trend"          # chosen, not active yet
    assert A.rooms["banks"]["next_strategy"] is None and A.feed[-1]["who"] == "You" and "200-day trend" in A.feed[-1]["text"]
    assert A.pick_strategy(A.Pick(room="tech", strategy="house"))["next_strategy"] is None   # picking the active one cancels


def test_a_new_strategy_starts_on_the_next_pass_and_survives_a_restart():
    fresh(); market(fake.frames())
    tech = A.rooms["tech"]
    A.run_pass(tech)                                                # a pass on the default
    assert tech["strategy"]["id"] == "house" and set(tech["theses"]) == set(tech["tickers"])
    A.pick_strategy(A.Pick(room="tech", strategy="trend"))          # saved as "chosen, not active yet"
    fresh()                                                         # the server stops and starts again
    assert tech["next_strategy"] is None and A.load_state() and tech["next_strategy"] == "trend" and tech["strategy"]["id"] == "house"
    market(fake.frames())
    A.run_pass(tech)                                                # the next pass
    assert tech["strategy"]["id"] == "trend" and tech["next_strategy"] is None
    assert tech["strategy"]["rules"] == A.S.get("trend").rules() and A.rooms["banks"]["strategy"]["id"] == "house"
    want = A.S.get("trend").decide(A.S.make_view({t: d.iloc[:-1] for t, d in A.data["prices"].items()}, tech["tickers"])).weights
    assert tech["targets"] == want and any(want.values())
    for t, th in tech["theses"].items():                            # calls, screens and speech all come from the new strategy
        assert th["strategy"] == "trend" and th["stance"] == ("LONG" if want[t] > 0 else "WATCH") and th["weight"] == want[t]
    book = A.FUND.snapshot()["rooms"]["tech"]
    assert {p["ticker"] for p in book["positions"]} == {t for t, w in want.items() if w > 0}
    said = [f["text"] for f in A.feed if f["room"] == "Tech"]
    assert any(x.startswith("New strategy from this pass: 200-day trend.") for x in said) and any("200-day average" in x for x in said)
    tape, _, _, _, md = tech["people"]
    assert "200-day average" in " ".join(tape["screen"]["lines"]) and "200-day trend" in md["screen"]["lines"][0]
    fresh()                                                         # and the active choice is saved too
    assert A.load_state() and tech["strategy"]["id"] == "trend" and tech["next_strategy"] is None


def test_an_old_save_file_still_loads():
    fresh()
    old = {"version": 1, "saved_at": 1798700000.0,                  # exactly what the floor wrote before strategies existed
           "fund": {"start": 1000000.0, "marks": {"AAPL": 200.0}, "prev": {"AAPL": 198.0}, "history": [[1798700000.0, 1000000.0], [1798700100.0, 1001000.0]],
                    "fills": [{"t": 1798700050.0, "room": "tech", "ticker": "AAPL", "qty": 100, "price": 190.0, "who": "Priya", "side": "buy"}],
                    "rooms": {"tech": {"start": 333333.34, "cash": 314333.34, "positions": {"AAPL": {"qty": 100, "avg": 190.0}}},
                              "energy": {"start": 333333.33, "cash": 333333.33, "positions": {}},
                              "banks": {"start": 333333.33, "cash": 333333.33, "positions": {}}}},
           "staff": {"banks-md": {"name": "Ivy", "shame": 2, "hires": 1}}}
    A.STATE_FILE.write_text(json.dumps(old))
    A.rooms["tech"]["strategy"], A.rooms["tech"]["next_strategy"] = A.S.get("trend").describe(), "equal"
    assert A.load_state() and A.FUND.snapshot()["aum"] == 1_001_000.0 and person("banks-md")["name"] == "Ivy" and person("banks-md")["shame"] == 2
    assert all(r["strategy"]["id"] == "house" and r["next_strategy"] is None for r in A.rooms.values())      # the default, nothing pending
    A.STATE_FILE.write_text(json.dumps({**old, "version": 2, "strategies": {"tech": {"active": "gone", "next": "also-gone"}, "banks": "nonsense",
                                                                              "energy": {"active": "equal", "next": "equal"}}}))
    assert A.load_state() and A.rooms["tech"]["strategy"]["id"] == "house" and A.rooms["tech"]["next_strategy"] is None
    assert A.rooms["energy"]["strategy"]["id"] == "equal" and A.rooms["energy"]["next_strategy"] is None and A.rooms["banks"]["strategy"]["id"] == "house"
    fresh()


def test_a_live_pass_never_sees_the_latest_close():
    """Two days that differ only in the latest close must produce the same calls and the same fills."""
    results = []
    for bump in (1.0, 1.25, 0.7):
        frames = fake.frames()
        for d in frames.values():
            d.iloc[-1, d.columns.get_loc("Close")] *= bump          # only the newest row changes
        for sid in A.S.STRATEGIES:
            fresh(); market(frames)
            A.rooms["tech"]["next_strategy"] = sid if sid != "house" else None
            A.run_pass(A.rooms["tech"])
            results.append((bump, sid, [(f["ticker"], f["qty"], f["price"], f["side"]) for f in A.FUND.fills], dict(A.rooms["tech"]["targets"]),
                            {t: (th["stance"], th["score"], th["desk"]["md"]["say"]) for t, th in A.rooms["tech"]["theses"].items()},
                            A.FUND.snapshot()["rooms"]["tech"]["pnl"]))
    for sid in A.S.STRATEGIES:
        a, b, c = [r for r in results if r[1] == sid]
        assert a[2:5] == b[2:5] == c[2:5], sid                      # same fills, targets and calls
        assert a[2] and len({a[5], b[5], c[5]}) == 3, sid           # only the valuation moved
    fresh()


def test_saved_backtests_show_up_in_state_for_the_active_strategy():
    fresh()
    rec = lambda sid, ret: {"start": "2019-01-02", "end": "2026-12-30", "return_pct": ret, "benchmark_pct": 6.1, "max_drawdown_pct": -12.3,
                            "sharpe": None, "trades": 12, "costs_bps": 5.0, "curve": [["2019-01-02", 100.0]], "benchmark_curve": [["2019-01-02", 100.0]],
                            "note": "made up for a test", "strategy": sid}
    res = {"version": A.BT.VERSION, "code": A.BT.fingerprint(), "made_at": time.time(), "data_through": "2026-12-30", "periods": None, "assumptions": ["a"],
           "rooms": {rid: {sid: rec(sid, 4.8 + k) for k, sid in enumerate(A.S.STRATEGIES)} for rid in A.R.ROOMS},
           "fund": {sid: rec(sid, 1.0) for sid in A.S.STRATEGIES}}
    A.BT.save({**res, "code": "made-by-older-code"}, A.BACKTEST_FILE)
    assert not A.read_backtests(A.BT.fingerprint()) and A.rooms["tech"]["backtest"] is None        # results for other rules are never shown
    A.BT.save(res, A.BACKTEST_FILE)
    assert A.read_backtests(A.BT.fingerprint())
    tech = next(x for x in state()["rooms"] if x["id"] == "tech")
    assert tech["backtest"]["strategy"] == "house" and tech["backtest"]["return_pct"] == 4.8 and tech["backtest_status"] == "ready"
    assert [x["return_pct"] for x in tech["strategies"]] == [4.8 + k for k in range(len(A.S.STRATEGIES))]
    A.rooms["tech"]["next_strategy"] = "trend"
    A.begin_pass(A.rooms["tech"])                                   # the backtest shown follows the active strategy
    s = state()
    assert next(x for x in s["rooms"] if x["id"] == "tech")["backtest"]["strategy"] == "trend"
    assert "curve" not in s["backtests"]["fund"]["house"] and s["backtests"]["fund"]["house"]["return_pct"] == 1.0
    A.backtests.update(status="missing", made_at=None, rooms={}, fund={})
    fresh()
    with A.lock:
        A.show_backtests()
    assert A.rooms["tech"]["backtest"] is None


def test_data_dir_setting_moves_the_saved_files_and_tests_never_use_the_real_folder():
    assert A.ROOT / "data" not in A.STATE_FILE.parents and A.ROOT / "data" not in A.BACKTEST_FILE.parents
    code = "import app; print(app.STATE_FILE); print(app.BACKTEST_FILE)"
    env = {k: v for k, v in os.environ.items() if k != "DATA_DIR"}
    run = lambda e: subprocess.run([sys.executable, "-c", code], cwd=A.ROOT, env=e, capture_output=True, text=True, timeout=120).stdout.split("\n")
    assert run(env)[:2] == [str(A.ROOT / "data" / "book.json"), str(A.ROOT / "data" / "backtests.json")]       # the default is unchanged
    assert run({**env, "DATA_DIR": str(TMP / "elsewhere")})[:2] == [str(TMP / "elsewhere" / "book.json"), str(TMP / "elsewhere" / "backtests.json")]
    assert not (TMP / "elsewhere").exists()                         # importing the app writes nothing


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("ok", t.__name__)
    print(len(tests), "passed")
