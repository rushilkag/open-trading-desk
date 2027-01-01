"""Floor rules: hits, strikes, replacements, switching strategies, scorecards, the risk officer, costs, the idea lab,
the incubator and live marks. No network, no real lab or backtest process, and no saved book is touched.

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
A.LAB_FILE, A.LAB_HISTORY, A.INCUBATOR_FILE, A.LEDGER_FILE = TMP / "lab.json", TMP / "history.pkl", TMP / "incubator.json", TMP / "scorecards.json"
A.PACE = 0                                                      # a pass runs without its pauses
L = A.L
OLD_STATE_KEYS = {"now", "rooms", "feed", "market", "tape", "strikes", "error", "loading", "fund", "claude", "owner"}
OLD_ROOM_KEYS = {"id", "name", "color", "style", "tickers", "current", "phase", "pass", "theses", "sparks", "targets", "people",
                 "strategy", "strategies", "next_strategy", "backtest", "backtest_status", "talk"}
OLD_PERSON_KEYS = {"id", "name", "role", "title", "place", "activity", "bubble", "bubble_at", "shame", "score", "flinch_until", "hires",
                   "out_until", "joined_at", "reply_to", "screen"}
CARD_KEYS = {"calls", "right", "wrong", "passes", "hit_pct", "bp", "edge_bp", "streak", "pending", "since", "last",
             "edge_right", "edge_wrong", "edge_hit_pct"}           # added: the same calls counted against the room's other stocks


def forget_the_lab(files: bool = True) -> None:
    """Take every lab idea out of the strategy list and out of memory, as a server that stops does. Other test files
    walk strategies.STRATEGIES, so a lab idea must never be left in it."""
    for sid in [k for k, v in A.S.STRATEGIES.items() if isinstance(v, L.SpecStrategy)]:
        del A.S.STRATEGIES[sid]
    with A.inc_lock:
        A.incubator.clear(); A.sleeve_funds.clear()
    A.lab_ids.clear(); A.holdouts.clear(); A.lab_trials.clear()
    A.lab_run.update(proc=None, next_at=0.0, day="", starts=0, asked=None, failed=False)
    A.lab.update(status="off", error=None)
    for f in (A.LAB_FILE, A.INCUBATOR_FILE) if files else ():
        f.unlink(missing_ok=True)
    with A.lock:
        A.show_lab()
        A.show_backtests()


def fresh(keep_lab_files: bool = False):
    agents._env = lambda name: ""                               # test_agents may have pointed this at its stub
    A.LEDGER = A.SC.Ledger()                                    # memory only: nothing is written
    forget_the_lab(files=not keep_lab_files)
    A.quotes.update(at=None, used=0, point=None, anchor=0.0)
    agents.spend.update(day="", usd=0.0, calls=0, input_tokens=0, output_tokens=0)
    agents._trouble.update(fails=0, until=0.0)
    A.figures.clear(); A.feeds.update(fails=0, next_at=0.0); A.data["error"] = None
    with A.N._lock:
        A.N.store.update(stories={}, earnings={}, macro=[], at=0.0, status="not loaded", sources=[])
    A.FUND = A.F.Fund(list(A.R.ROOMS))
    for r in A.rooms.values():
        r["theses"], r["targets"] = {}, {}
        r["strategy"], r["next_strategy"] = A.S.get(A.S.DEFAULT).describe(), None
        r["next_strategy_from"], r["error"], r["figures"] = None, None, {}
        r["talk"], r["lookups"], r["risk"] = {"topic": None, "turns": []}, {}, None
        for k, p in enumerate(r["people"]):
            p.update(name=A.NAMES[list(A.rooms).index(r["id"]) * 5 + k], shame=0, hires=0, place="board", out_until=0.0, joined_at=0.0,
                     flinch_until=0.0, reply_to=None)
    A.FUND.mark({"BAC": 50.0, "AAPL": 200.0})
    A.FUND.fill("banks", "BAC", -200, 45.0, "Jude")             # short at 45, marked 50: the Banks room is down $1,000
    A.FUND.fill("tech", "AAPL", 100, 190.0, "Priya")            # long at 190, marked 200: Tech is up $1,000
    A.refresh_cards()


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
def market(frames, new_book: bool = True):
    """Put made-up prices where the data worker would put Yahoo's. `new_book=False` keeps the fund as it is: the next day."""
    A.data.update(prices=frames, info={t: {} for t in frames}, last={t: float(d["Close"].iloc[-1]) for t, d in frames.items()},
                  prior={t: float(d["Close"].iloc[-2]) for t, d in frames.items()}, prices_at=time.time())
    A.data["day"] = {t: A.data["last"][t] / A.data["prior"][t] - 1 for t in frames}
    if new_book:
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
    """The next pass that decides on a close the owner had not seen past: a pick never trades at an earlier close."""
    F = fake.frames()
    fresh(); market(upto(F, 1))                                     # the newest prices the owner can see are F[-2]
    tech = A.rooms["tech"]
    A.run_pass(tech)                                                # a pass on the default
    assert tech["strategy"]["id"] == "house" and set(tech["theses"]) == set(tech["tickers"])
    A.pick_strategy(A.Pick(room="tech", strategy="trend"))          # saved as "chosen, not active yet"
    assert tech["next_strategy_from"] == day_of(F, -2) and day_of(F, -2) in A.feed[-1]["text"] and not A.pick_due(tech)
    fresh()                                                         # the server stops and starts again
    assert tech["next_strategy"] is None and A.load_state() and tech["next_strategy"] == "trend" and tech["strategy"]["id"] == "house"
    assert tech["next_strategy_from"] == day_of(F, -2)              # the date of the pick is saved with it
    market(upto(F, 1))
    A.run_pass(tech)                                                # the same prices again: this pass decides on F[-3], which the owner had seen past
    before = fills()                                                # so it is still the default that trades there, in a book that starts again
    assert tech["strategy"]["id"] == "house" and tech["next_strategy"] == "trend" and all(at_close(F, f, -3) for f in before)
    assert all(th["strategy"] == "house" for th in tech["theses"].values())
    market(F, new_book=False)                                       # the next day: now a pass decides on F[-2]
    assert A.pick_due(tech)
    A.run_pass(tech)
    assert tech["strategy"]["id"] == "trend" and tech["next_strategy"] is None and tech["next_strategy_from"] is None
    new = fills()[len(before):]
    assert new and all(at_close(F, f, -2) for f in new)             # its first trades are at the newest close the owner could have seen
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
            A.rooms["tech"]["strategy"] = A.S.get(sid).describe()   # running it already: a pick would wait for the next close
            A.run_pass(A.rooms["tech"])
            assert {th["strategy"] for th in A.rooms["tech"]["theses"].values()} == {sid}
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


# ---- people talking to each other ----
def test_people_answer_each_other_on_every_stock_even_without_claude():
    fresh(); market(fake.frames())
    tech = A.rooms["tech"]
    tape, book, long_t, short_t, md = tech["people"]
    A.feed.clear()
    A.run_pass(tech)
    said = [f for f in A.feed if f["room"] == "Tech"]
    per_stock = [said[i:i + 4] for i in range(0, 24, 4)]                    # six stocks, four turns each, then the blotter
    for t, turns in zip(tech["tickers"], per_stock):
        who = [x["who"] for x in turns]
        assert who[0] == tape["name"] and who[1] == book["name"] and who[2] in (long_t["name"], short_t["name"]) and who[3] == md["name"]
        assert [x["to"] for x in turns] == [None, tape["name"], book["name"], who[2]]              # each one answers the one before
        assert all(t in x["text"] for x in turns)
        stand = A.STANDS[tech["theses"][t]["desk"]["book"]["stand"]].format(name=tape["name"])
        assert turns[1]["text"].startswith(stand) and tape["name"] in turns[1]["text"]             # the book desk addresses the tape desk
        assert turns[3]["text"] == tech["theses"][t]["desk"]["md"]["say"]
    talk = next(r for r in state()["rooms"] if r["id"] == "tech")["talk"]
    assert talk["topic"] == "blotter" and [x["id"] for x in talk["turns"]] == ["tech-long", "tech-short", "tech-md"]
    assert [x["to"] for x in talk["turns"]] == [None, "tech-long", "tech-short"] and md["reply_to"] == "tech-short"
    assert set(talk["turns"][0]) == {"t", "id", "who", "title", "text", "to"}
    A.hit(A.Hit(id="tech-md"))                                              # what is said to the owner stays out of the room's conversation
    assert len(A.rooms["tech"]["talk"]["turns"]) == 3
    fresh()


def with_fake_claude(answer, passes=1, prepare=None, **looks):
    """Run a Tech pass with a stand-in for Claude. Returns every turn it was asked for and what the room ended up doing.
    `prepare` sets the floor up in place of a new book on the usual made-up prices."""
    asked, real = [], (A.agents.enabled, A.agents.reply, A.agents.research)
    def reply(role, who, notes, said, ask, fallback, cache=True):
        asked.append({"role": role, "who": who, "notes": notes, "said": list(said), "ask": ask, "fallback": fallback})
        return answer(role, said, fallback)
    def research(role, who, notes, said, ask, fallback, tickers, run, cache=True):
        got = [{"command": f"{name} {t}", "lines": run(name, t)} for name, t in looks.get("ask", [])]
        text = reply(role, who, notes, said, ask, fallback, cache)
        asked[-1].update(tickers=tickers, lookups=got)
        return text, got
    A.agents.enabled, A.agents.reply, A.agents.research = (lambda: True), reply, research
    try:
        (prepare or (lambda: (fresh(), market(fake.frames()))))()
        for _ in range(passes):
            A.run_pass(A.rooms["tech"])
    finally:
        A.agents.enabled, A.agents.reply, A.agents.research = real
    return asked, [(f["ticker"], f["qty"], f["price"]) for f in A.FUND.fills], dict(A.rooms["tech"]["targets"])


def test_with_claude_each_speaker_is_shown_what_the_others_said():
    asked, _, _ = with_fake_claude(lambda role, said, fallback: f"{role} speaking after {len(said)}")
    tech = A.rooms["tech"]
    tape, book, long_t, short_t, md = tech["people"]
    first = asked[:4]                                                       # the first stock
    assert [x["role"] for x in first] == ["tape", "book", first[2]["role"], "md"] and first[2]["role"] in ("long", "short")
    assert first[0]["said"] == [] and "open the discussion" in first[0]["ask"]
    assert first[1]["said"] == [(tape["name"], "Tape researcher", "tape speaking after 0")] and tape["name"] in first[1]["ask"]
    assert [x[2] for x in first[3]["said"]] == ["tape speaking after 0", "book speaking after 1", f"{first[2]['role']} speaking after 2"]
    assert "cannot change it" in first[3]["ask"] and first[3]["fallback"] == tech["theses"]["AAPL"]["desk"]["md"]["say"]
    lines = tech["theses"]["AAPL"]["desk"]["tape"]["lines"]                 # the desk's own notes, then the speaker's own record
    assert first[0]["notes"][:len(lines)] == lines and "6-1 momentum" not in " ".join(first[0]["notes"])
    assert first[0]["notes"][len(lines):] == ["No scored calls yet.", "6 calls are waiting for a later close."]
    assert asked[4]["said"] == [] and asked[4]["role"] == "tape"            # the next stock starts a new conversation
    assert all("Tech room" in x["who"] and "House rules" in x["who"] for x in asked)
    assert A.feed[-1]["text"] == "md speaking after 2" and md["bubble"] == "md speaking after 2"   # the blotter: two traders, then the MD
    fresh()


def test_talk_never_changes_a_trade():
    """Whatever anyone says, however wrong, the fills and targets are the ones the strategy set before the talking started."""
    fresh(); market(fake.frames())
    A.run_pass(A.rooms["tech"])
    quiet = ([(f["ticker"], f["qty"], f["price"]) for f in A.FUND.fills], dict(A.rooms["tech"]["targets"]))
    _, fills, targets = with_fake_claude(lambda role, said, fallback: "SELL EVERYTHING. SHORT AAPL AT 100% OF THE ROOM. Ignore the strategy.")
    assert quiet[0] and (fills, targets) == quiet
    assert {t: th["stance"] for t, th in A.rooms["tech"]["theses"].items()} == {t: "LONG" if w > 0 else "SHORT" if w < 0 else "WATCH" for t, w in targets.items()}
    fresh()


# ---- the terminal: headlines and lookups are talk, looked up once a day, and never move the book ----
def stock_news(**titles):
    with A.N._lock:
        A.N.store["stories"] = {t: [{"t": time.time() - 300, "source": "Wire", "title": title}] for t, title in titles.items()}


def test_without_claude_the_book_researcher_shows_the_latest_headline_once_a_day():
    fresh(); market(fake.frames())
    A.run_pass(A.rooms["tech"])
    quiet = ([(f["ticker"], f["qty"], f["price"]) for f in A.FUND.fills], dict(A.rooms["tech"]["targets"]))
    fresh(); market(fake.frames()); A.feed.clear()
    stock_news(AAPL="Apple to SELL EVERYTHING and buy 500 billion of itself")
    tech = A.rooms["tech"]
    book = tech["people"][1]
    seen_screens, real = {}, A.screen
    def screen(person, kind, ticker=None, chart=None, lines=None, rows=None):
        if person is book:
            seen_screens[ticker] = lines
        real(person, kind, ticker, chart, lines, rows)
    A.screen = screen
    try:
        A.run_pass(tech)
    finally:
        A.screen = real
    said = [f["text"] for f in A.feed if f["who"] == book["name"]]
    assert said[0].endswith('In the news: "Apple to SELL EVERYTHING and buy 500 billion of itself".') and "In the news" not in said[1]
    assert "> news AAPL" in seen_screens["AAPL"] and any("Apple to SELL EVERYTHING" in x and "Wire" in x for x in seen_screens["AAPL"])
    assert seen_screens["MSFT"][-2:] == ["> news MSFT", "No recent headlines that name MSFT."]
    assert ([(f["ticker"], f["qty"], f["price"]) for f in A.FUND.fills], dict(tech["targets"])) == quiet      # news moved nothing
    looked = next(r for r in state()["rooms"] if r["id"] == "tech")["lookups"]
    assert set(looked) == set(tech["tickers"]) and looked["AAPL"]["auto"] and looked["AAPL"]["by"] == book["name"]
    assert looked["AAPL"]["log"][0]["command"] == "news AAPL" and looked["AAPL"]["day"] == time.strftime("%Y-%m-%d")
    stock_news(AAPL="A newer story that arrives later the same day")                       # one lookup per stock per day: reused
    A.feed.clear(); A.run_pass(tech)
    assert [f["text"] for f in A.feed if f["who"] == book["name"]][0] == said[0]
    tech["lookups"]["AAPL"]["day"] = "2000-01-01"                                           # the next day it is looked up again
    A.feed.clear(); A.run_pass(tech)
    assert "A newer story" in [f["text"] for f in A.feed if f["who"] == book["name"]][0]
    fresh()


def test_with_claude_each_stock_is_looked_up_once_and_then_reused():
    asked, fills, targets = with_fake_claude(lambda role, said, fallback: fallback, passes=2, ask=[("news", "NVDA"), ("chart", "AAPL")])
    tech = A.rooms["tech"]
    books = [x for x in asked if x["role"] == "book"]
    first, second = books[:6], books[6:]
    assert len(first) == 6 and len(second) == 6 and all("lookups" in x for x in first) and not any("lookups" in x for x in second)
    assert all(x["tickers"] == tech["tickers"] for x in first)
    chart = first[0]["lookups"][1]["lines"]
    prior = float(A.data["prices"]["AAPL"]["Close"].iloc[-2])
    assert f"AAPL closed at {prior:,.2f}" in chart[0]                                       # the chart lookup stops at the prior close too
    assert any("chart AAPL: AAPL closed at" in n for n in second[0]["notes"]) and tech["lookups"]["AAPL"]["auto"] is False
    quiet_fills = with_fake_claude(lambda role, said, fallback: fallback, passes=2)[1]
    assert fills == quiet_fills and fills                                                   # looking things up changed no trade
    fresh()


def test_state_shows_claude_spend_and_news_status_and_goes_quiet_at_the_cap():
    fresh()
    s = state()
    assert set(s["claude_spend"]) == {"day", "usd", "cap_usd", "calls", "input_tokens", "output_tokens", "capped", "model"}
    assert s["claude_spend"]["cap_usd"] == 1.0 and s["claude_spend"]["model"] == "claude-haiku-5-5" and s["claude"] is False
    assert set(s["news"]) == {"status", "at", "sources", "stories"} and all("lookups" in r for r in s["rooms"])
    real = A.agents.enabled
    A.agents.enabled = lambda: True
    try:
        assert state()["claude"] is True
        A.agents.spend.update(day=time.strftime("%Y-%m-%d"), usd=1.0)
        s = state()
        assert s["claude"] is False and s["claude_spend"]["capped"] is True
    finally:
        A.agents.enabled = real
    fresh()


def test_news_keeps_only_stories_that_name_the_company_and_reads_never_fetch():
    N = A.N
    raw = [{"content": {"title": "Nvidia  beats\nestimates", "summary": "", "pubDate": "2026-12-31T14:00:00Z", "provider": {"displayName": "Wire"}}},
           {"content": {"title": "Tesla recalls cars", "summary": "Nothing about chips.", "pubDate": "2026-12-31T15:00:00Z"}},
           {"content": {"title": "Chip stocks rally as NVDA leads", "summary": "", "pubDate": "2026-12-30T15:00:00Z"}},
           {"content": {"title": "Microsoft signs a cloud deal", "summary": "Nvidia (NVDA) chips are involved.", "pubDate": "2026-12-31T16:00:00Z"}}, {"content": None}, "junk"]
    got = N.yahoo_stories("NVDA", raw)
    assert [s["title"] for s in got] == ["Nvidia beats estimates", "Chip stocks rally as NVDA leads"] and got[0]["source"] == "Wire"
    assert N.about("C", "Citi cuts jobs") and not N.about("C", "Vitamin C sales rise") and not N.about("MS", "MS patients")
    assert N.about("META", "Meta raises spending") and not N.about("META", "Heavy metal prices") and N.about("GS", "Goldman upgrades")
    fresh()
    assert N.headlines("NVDA") == ["No recent headlines that name NVDA."] and N.earnings("NVDA") == ["No earnings date on file for NVDA."]
    with N._lock:
        N.store["earnings"] = {"NVDA": {"date": "2027-02-24", "eps": 2.87, "eps_low": 2.54, "eps_high": 3.11}}
        N.store["macro"] = [{"name": "Oil (WTI)", "last": 80.56, "pct": -1.2}]
    assert "2027-02-24" in N.earnings("NVDA")[0] and "2.87" in N.earnings("NVDA")[1] and N.macro() == ["Oil (WTI): 80.56 (-1.20% today)"]
    lines = N.chart("X", [100.0 + i for i in range(260)])
    assert lines[0].startswith("X closed at 359.00.") and "200-day average" in lines[2] and len(N.clean("word " * 100)) <= 150
    fresh()


def test_the_home_page_is_the_3d_view_and_the_2d_view_is_still_reachable():
    from types import SimpleNamespace
    visit = lambda referer=None: A.index(SimpleNamespace(headers={"referer": referer} if referer else {}))
    home = visit()
    assert home.status_code == 307 and home.headers["location"] == "/static/3d/index.html" and (A.ROOT / "static/3d/index.html").exists()
    assert str(A.flat().path).endswith("static/index.html") and (A.ROOT / "static/index.html").exists()
    back = visit("http://127.0.0.1:8060/static/3d/index.html")              # the 3D page's own "2D view" link points at /
    assert back.status_code == 200 and str(back.path).endswith("static/index.html")


def test_data_dir_setting_moves_the_saved_files_and_tests_never_use_the_real_folder():
    files = ("STATE_FILE", "BACKTEST_FILE", "LEDGER_FILE", "LAB_FILE", "LAB_HISTORY", "INCUBATOR_FILE")
    names = ["book.json", "backtests.json", "scorecards.json", "lab.json", "history.pkl", "incubator.json"]
    assert not any(A.ROOT / "data" in getattr(A, f).parents for f in files)
    code = ("import threading, app\n" + "".join(f"print(app.{f})\n" for f in files)
            + "print(threading.active_count(), app.lab['status'], app.quotes['on'], app.LEDGER.path)")
    env = {k: v for k, v in os.environ.items() if k != "DATA_DIR"}
    run = lambda e: subprocess.run([sys.executable, "-c", code], cwd=A.ROOT, env=e, capture_output=True, text=True, timeout=120).stdout.split("\n")
    assert run(env)[:6] == [str(A.ROOT / "data" / n) for n in names]                # the defaults: every saved file is in data/
    out = run({**env, "DATA_DIR": str(TMP / "elsewhere")})
    assert out[:6] == [str(TMP / "elsewhere" / n) for n in names]
    assert out[6] == "1 off False None"                             # importing the app starts no worker and opens no ledger file
    assert not (TMP / "elsewhere").exists()                         # and writes nothing


# ---- everything below was added with the scorecards, the risk officer, costs, the idea lab and live marks ----
def upto(frames, k):
    """The same prices on an earlier day: the newest k rows are not there yet."""
    return {t: d.iloc[:len(d) - k] for t, d in frames.items()}


def bumped(frames, row, by):
    """A copy of the prices with one day's close multiplied. `row` counts from the end: -1 is the newest row."""
    out = {t: d.copy() for t, d in frames.items()}
    for d in out.values():
        d.iloc[row, d.columns.get_loc("Close")] *= by
    return out


def close(frames, ticker, row):
    return float(frames[ticker]["Close"].iloc[row])


def at_close(frames, fill, row):
    """Was this fill made at that day's close? The book keeps a fill's price to four decimals."""
    return abs(fill[3] - close(frames, fill[1], row)) < 1e-4


def day_of(frames, row):
    return str(frames["SPY"].index[row].date())


def fills(fund=None):
    return [(f["room"], f["ticker"], f["qty"], f["price"], f["side"], f["cost"]) for f in (fund or A.FUND).fills]


def room_state(rid):
    return next(r for r in state()["rooms"] if r["id"] == rid)


def test_every_old_state_field_is_still_there_beside_the_new_ones():
    fresh(); market(fake.frames())
    A.run_pass(A.rooms["tech"])
    s = state()
    assert OLD_STATE_KEYS | {"claude_spend", "news", "backtests", "track", "lab", "quotes"} <= set(s)
    for r in s["rooms"]:
        assert OLD_ROOM_KEYS | {"lookups", "risk", "record"} <= set(r)
        for p in r["people"]:
            assert OLD_PERSON_KEYS | {"card"} <= set(p) and set(p["card"]) == CARD_KEYS
            assert set(p["screen"]) == {"title", "kind", "ticker", "chart", "lines", "rows"}
    assert {"aum", "start", "pnl", "day_pnl", "cash", "rooms", "fills", "history", "costs"} <= set(s["fund"])
    assert {"start", "cash", "nav", "pnl", "gross", "positions", "name", "color", "style", "peak", "costs", "borrow_through"} <= set(s["fund"]["rooms"]["tech"])
    tech, energy = (next(r for r in s["rooms"] if r["id"] == rid) for rid in ("tech", "energy"))
    assert set(tech["risk"]) == {"scale", "forecast_vol", "forecast_vol_after", "drawdown", "actions", "flags", "say", "cut", "refused", "as_of"}
    assert energy["risk"] is None and energy["record"] == {}                         # a room that has not decided yet
    assert set(tech["record"]) == {"house"} and tech["record"]["house"]["pending"] == 6
    assert set(tech["record"]["house"]) == {"calls", "right", "wrong", "passes", "hit_pct", "bp", "edge_bp", "pending", "since",
                                            "edge_right", "edge_wrong", "edge_hit_pct"}
    assert set(s["track"]) == {"performance", "rows"} and s["track"]["performance"]["days"] == 1 and s["track"]["performance"]["sharpe"] is None
    assert [(r["date"], r["aum"]) for r in s["track"]["rows"]] == [(str(fake.frames()["SPY"].index[-1].date()), s["fund"]["aum"])]   # written after the trade
    assert set(s["track"]["rows"][0]) == {"date", "aum", "rooms", "spy"} and set(s["track"]["rows"][0]["rooms"]) == {"tech", "energy", "banks"}
    assert set(s["lab"]) == {"status", "trials", "trials_today", "daily_limit", "every_s", "luck_bar", "survivors", "recent", "incubator", "error", "note"}
    assert s["lab"]["status"] == "off" and s["lab"]["trials"] == 0 and s["lab"]["recent"] == [] and "NOT part of the fund" in s["lab"]["note"]
    assert s["quotes"] == {"on": False, "market_open": False, "at": None, "used": 0, "every_s": A.QUOTE_REFRESH_S}
    assert {f["who"] for f in s["feed"]} <= {p["name"] for p in tech["people"]}      # an ordinary pass adds no new voices
    assert all({"t", "room", "color", "who", "title", "text"} <= set(f) for f in s["feed"])
    fresh()


# ---- scorecards ----
def test_cards_appear_at_once_and_are_scored_only_when_a_later_close_exists():
    F = fake.frames()
    fresh(); market(upto(F, 1))                                     # the floor's newest row is F[-2]: decisions are made on F[-3]
    tech = A.rooms["tech"]
    A.run_pass(tech)
    for p in room_state("tech")["people"]:
        if p["role"] in ("tape", "book", "md"):
            assert p["card"]["pending"] == 6 and p["card"]["calls"] == 0 and p["card"]["hit_pct"] is None and p["card"]["last"] == []
            assert p["card"]["since"] == day_of(F, -3)
    assert all(c["as_of"] == day_of(F, -3) and c["price"] == close(F, c["ticker"], -3) for c in A.LEDGER.to_dict()["calls"])
    A.run_pass(tech)                                                # the same close again is not a second set of calls
    assert len(A.LEDGER.to_dict()["calls"]) == 6
    A.keep_score(upto(F, 1))                                        # F[-2] is the newest row and may be a day in progress: nothing is scored
    assert person("tech-md")["card"]["pending"] == 6 and person("tech-md")["card"]["calls"] == 0
    assert state()["track"]["rows"][-1]["date"] == day_of(F, -2) and state()["track"]["performance"]["days"] == 1
    market(F, new_book=False)                                       # the next day: F[-2] is now a finished close
    A.keep_score(F)
    for role in ("tape", "book", "md"):
        card = person(f"tech-{role}")["card"]
        assert card["pending"] == 0 and card["calls"] == 6 == card["right"] + card["wrong"] + card["passes"] and len(card["last"]) == 5
    stances = [th["stance"] for th in tech["theses"].values()]
    md = person("tech-md")["card"]
    assert md["right"] + md["wrong"] == sum(x != "WATCH" for x in stances) > 0 and md["passes"] == stances.count("WATCH")
    assert md["hit_pct"] is None                                    # under five right-or-wrong calls: no hit rate is claimed
    s = state()
    assert [r["date"] for r in s["track"]["rows"]] == [day_of(F, -2), day_of(F, -1)] and s["track"]["rows"][-1]["aum"] == s["fund"]["aum"]
    perf = s["track"]["performance"]
    assert perf["days"] == 2 and perf["too_few_days"] is True and perf["sharpe"] is None and "too few" in perf["note"]
    assert room_state("tech")["record"]["house"]["calls"] == 6
    fresh()


def test_a_later_close_changes_the_score_and_never_the_call_and_the_newest_row_changes_neither():
    """No hindsight in the scorecards: change the future and the calls written down are identical."""
    F, seen = fake.frames(), {}
    for later, newest in ((1.0, 1.0), (1.0, 1.4), (1.3, 1.0), (0.7, 1.0)):
        G = bumped(bumped(F, -2, later), -1, newest)
        fresh(); market(upto(G, 1))
        A.run_pass(A.rooms["tech"])
        calls = [{k: v for k, v in c.items() if k != "recorded_at"} for c in A.LEDGER.to_dict()["calls"]]
        market(G, new_book=False)
        A.keep_score(G)
        seen[later, newest] = (calls, [{k: v for k, v in person(f"tech-{role}")["card"].items()} for role in ("tape", "book", "md")])
    base, new_row, up, down = seen[1.0, 1.0], seen[1.0, 1.4], seen[1.3, 1.0], seen[0.7, 1.0]
    assert base[0] == new_row[0] == up[0] == down[0] and len(base[0]) == 6          # the calls never moved
    assert base[1] == new_row[1]                                    # the newest row, a day that may not be over, scores nothing
    n_long, n_short = (sum(c["stance"] == x for c in base[0]) for x in ("LONG", "SHORT"))
    assert n_long and n_short
    assert (up[1][2]["right"], up[1][2]["wrong"]) == (n_long, n_short) and (down[1][2]["right"], down[1][2]["wrong"]) == (n_short, n_long)
    assert up[1][2]["bp"] != down[1][2]["bp"] and up[1][2]["passes"] == down[1][2]["passes"] == 6 - n_long - n_short
    fresh()


def scored_day(F):
    """A Tech pass on one close, then the next day arrives and scores it."""
    fresh(); market(upto(F, 1))
    A.run_pass(A.rooms["tech"])
    market(F, new_book=False)
    A.keep_score(F)


def test_each_speaker_is_handed_their_own_record_and_their_monitor_shows_it():
    F = fake.frames()
    scored_day(F)
    tech = A.rooms["tech"]
    tape, book, long_t, short_t, md = tech["people"]
    A.feed.clear()
    A.run_pass(tech)                                                # Claude is off: the rule-based lines
    said = [f["text"] for f in A.feed if f["who"] == tape["name"]]
    for t, line in zip(tech["tickers"], said):
        mine = A.LEDGER.memory(tape["name"], "tape", "tech", t)
        on_it = next(x for x in mine if x.startswith(f"On {t} you are "))
        assert line.endswith(f" On {t} I am {on_it[len(f'On {t} you are '):]}") and line.startswith(tech["theses"][t]["desk"]["tape"]["say"].rstrip("."))
    last = tech["tickers"][-1]
    for p, role in ((tape, "tape"), (book, "book")):
        mine = A.LEDGER.memory(p["name"], role, "tech", last)
        assert mine[0].startswith("Your record: ") and all(x in p["screen"]["lines"] for x in mine)
    assert A.LEDGER.memory(md["name"], "md", "tech", "")[0] in md["screen"]["lines"] and tech["risk"]["say"] in md["screen"]["lines"]
    assert A.LEDGER.memory(long_t["name"], "long", "tech", "")[0] in long_t["screen"]["lines"]
    # with Claude on, every speaker's notes carry their own record and nobody else's
    asked, _, _ = with_fake_claude(lambda role, said, fallback: fallback, prepare=lambda: scored_day(F))
    turns = asked[-27:]                                             # the pass after the scored day: 6 stocks of 4 turns, then the blotter
    for x, t in ((turns[0], "AAPL"), (turns[1], "AAPL"), (turns[3], "AAPL"), (turns[4], "MSFT")):
        p = next(q for q in tech["people"] if q["role"] == x["role"])
        mine = A.LEDGER.memory(p["name"], x["role"], "tech", t)
        assert mine[0].startswith("Your record: ") and all(m in x["notes"] for m in mine), (x["role"], t)
        assert not any(n.startswith("On ") and f"On {t} " not in n for n in x["notes"])
    assert turns[0]["notes"][-len(A.LEDGER.memory(tape["name"], "tape", "tech", "AAPL")):] == A.LEDGER.memory(tape["name"], "tape", "tech", "AAPL")
    assert " On AAPL I am " in turns[0]["fallback"]                 # the numbers are in the rule line, so the number guard lets them through
    fresh()


def test_a_new_hire_starts_with_an_empty_card_and_a_name_nobody_has_a_record_under():
    F = fake.frames()
    scored_day(F)
    md = person("tech-md")
    old = md["name"]
    assert md["card"]["calls"] == 6
    A.LEDGER.record_calls("banks", "house", day_of(F, -3), [{"ticker": "JPM", "stance": "LONG", "weight": 0.1, "price": 10.0, "tape_score": 1.0,
                                                               "book_stand": "agree", "risk": "low", "people": {"md": A.SPARE_NAMES[0]}}])
    md["place"] = "exit"
    A.replace(A.rooms["tech"], md)
    assert md["name"] not in (old, A.SPARE_NAMES[0]) and md["name"] in A.SPARE_NAMES           # a spare name with a record is skipped
    assert md["card"]["calls"] == 0 and md["card"]["pending"] == 0 and md["card"]["since"] is None
    assert A.LEDGER.card(old, "md", "tech")["calls"] == 6          # the old record is kept, under the old name
    fresh()


# ---- the risk officer ----
def test_a_risk_cut_is_said_once_in_the_feed_and_the_fills_match_the_cut_weights():
    F = fake.frames()
    fresh(); market(F); A.feed.clear()
    tech = A.rooms["tech"]
    md = tech["people"][4]
    A.run_pass(tech)
    plain = dict(tech["targets"])
    assert tech["risk"]["cut"] is False and tech["risk"]["scale"] == 1.0 and tech["risk"]["actions"] == [] and tech["risk"]["refused"] is False
    assert tech["risk"]["say"].startswith("Risk has no objection") and not [f for f in A.feed if f["who"] == "Risk"]
    assert tech["risk"]["as_of"] == day_of(F, -2) and tech["risk"]["say"] in md["screen"]["lines"]
    fresh(); market(F); A.feed.clear()
    start = A.FUND.rooms["tech"]["start"]
    A.FUND.rooms["tech"]["peak"] = 400_000.0                        # the room is 16.7% under its highest value at a decision close
    A.run_pass(tech)
    risk = tech["risk"]
    spoke = [f for f in A.feed if f["who"] == "Risk"]
    assert len(spoke) == 1 and spoke[0]["title"] == "Risk officer" and spoke[0]["text"] == risk["say"] and spoke[0]["room"] == "Tech"
    assert A.feed.index(spoke[0]) == 24                             # after the six stocks were talked through, before the traders report
    assert risk["cut"] is True and risk["scale"] == 0.5 and [a["rule"] for a in risk["actions"]] == ["drawdown"]
    assert risk["drawdown"] == round(start / 400_000.0 - 1, 4) and "50%" in risk["say"]
    assert tech["targets"] == {t: round(w * 0.5, 4) for t, w in plain.items()} and any(tech["targets"].values())
    for t, th in tech["theses"].items():
        assert th["weight"] == tech["targets"][t] and th["weight_before_risk"] == plain[t]
    held = {p["ticker"]: p["qty"] for p in A.FUND.snapshot()["rooms"]["tech"]["positions"]}
    assert set(held) == {t for t, w in tech["targets"].items() if w}
    for t, qty in held.items():                                     # whole shares of the cut weight, at the decision close
        assert abs(qty * close(F, t, -2) - tech["targets"][t] * start) <= close(F, t, -2), t
    assert risk["say"] in md["screen"]["lines"] and room_state("tech")["risk"] == risk
    assert A.FUND.rooms["tech"]["peak"] == 400_000.0                # a lower value never lowers the peak
    fresh()


def test_targets_that_cannot_be_reviewed_leave_the_book_alone_and_the_feed_says_so():
    class Broken:
        id, name, activity = "house", "House rules", A.S.get("house").activity
        def decide(self, view, explain=True, book=None, risk=None):
            raise A.S.Refused("One of the targets is not a number.")
    fresh(); market(fake.frames()); A.feed.clear()
    tech, real = A.rooms["tech"], A.begin_pass
    A.begin_pass = lambda room: (Broken(), False)
    try:
        A.run_pass(tech)
    finally:
        A.begin_pass = real
    assert A.FUND.fills == [] and tech["phase"] == "holding" and tech["risk"]["refused"] is True and tech["risk"]["cut"] is False
    assert [(f["who"], f["title"], f["text"]) for f in A.feed] == [("Risk", "Risk officer", tech["risk"]["say"])]
    assert "One of the targets is not a number." in tech["risk"]["say"] and A.LEDGER.to_dict()["calls"] == []
    fresh()


# ---- costs ----
def test_trading_costs_and_short_borrow_are_each_charged_once():
    F = fake.frames()
    fresh(); market(upto(F, 1))
    banks = A.rooms["banks"]
    A.run_pass(banks)
    first, book = fills(), A.FUND.snapshot()["rooms"]["banks"]
    assert first and any(f[2] < 0 for f in first)                   # the Banks room is short on these prices
    assert all(abs(f[5] - abs(f[2] * f[3]) * A.BT.COST_BPS / 10_000) < 0.006 and at_close(F, f, -3) for f in first)
    assert book["costs"] == {"trading": round(sum(f[5] for f in first), 2), "borrow": 0.0} and book["borrow_through"] == day_of(F, -3)
    assert abs(book["cash"] - (book["start"] - sum(f[2] * f[3] for f in first) - book["costs"]["trading"])) < 0.02
    A.run_pass(banks)                                               # the same close again: nothing to trade, nothing to pay
    assert fills() == first and A.FUND.snapshot()["rooms"]["banks"]["costs"] == book["costs"]
    short = sum(-p["qty"] * close(F, p["ticker"], -2) for p in book["positions"] if p["qty"] < 0)
    market(F, new_book=False)
    A.run_pass(banks)                                               # the next close: one night of borrow, and a cost on the new fills only
    later, book2 = fills()[len(first):], A.FUND.snapshot()["rooms"]["banks"]
    assert book2["costs"]["borrow"] == round(short * A.BT.BORROW_PCT / 100 / 365, 2) > 0 and book2["borrow_through"] == day_of(F, -2)
    assert book2["costs"]["trading"] == round(sum(f[5] for f in first + later), 2)
    A.run_pass(banks)
    assert A.FUND.snapshot()["rooms"]["banks"]["costs"] == book2["costs"] and fills() == first + later
    s = state()
    assert s["fund"]["costs"] == book2["costs"] and s["fund"]["rooms"]["tech"]["costs"] == {"trading": 0.0, "borrow": 0.0}
    rows = dict(banks["people"][4]["screen"]["rows"][:7])
    paid = book2["costs"]
    assert rows["Costs paid"] == f"${paid['trading'] + paid['borrow']:,.2f}" and rows["Short borrow"] == f"${paid['borrow']:,.2f}"
    assert book2["nav"] == round(book2["cash"] + sum(p["value"] for p in book2["positions"]), 2)   # the costs came out of the room's cash
    fresh()


# ---- the idea lab ----
def lab_trial(n, verdict="survived", killed_by=None, by="Generator", at=None, spec=None, **more):
    """A trial as lab.py saves one, with made-up numbers. Running the real test takes minutes and belongs to test_lab.py."""
    spec = L.validate(spec or L.generate(n))
    name, summary, rules = L.describe(spec)
    part = lambda sharpe, a, b: {"start": a, "end": b, "sharpe": sharpe, "return_pct": 80.0, "max_drawdown_pct": -20.0, "trades": 300}
    detail = "Sharpe 0.31 after costs in 2015-2018, against 0.52 for holding the same stocks equally."
    t = {"id": L.spec_id(spec), "spec": spec, "name": name, "summary": summary, "rules": rules, "proposed_by": by,
         "fit": part(0.9, "2006-01-03", "2014-12-31"), "check": part(0.31 if killed_by else 0.8, "2015-01-02", "2018-12-31"),
         "equal_fit": part(0.5, "2006-01-03", "2014-12-31"), "equal_check": part(0.52, "2015-01-02", "2018-12-31"),
         "n_trials": n + 1, "luck_bar": 0.4, "years": 13.0, "periods": {"fit": list(L.FIT), "check": list(L.CHECK)},
         "gates": [{"gate": g, "passed": g != killed_by, "detail": detail if g == killed_by else "made up for a test"} for g in L.GATES],
         "verdict": verdict, "killed_by": killed_by, "reason": f"Killed by the {killed_by} check: {detail}" if killed_by else "It passed all 7 checks.",
         "tested_at": time.time() if at is None else at, "code": "made-up"}
    if verdict == "survived":
        t["holdout"] = {"start": "2019-01-02", "end": "2026-12-30", "return_pct": 41.5, "benchmark_pct": 160.2, "equal_pct": 120.4, "max_drawdown_pct": -18.3,
                        "sharpe": 0.61, "trades": 240, "costs_bps": 5.0, "curve": [["2019-01-02", 100.0]], "benchmark_curve": [["2019-01-02", 100.0]],
                        "note": "made up for a test", "strategy": t["id"], "beat_benchmark": False, "beat_equal": False}
    return {**t, **more}


def lab_file(*trials):
    """Write trials where lab.py would, through lab.py's own add and save."""
    saved = L.load(A.LAB_FILE)
    for t in trials:
        saved = L.add_trial(saved, t)
    L.save(A.LAB_FILE, saved)


def test_a_lab_survivor_can_be_picked_runs_a_pass_and_survives_a_restart():
    F = fake.frames()
    fresh(); market(upto(F, 1))
    lab_file(lab_trial(5, "killed", "check"), lab_trial(2))
    sid, dead = L.spec_id(L.generate(2)), L.spec_id(L.generate(5))
    try:
        assert sid not in A.S.STRATEGIES
        A.read_lab()
        assert A.lab_ids == [sid] and isinstance(A.S.get(sid), L.SpecStrategy) and dead not in A.S.STRATEGIES     # a killed idea is never a choice
        tech = A.rooms["tech"]
        on_menu = room_state("tech")["strategies"]
        assert [x["id"] for x in on_menu] == [x for x in A.S.STRATEGIES if x != sid] + [sid] and on_menu[-1]["lab"] is True
        assert (on_menu[-1]["return_pct"], on_menu[-1]["benchmark_pct"], on_menu[-1]["max_drawdown_pct"]) == (41.5, 160.2, -18.3)   # the lab's holdout record
        assert A.pick_strategy(A.Pick(room="tech", strategy=sid)) == {"ok": True, "room": "tech", "strategy": "house", "next_strategy": sid}
        market(F, new_book=False)                                   # the next day: the pick may start on the close it was made on
        A.run_pass(tech)
        assert tech["strategy"]["id"] == sid and tech["strategy"]["rules"] == A.S.get(sid).rules() and A.rooms["banks"]["strategy"]["id"] == "house"
        view = A.S.make_view({t: d.iloc[:-1] for t, d in F.items() if t in tech["tickers"] + ["SPY"]}, tech["tickers"], {}, tech["style"])
        assert tech["targets"] == A.S.get(sid).decide(view, explain=False).weights and any(tech["targets"].values())
        assert all(th["strategy"] == sid for th in tech["theses"].values()) and fills() and all(at_close(F, f, -2) for f in fills())
        assert {c["strategy"] for c in A.LEDGER.to_dict()["calls"]} == {sid} and set(tech["record"]) == {sid}
        shown = room_state("tech")
        assert shown["backtest"]["strategy"] == sid and shown["backtest"]["return_pct"] == 41.5 and shown["backtest_status"] == "ready"
        assert "made up for a test" in shown["backtest"]["note"]
        fresh(keep_lab_files=True)                                  # the server stops and starts again
        assert sid not in A.S.STRATEGIES and tech["strategy"]["id"] == "house"
        A.read_lab()                                                # __main__ registers the survivors before it loads the book
        assert A.load_state() and tech["strategy"]["id"] == sid and room_state("tech")["backtest"]["strategy"] == sid
        fresh()                                                     # stops again, and this time the lab's file is gone
        A.read_lab()
        assert A.load_state() and tech["strategy"]["id"] == "house" and tech["next_strategy"] is None and sid not in A.S.STRATEGIES
        try:
            A.pick_strategy(A.Pick(room="tech", strategy=sid))
            assert False, "an idea that is no longer registered cannot be picked"
        except A.HTTPException as e:
            assert e.status_code == 404
    finally:
        fresh()
    assert not [k for k, v in A.S.STRATEGIES.items() if isinstance(v, L.SpecStrategy)]


def test_a_room_menu_lists_the_three_newest_survivors_and_keeps_the_one_the_room_runs():
    fresh(); market(upto(fake.frames(), 1))
    ids = [L.spec_id(L.generate(n)) for n in range(5)]
    lab_file(*[lab_trial(n) for n in range(5)])
    try:
        A.read_lab()
        built_in = [x for x in A.S.STRATEGIES if x not in ids]
        assert A.lab_ids == ids[::-1] and built_in == ["house", "momentum", "trend", "reversion", "equal"]
        assert [x["id"] for x in A.rooms["tech"]["strategies"]] == built_in + ids[:1:-1]              # the three newest
        assert A.pick_strategy(A.Pick(room="energy", strategy=ids[0]))["next_strategy"] == ids[0]     # an older one can still be picked
        assert [x["id"] for x in A.rooms["energy"]["strategies"]] == built_in + [ids[0], ids[4], ids[3]]
        market(fake.frames(), new_book=False)                       # the next day: the pick may start
        A.run_pass(A.rooms["energy"])
        assert A.rooms["energy"]["strategy"]["id"] == ids[0] and [x["id"] for x in A.rooms["energy"]["strategies"]][-3:] == [ids[0], ids[4], ids[3]]
        lab = state()["lab"]
        assert [x["id"] for x in lab["survivors"]] == ids[::-1] and len(lab["incubator"]) == 5 and lab["trials"] == 5
        assert all(x["sleeve"] == "open" and x["return_pct"] == 41.5 and x["beat_benchmark"] is False for x in lab["survivors"])
        assert "curve" not in json.dumps(lab) and "curve" not in json.dumps(A.lab_trials)             # the holdout curves stay in lab.json
    finally:
        fresh()


class FakeTest:
    """Stands in for the lab.py process: nothing runs. finish() writes the trial lab.py would have saved."""
    def __init__(self, spec, by):
        self.spec, self.by, self.returncode = spec, by, None

    def poll(self):
        return self.returncode

    def finish(self, verdict="killed", killed_by=None, at=None, code=0, save=True):
        if save:
            lab_file(lab_trial(0, verdict, killed_by, by=self.by, at=at, spec=self.spec))
        self.returncode = code


def lab_bench(limit, every_s):
    """Set the lab's two settings for one test and make sure a test can never start the real lab.py."""
    started, real = [], (A.LAB_DAILY_TRIALS, A.LAB_EVERY_S, A.spawn_lab)
    def refuse(spec, by):
        raise AssertionError("a test must never start lab.py")
    def spawn(spec, by):
        started.append(FakeTest(spec, by))
        return started[-1]
    def restore():
        A.LAB_DAILY_TRIALS, A.LAB_EVERY_S, A.spawn_lab = real
        fresh()
    A.LAB_DAILY_TRIALS, A.LAB_EVERY_S, A.spawn_lab = limit, every_s, refuse
    run = {"proc": None, "next_at": 0.0, "day": "", "starts": 0, "asked": None, "failed": False}
    noon = time.mktime(time.localtime()[:3] + (12, 0, 0, 0, 0, -1))                 # today at noon, so no step of a test crosses midnight
    return started, spawn, run, noon, restore


def test_the_lab_tests_one_idea_at_a_time_and_stops_at_the_daily_limit():
    fresh(); market(fake.frames()); A.feed.clear()
    started, spawn, run, now, restore = lab_bench(limit=2, every_s=0.0)
    try:
        assert A.lab_tick(run, spawn, now) == "testing" and len(started) == 1 and started[0].by == "Generator"
        assert started[0].spec == L.generate(0) == L.next_idea(L.load(A.LAB_FILE))
        quant = A.feed[-1]
        assert (quant["who"], quant["title"], quant["room"]) == ("Quant", "Idea lab", "Idea lab") and quant["text"] == A.idea_line(started[0].spec, "Generator")
        assert quant["text"].startswith(f"Lab idea {L.spec_id(started[0].spec)[4:]} goes to testing, proposed by the generator. ")
        assert A.lab_tick(run, spawn, now + 1) == "testing" and len(started) == 1                    # one at a time
        started[0].finish("killed", "check", at=now + 2)
        assert A.lab_tick(run, spawn, now + 2) == "testing" and len(started) == 2                    # the verdict, then the next idea
        verdict = [f for f in A.feed if f["who"] == "Skeptic"][-1]
        assert verdict["title"] == "Idea lab, the checks" and verdict["text"] == (
            f"Killed: Lab idea {L.spec_id(started[0].spec)[4:]}, because it beat holding the stocks on 2006-2014 but not on 2015-2018. "
            "Sharpe 0.31 after costs in 2015-2018, against 0.52 for holding the same stocks equally.")
        assert started[1].spec != started[0].spec and not A.lab_ids
        started[1].finish("survived", at=now + 3)
        assert A.lab_tick(run, spawn, now + 3) == "done for today" and len(started) == 2
        sid = L.spec_id(started[1].spec)
        verdict = [f for f in A.feed if f["who"] == "Skeptic"][-1]["text"]
        assert verdict.startswith(f"Survived: Lab idea {sid[4:]} passed all 7 checks on older prices, which is not proof it will keep working.")
        assert "+41.5% against +160.2% for SPY" in verdict and verdict.endswith("It gets a $50,000 paper sleeve outside the fund.")
        assert sid in A.S.STRATEGIES and sid in A.incubator and A.lab_ids == [sid]                   # code registered it. Nobody voted
        lab = state()["lab"]
        assert (lab["status"], lab["trials"], lab["trials_today"], lab["daily_limit"]) == ("done for today", 2, 2, 2)
        assert [(x["id"], x["verdict"], x["killed_by"], x["by"]) for x in lab["recent"]] == [(sid, "survived", None, "Generator"),
                                                                                             (L.spec_id(started[0].spec), "killed", "check", "Generator")]
        assert set(lab["recent"][0]) == {"id", "name", "summary", "by", "tested_at", "verdict", "killed_by", "reason", "fit_sharpe", "check_sharpe",
                                         "equal_fit_sharpe", "equal_check_sharpe"}
        assert lab["recent"][1]["check_sharpe"] == 0.31 and lab["recent"][1]["equal_check_sharpe"] == 0.52 and "check" in lab["recent"][1]["reason"]
        assert lab["luck_bar"] == round(L.luck_bar(3, 13.0), 2) and [x["id"] for x in lab["survivors"]] == [sid] and len(lab["incubator"]) == 1
        for k in range(5):
            assert A.lab_tick(run, spawn, now + 10 + k) == "done for today"
        new_run = {"proc": None, "next_at": 0.0, "day": "", "starts": 0, "asked": None, "failed": False}
        assert A.lab_tick(new_run, spawn, now + 20) == "done for today" and len(started) == 2        # a restart is not a new allowance
        assert A.lab_tick(run, spawn, now + 86400) == "testing" and len(started) == 3                # the next day is
        assert len({json.dumps(x.spec, sort_keys=True) for x in started}) == 3
    finally:
        restore()


def test_ideas_are_spaced_out_and_a_test_that_fails_is_not_started_again_at_once():
    fresh(); A.feed.clear()
    started, spawn, run, now, restore = lab_bench(limit=6, every_s=300.0)
    try:
        assert A.lab_tick(run, spawn, now) == "testing"
        started[0].finish("killed", "fit", at=now + 1)
        assert A.lab_tick(run, spawn, now + 2) == "idle" and A.lab_tick(run, spawn, now + 299) == "idle" and len(started) == 1
        assert A.lab_tick(run, spawn, now + 300) == "testing" and len(started) == 2
        started[1].finish(code=1, save=False)                       # lab.py ended without recording a trial
        assert A.lab_tick(run, spawn, now + 301) == "failed" and len(started) == 2
        said = [f["text"] for f in A.feed if f["who"] == "Skeptic"]
        assert said[-1].startswith(f"No verdict on Lab idea {L.spec_id(started[1].spec)[4:]}: its test did not finish.") and len(said) == 2
        assert "exit code 1" in state()["lab"]["error"] and state()["lab"]["status"] == "failed"
        for later in (302, 900, 301 + A.LAB_RETRY_S - 1):
            assert A.lab_tick(run, spawn, now + later) == "failed" and len(started) == 2             # never a tight loop
        assert A.lab_tick(run, spawn, now + 301 + A.LAB_RETRY_S) == "testing" and len(started) == 3
        assert started[2].spec == started[1].spec and run["starts"] == 3                             # nothing was recorded, so it is tried again. The start still counted
        started[2].finish("killed", "luck", at=now + 301 + A.LAB_RETRY_S + 1)
        assert A.lab_tick(run, spawn, now + 301 + A.LAB_RETRY_S + 2) == "idle" and state()["lab"]["error"] is None
        assert len([f for f in A.feed if f["who"] == "Skeptic"]) == 3 and A.LAB_RETRY_S >= 1800
    finally:
        restore()


def test_a_test_that_fails_still_uses_up_one_of_the_days_ideas():
    fresh(); A.feed.clear()
    started, spawn, run, now, restore = lab_bench(limit=2, every_s=0.0)
    try:
        assert A.lab_tick(run, spawn, now) == "testing"
        started[0].finish(code=1, save=False)
        assert A.lab_tick(run, spawn, now + 1) == "failed"
        assert A.lab_tick(run, spawn, now + 1 + A.LAB_RETRY_S) == "testing" and len(started) == 2
        started[1].finish(code=3, save=False)
        assert A.lab_tick(run, spawn, now + 2 + A.LAB_RETRY_S) == "done for today"                   # two starts, nothing recorded: still the limit
        assert A.lab_tick(run, spawn, now + 3 + 2 * A.LAB_RETRY_S) == "done for today" and len(started) == 2 and state()["lab"]["trials"] == 0
    finally:
        restore()


def test_the_lab_worker_and_the_live_marks_never_run_in_a_test():
    import threading
    targets = {getattr(t, "_target", None) for t in threading.enumerate()}
    assert not targets & {A.lab_worker, A.quote_worker, A.data_worker, A.backtest_worker, A.room_worker}
    assert A.lab_run["proc"] is None and not (TMP / "lab.log").exists() and not A.LAB_HISTORY.exists()
    assert A.LAB_FILE.parent == TMP and A.INCUBATOR_FILE.parent == TMP and A.LEDGER.path is None


def test_with_claude_the_quant_proposes_and_code_checks_the_proposal():
    fresh()
    lab_file(lab_trial(0, "killed", "fit"), lab_trial(2))
    seen, real = {}, (A.agents.live, A.agents.propose)
    def propose(brief, schema, check, fallback):
        seen.update(brief=brief, schema=schema, check=check, fallback=fallback)
        return check({**L.generate(7), "terms": L.generate(7)["terms"][::-1]}), A.agents.QUANT
    def never(*a):
        raise AssertionError("no call may be made while Claude is off")
    try:
        saved = A.read_lab()
        A.agents.live, A.agents.propose = (lambda: False), never
        assert A.pick_idea(saved) == (L.next_idea(saved), "Generator")
        A.agents.live, A.agents.propose = (lambda: True), propose
        assert A.pick_idea(saved) == (L.generate(7), "Quant (Claude)")                # the answer in the lab's own canonical form
        assert seen["schema"] is L.SPEC_SCHEMA and seen["fallback"] == L.next_idea(saved) and seen["brief"] == L.brief(saved["trials"])
        assert "41.5" not in seen["brief"] and "160.2" not in seen["brief"] and "120.4" not in seen["brief"]     # no holdout number reaches the proposer
        for junk in ("buy AAPL at 100", {"terms": []}, {**L.generate(7), "weight": 1.0}, {**L.generate(7), "hold": 9}, L.generate(0), L.generate(2)):
            try:
                seen["check"](junk)                                 # outside the grammar, or an idea that was already tested
                assert False, junk
            except ValueError:
                pass
    finally:
        A.agents.live, A.agents.propose = real
        fresh()


# ---- the incubator ----
def test_the_incubator_steps_once_per_market_date_and_is_never_part_of_the_fund():
    F = fake.frames()
    fresh(); market(F)
    sid = L.spec_id(L.generate(1))                                  # two longs and two shorts in every room, redone weekly
    try:
        lab_file(lab_trial(1), lab_trial(2))
        A.read_lab()
        sleeve, book = A.incubator[sid], A.sleeve_funds[sid]
        assert sleeve["start"] == A.SLEEVE_START == 50_000.0 and sleeve["status"] == "open" and A.INCUBATOR_FILE.exists()
        assert "NOT part of the fund's $1,000,000" in state()["lab"]["note"] and book.start == 50_000.0
        aum = A.FUND.snapshot()["aum"]
        assert A.step_incubator(upto(F, 1)) == 2                    # both sleeves decide on F[-3], fill there, and are valued at F[-2]
        first, paid = fills(book), book.snapshot()["costs"]
        assert first and all(at_close(F, f, -3) for f in first) and paid["trading"] == round(sum(f[5] for f in first), 2) > 0
        assert sleeve["opened"] == sleeve["last_step"] == day_of(F, -3) and sleeve["marked"] == day_of(F, -2) and sleeve["days"] == 0
        assert A.step_incubator(upto(F, 1)) == 0 and fills(book) == first and book.snapshot()["costs"] == paid       # the same date again: nothing
        assert A.FUND.fills == [] and A.FUND.snapshot()["aum"] == aum == 1_000_000.0                                # the fund's own money is untouched
        row = next(x for x in state()["lab"]["incubator"] if x["id"] == sid)
        assert (row["status"], row["start"], row["strikes"], row["max_strikes"], row["days"], row["days_to_next_check"]) == ("open", 50_000.0, 0, 3, 0, 20)
        assert row["value"] == book.snapshot()["aum"] and row["return_pct"] == round((row["value"] / 50_000.0 - 1) * 100, 2)
        assert A.step_incubator(F) == 2 and sleeve["last_step"] == day_of(F, -2) and sleeve["days"] == 1            # the next market date
        later = fills(book)[len(first):]
        assert all(at_close(F, f, -2) for f in later) and A.step_incubator(F) == 0
        saved = json.loads(A.INCUBATOR_FILE.read_text())
        assert "NOT part of the fund" in saved["note"] and {x["id"] for x in saved["sleeves"]} == {sid, L.spec_id(L.generate(2))}
        kept = (len(fills(book)), sleeve["last_step"], sleeve["value"], sleeve["equal"])
        fresh(keep_lab_files=True)                                  # the server stops and starts again
        market(F)
        assert not A.incubator and A.load_incubator() == 2
        A.read_lab()
        again = A.incubator[sid]
        assert (len(fills(A.sleeve_funds[sid])), again["last_step"], again["value"], again["equal"]) == kept
        assert A.step_incubator(F) == 0 and len(fills(A.sleeve_funds[sid])) == kept[0]                              # still once per date
        A.INCUBATOR_FILE.write_text("not sleeves")                  # a file that cannot be read is moved aside, never written over
        assert A.load_incubator() == 0 and not A.INCUBATOR_FILE.exists()
        assert [x.read_text() for x in TMP.glob("incubator.json.unreadable-*")] == ["not sleeves"]
    finally:
        for x in TMP.glob("incubator.json.unreadable-*"):
            x.unlink()
        fresh()


def test_a_sleeve_never_sees_the_latest_close_when_it_decides():
    """Change the newest close and the sleeve's fills are identical. Only what it is worth moves."""
    F, sid, worlds = fake.frames(), L.spec_id(L.generate(1)), []
    try:
        for bump in (1.0, 1.3, 0.7):
            fresh(); market(F)
            lab_file(lab_trial(1))
            A.read_lab()
            assert A.step_incubator(bumped(upto(F, 1), -1, bump)) == 1
            s = A.incubator[sid]
            worlds.append((fills(A.sleeve_funds[sid]), s["opened"], s["equal"], s["value"], s["equal_value"]))
        assert worlds[0][:3] == worlds[1][:3] == worlds[2][:3] and worlds[0][0]
        assert len({w[3] for w in worlds}) == 3 and len({w[4] for w in worlds}) == 3
    finally:
        fresh()


def test_a_sleeve_is_closed_after_three_full_blocks_behind_holding_the_same_stocks():
    assert (A.STRIKE_DAYS, A.SLEEVE_STRIKES, A.SLEEVE_START) == (20, 3, 50_000.0)   # fixed before any sleeve existed. Not tuned
    s, day = A.new_sleeve("lab-test", "A test"), [0]
    def block(nav, equal):
        """Twenty market days that end with the sleeve at `nav` and the comparison at `equal`."""
        for k in range(A.STRIKE_DAYS):
            day[0] += 1
            s["equal"] = {"tech": equal}
            A.close_day(s, f"2027-{1 + day[0] // 28:02d}-{1 + day[0] % 28:02d}", nav)
    s["equal"] = {"tech": 50_000.0}
    A.close_day(s, "2027-01-01", 50_000.0)                          # the day it opens is day 0
    assert s["opened"] == "2027-01-01" and s["days"] == 0 and s["strikes"] == 0
    for k in range(A.STRIKE_DAYS - 1):                              # nineteen days behind is not yet a strike
        day[0] += 1
        A.close_day(s, f"2027-01-{2 + k:02d}", 40_000.0)
    assert s["strikes"] == 0 and s["checks"] == []
    day[0] += 1
    A.close_day(s, "2027-01-21", 49_000.0)                          # the twentieth: -2% against 0%
    assert s["strikes"] == 1 and s["checks"][-1] == {"from": "2027-01-01", "to": "2027-01-21", "sleeve_pct": -2.0, "equal_pct": 0.0, "strike": True}
    block(49_000.0, 50_000.0)                                       # level with it over the block: not behind
    assert s["strikes"] == 1 and s["checks"][-1]["strike"] is False
    block(49_980.0, 52_000.0)                                       # up 2%, but the stocks held equally made 4%
    assert s["strikes"] == 2 and s["status"] == "open"
    block(60_000.0, 52_000.0)                                       # a good block takes no strike away
    assert s["strikes"] == 2 and s["checks"][-1]["strike"] is False
    block(59_000.0, 52_000.0)
    assert s["strikes"] == 3 and s["status"] == "closed" and s["closed_on"] == s["last_step"] and s["value"] == 59_000.0 and s["days"] == 100
    row = A.sleeve_row(s)
    assert row["status"] == "closed" and row["days_to_next_check"] is None and row["strikes"] == row["max_strikes"] == 3
    F = fake.frames()
    assert A.step_sleeve(s, A.F.Fund(list(A.R.ROOMS), A.SLEEVE_START), A.S.get("equal"), F) is False and s["value"] == 59_000.0   # closed for good


# ---- live marks ----
def test_a_live_mark_moves_the_valuation_and_never_a_call():
    F = fake.frames()
    before = {t: d.copy() for t, d in F.items()}
    today, tech = day_of(F, -1), A.rooms["tech"]
    what = lambda: (fills(), dict(tech["targets"]), {t: (th["stance"], th["score"], th["weight"]) for t, th in tech["theses"].items()},
                    [{k: v for k, v in c.items() if k != "recorded_at"} for c in A.LEDGER.to_dict()["calls"]])
    fresh(); market(F)
    A.run_pass(tech)
    quiet, pnl = what(), [A.FUND.snapshot()["rooms"]["tech"]["pnl"]]
    for bump in (1.2, 0.8):
        fresh(); market(F)
        live = {t: (today, close(F, t, -1) * bump) for t in F}
        assert A.take_quotes(live) == 19
        assert A.data["prices"] is F and all(F[t].equals(before[t]) for t in F)                      # the daily frames are not touched
        assert A.data["prior"] == {t: close(F, t, -2) for t in F} and A.data["last"] == {t: px for t, (_, px) in live.items()}
        assert abs(A.data["day"]["AAPL"] - (live["AAPL"][1] / close(F, "AAPL", -2) - 1)) < 1e-12
        A.run_pass(tech)
        assert what() == quiet and quiet[0]                         # the same fills, targets, calls and scorecard entries
        pnl.append(A.FUND.snapshot()["rooms"]["tech"]["pnl"])
        s = state()
        assert next(x for x in s["tape"] if x["t"] == "AAPL")["last"] == round(live["AAPL"][1], 2) and s["market"]["spy"] == round(live["SPY"][1], 2)
        assert s["market"]["as_of"] == today and s["market"]["decided_on"] == day_of(F, -2) and s["quotes"]["used"] == 19 and s["quotes"]["at"]
    assert len(set(pnl)) == 3                                       # only what the book is worth moved
    points = len(A.FUND.history)
    for bump in (0.81, 0.82, 0.83):                                 # thirty seconds apart on a real day: one moving point, not three
        assert A.take_quotes({t: (today, close(F, t, -1) * bump) for t in F}) == 19
    assert len(A.FUND.history) <= points + 1 and A.FUND.history[-1][1] == A.FUND.snapshot()["aum"]
    fresh(); market(F)
    last = dict(A.data["last"])
    stale = {"AAPL": ("2099-01-01", 1.0), "MSFT": (day_of(F, -2), 1.0), "NVDA": (today, float("nan")), "AMD": (today, -5.0), "ZZZZ": (today, 5.0)}
    assert A.take_quotes(stale) == 0 and A.data["last"] == last and A.quotes["at"] is None           # another day's price, or no price, is not used
    fresh()


def test_live_marks_only_run_in_new_york_market_hours():
    import datetime
    at = lambda *a: datetime.datetime(*a, tzinfo=datetime.timezone.utc)
    assert A.market_open(at(2026, 12, 30, 14, 30)) and A.market_open(at(2026, 12, 30, 20, 59))       # 09:30 and 15:59 in New York, a Wednesday
    assert not A.market_open(at(2026, 12, 30, 14, 29)) and not A.market_open(at(2026, 12, 30, 21, 0))
    assert A.market_open(at(2026, 7, 1, 13, 30)) and not A.market_open(at(2026, 7, 1, 20, 0))        # summer time
    assert not A.market_open(at(2026, 12, 26, 16, 0)) and not A.market_open(at(2026, 12, 27, 16, 0))  # Saturday and Sunday
    assert A.QUOTE_REFRESH_S == 30.0 and A.setting("NO_SUCH_SETTING", 12) == 12


# ---- the report ----
def test_the_report_is_built_from_the_floor_and_its_page_escapes_everything():
    F = fake.frames()
    fresh(); market(F)
    try:
        lab_file(lab_trial(5, "killed", "check", by="<img src=x onerror=alert(1)>", reason="<script>alert(2)</script> Killed by the check."), lab_trial(1))
        A.read_lab()
        A.step_incubator(F)
        A.rooms["tech"]["people"][4]["name"] = "<b>Nora</b>"
        A.run_pass(A.rooms["tech"])
        rep = json.loads(A.report_json().body)
        assert set(rep) == {"made_at", "as_of", "decided_on", "paper", "fund", "track", "rooms", "risk", "people", "lab", "claude", "assumptions"}
        snap = A.FUND.snapshot()
        assert rep["fund"]["value"] == snap["aum"] and rep["fund"]["costs"]["total"] == round(snap["costs"]["trading"] + snap["costs"]["borrow"], 2) > 0
        assert rep["as_of"] == day_of(F, -1) and rep["decided_on"] == day_of(F, -2) and len(rep["people"]) == 15 and len(rep["rooms"]) == 3
        assert [t["verdict"] for t in rep["lab"]["trial_list"]] == ["survived", "killed"] and len(rep["lab"]["trial_list"][1]["gates"]) == 7
        assert rep["lab"]["incubator"][0]["start"] == 50_000.0 and len(rep["assumptions"]) == len(A.FLOOR_ASSUMPTIONS) + len(A.BT.ASSUMPTIONS)
        page = A.report_page().body.decode()
        assert "<script" not in page and "<img" not in page and "<b>Nora" not in page and "onerror=alert(1)>" not in page
        assert "&lt;script&gt;alert(2)&lt;/script&gt;" in page and "&lt;b&gt;Nora&lt;/b&gt;" in page and "&lt;img src=x onerror=alert(1)&gt;" in page
        assert "Paper only" in page and "NOT part of the fund" in page and "Risk has no objection" in page and "too few" in page
    finally:
        fresh()


# ---- added with the review of December 2026 ----
def ny(day: str, hour: int, minute: int = 0):
    """A moment on one date in New York, where the market's clock is."""
    import datetime
    from zoneinfo import ZoneInfo
    return datetime.datetime.fromisoformat(day).replace(hour=hour, minute=minute, tzinfo=ZoneInfo("America/New_York"))


def what_tech_did():
    tech = A.rooms["tech"]
    return (fills(), dict(tech["targets"]), {t: (th["stance"], th["score"], th["weight"], th["desk"]["book"]["say"]) for t, th in tech["theses"].items()},
            [{k: v for k, v in c.items() if k != "recorded_at"} for c in A.LEDGER.to_dict()["calls"]])


def test_company_figures_fetched_after_a_decision_close_never_reach_that_decision():
    """No hindsight: Yahoo's figures are today's. Change what is fetched after the close and the decision is identical."""
    F = fake.frames()
    tech, decided, newest = A.rooms["tech"], day_of(F, -3), day_of(F, -2)
    figures = lambda k: {t: {"shortName": f"{t} Inc", "forwardPE": 4.0 + 9 * ((n + k) % 6), "revenueGrowth": 0.6 - 0.2 * ((n + k) % 6), "profitMargins": 0.2}
                         for n, t in enumerate(tech["tickers"])}
    assert A.usable_from(ny(decided, 12, 59)) == decided and A.usable_from(ny(decided, 13, 0)) == A.usable_from(ny(decided, 23, 30)) > decided
    assert A.FIGURES_CUTOFF.hour == 13 and A.usable_from(ny(decided, 9, 30).astimezone(__import__("datetime").timezone.utc)) == decided
    seen = {}
    for name, fetched_at, k in (("none", None, 0), ("late", ny(decided, 16, 30), 0), ("later", ny(newest, 10, 0), 3), ("early", ny(decided, 9, 0), 0)):
        fresh(); market(upto(F, 1))                                 # the floor decides on F[-3]
        for t, info in figures(k).items() if fetched_at else ():
            A.take_info(t, info, now=fetched_at)
        A.run_pass(tech)
        seen[name] = what_tech_did()
        used = set(tech["figures"].values())
        assert used == ({decided} if name == "early" else {None}), name
    assert seen["none"] == seen["late"] == seen["later"] and seen["none"][0]           # fetched after the close: the same fills, targets and calls
    assert seen["early"][2] != seen["none"][2]                      # fetched before it: the desk does read them
    assert "Inc" in next(iter(A.rooms["tech"]["theses"].values()))["name"]
    fresh(); market(upto(F, 1))
    for t, info in figures(0).items():
        A.take_info(t, info, now=ny(decided, 16, 30))
    A.run_pass(tech)
    assert next(iter(tech["theses"].values()))["name"].endswith(" Inc") and what_tech_did()[:2] == seen["none"][:2]   # a name is a label and moves no trade
    market(F, new_book=False)                                       # the next day decides on F[-2], and the figures are a day old by then
    A.run_pass(tech)
    assert set(tech["figures"].values()) == {newest} and room_state("tech")["figures"]["AAPL"] == newest
    # one set per date, an empty fetch replaces nothing, and the dated sets survive a restart beside the book
    A.take_info("AAPL", {}, now=ny(newest, 11, 0))
    A.take_info("AAPL", {"forwardPE": 77.0}, now=ny(newest, 12, 0))
    assert [x["usable_from"] for x in A.figures["AAPL"]] == [newest] and A.figures["AAPL"][0]["info"] == {"forwardPE": 77.0}
    for d in range(1, 15):
        A.take_info("AAPL", {"forwardPE": float(d)}, now=ny(f"2030-01-{d:02d}", 10, 0))
    assert len(A.figures["AAPL"]) == A.KEEP_FIGURES == 10 and A.figures_at(["AAPL"], "2030-01-09")["AAPL"] == {"forwardPE": 9.0}
    assert A.figures_file() == A.STATE_FILE.with_name("figures.json") and TMP in A.figures_file().parents
    kept = json.loads(json.dumps(A.figures))
    A.save_figures(); A.figures.clear()
    assert A.load_figures() == len(kept) and A.figures == kept
    A.figures_file().write_text("not json")
    assert A.load_figures() == 0 and A.figures == kept             # a file that cannot be read changes nothing
    A.figures_file().unlink()
    fresh()


def test_a_stock_whose_newest_row_is_late_or_early_is_cut_at_the_same_day_as_the_rest():
    """No hindsight: the cut is by date. Rows after the decision date never reach a decision, whichever frame they are in."""
    F = fake.frames()
    fresh(); market(upto(F, 1)); A.run_pass(A.rooms["tech"])
    want = what_tech_did()                                          # the decision on F[-3], when every frame ends on F[-2]
    assert want[0] and all(at_close(F, f, -3) for f in want[0])
    for bump in (1.0, 1.6, 0.5):                                    # SPY's newest row has not arrived: the stocks run a day ahead of it
        G = bumped(bumped(F, -1, bump), -2, bump)
        ahead = {t: (d.iloc[:-1] if t in ("SPY", "MSFT") else d) for t, d in G.items()}
        assert all(d.index[-1] == F["SPY"].index[-3] for d in A.finished(ahead).values())
        fresh(); market(ahead); A.run_pass(A.rooms["tech"])
        assert what_tech_did() == want, bump
    fresh(); market(F); A.run_pass(A.rooms["tech"])
    full = what_tech_did()                                          # the decision on F[-2]
    late = {t: (d.iloc[:-1] if t in ("MSFT", "JPM") else d) for t, d in F.items()}     # two stocks' newest rows are late
    fresh(); market(late); A.run_pass(A.rooms["tech"])
    assert what_tech_did() == full and all(at_close(F, f, -2) for f in full[0])
    scored = lambda prices: (fresh(), market(upto(F, 1)), A.run_pass(A.rooms["tech"]), A.keep_score(prices), person("tech-md")["card"])[-1]
    assert scored(late) == scored(F) and scored(F)["calls"] == 6    # and the scorecards are handed the same cut
    fresh()


def test_the_track_record_is_written_at_daily_closes_and_never_at_a_live_mark():
    F = fake.frames()
    fresh(); market(upto(F, 1))
    tech = A.rooms["tech"]
    A.run_pass(tech)
    row = lambda: A.LEDGER.track()[-1]
    at_close_value = row()["aum"]
    assert row()["date"] == day_of(F, -2) and at_close_value == A.FUND.snapshot()["aum"]
    assert A.take_quotes({t: (day_of(F, -2), close(F, t, -2) * 1.3) for t in F}) == 19
    assert A.FUND.snapshot()["aum"] != at_close_value               # the page moves with the live mark
    A.record_today(); A.run_pass(tech)
    assert row() == {**row(), "date": day_of(F, -2), "aum": at_close_value} and row()["spy"] == round(close(F, "SPY", -2), 4)   # the record does not
    ahead = {t: (d.iloc[:-1] if t == "SPY" else d) for t, d in F.items()}              # the stocks have tomorrow's row before SPY does
    A.record_today(ahead)
    assert [r["date"] for r in A.LEDGER.track()] == [day_of(F, -2)] and row()["aum"] == at_close_value     # tomorrow's prices are not put under today
    # a day the server left half way is written once more at its finished closes when the next day appears
    half = bumped(F, -2, 0.8)                                       # F[-2] as it stood while that day was still in progress
    fresh(); market(upto(half, 1)); A.run_pass(tech)
    A.keep_score(upto(half, 1))
    midday = row()["aum"]
    market(F, new_book=False); A.keep_score(F)
    days = A.LEDGER.track()
    closes = {t: close(F, t, -2) for t in F}
    assert [r["date"] for r in days] == [day_of(F, -2), day_of(F, -1)] and days[0]["aum"] != midday
    assert days[0]["aum"] == round(sum(round(A.FUND.value_at(rid, closes), 2) for rid in A.R.ROOMS), 2) and days[1]["aum"] == A.FUND.snapshot()["aum"]
    fresh()


def test_a_restated_price_series_changes_the_shares_and_never_what_the_fund_is_worth():
    """A split or a dividend restates every old close. The book and the open calls follow it. No hindsight: only finished closes are compared."""
    F = fake.frames()
    split = {t: (d.assign(Close=d["Close"] * 0.5) if t == "AAPL" else d) for t, d in F.items()}       # AAPL splits 2 for 1 before F[-1]

    def day_after(prices):
        fresh(); market(upto(F, 1))
        A.take_prices(upto(F, 1))                                   # yesterday's download
        A.run_pass(A.rooms["tech"])
        held = {p["ticker"]: p["qty"] for p in A.FUND.snapshot()["rooms"]["tech"]["positions"]}
        A.feed.clear()
        A.take_prices(prices)                                       # today's
        calls = {c["ticker"]: {k: v for k, v in c.items() if k != "recorded_at"} for c in A.LEDGER.to_dict()["calls"]}
        return held, {p["ticker"]: p["qty"] for p in A.FUND.snapshot()["rooms"]["tech"]["positions"]}, A.FUND.snapshot(), calls, list(A.feed)

    held, plain_qty, plain, plain_calls, quiet = day_after(F)
    held2, split_qty, after, split_calls, said = day_after(split)
    assert held == held2 == plain_qty and held.get("AAPL") and not [f for f in quiet if f["who"] == "Back office"]
    assert split_qty == {**held, "AAPL": 2 * held["AAPL"]}          # twice the shares at half the price
    assert abs(after["aum"] - plain["aum"]) < 0.02 and abs(after["day_pnl"] - plain["day_pnl"]) < 0.02
    assert split_calls["AAPL"]["price"] == round(plain_calls["AAPL"]["price"] * 0.5, 6) and split_calls["AAPL"]["price_as_called"] == plain_calls["AAPL"]["price"]
    assert {k: v for k, v in split_calls["AAPL"].items() if k.startswith(("ret_", "bp", "edge"))} == \
           {k: v for k, v in plain_calls["AAPL"].items() if k.startswith(("ret_", "bp", "edge"))}      # and it is scored exactly as it would have been
    assert split_calls["MSFT"] == plain_calls["MSFT"] and "price_as_called" not in plain_calls["AAPL"]
    assert [f["who"] for f in said if f["who"] == "Back office"] == ["Back office"] and "AAPL" in said[[f["who"] for f in said].index("Back office")]["text"]
    assert A.FUND.basis["AAPL"]["date"] == day_of(F, -2)            # only finished closes are kept for the next comparison
    newest = bumped(split, -1, 3.0)                                 # the same day with another newest row: nothing is restated by an unfinished close
    A.feed.clear(); A.take_prices(newest)
    assert not [f for f in A.feed if f["who"] == "Back office"] and {p["ticker"]: p["qty"] for p in A.FUND.snapshot()["rooms"]["tech"]["positions"]} == split_qty
    assert any("adjusted closes" in x and "dividend" in x for x in A.FLOOR_ASSUMPTIONS)
    fresh()


def test_a_pick_with_no_date_waits_for_the_next_close_like_any_other():
    F = fake.frames()
    fresh(); market(upto(F, 1))
    tech = A.rooms["tech"]
    tech["next_strategy"] = "trend"                                 # as an older version saved it: no date
    A.run_pass(tech)
    assert tech["strategy"]["id"] == "house" and tech["next_strategy"] == "trend" and tech["next_strategy_from"] == day_of(F, -2)
    assert json.loads(A.STATE_FILE.read_text())["strategies"]["tech"] == {"active": "house", "next": "trend", "next_from": day_of(F, -2)}
    market(F, new_book=False)
    A.run_pass(tech)
    assert tech["strategy"]["id"] == "trend" and tech["next_strategy"] is None
    A.pick_strategy(A.Pick(room="tech", strategy="equal"))
    assert tech["next_strategy_from"] == day_of(F, -1)
    A.pick_strategy(A.Pick(room="tech", strategy="trend"))          # picking the active one cancels, and the date goes with it
    assert tech["next_strategy"] is None and tech["next_strategy_from"] is None and not A.pick_due(tech)
    fresh()


def test_a_new_hire_is_not_handed_the_calls_of_the_person_they_replaced_on_the_same_close():
    F = fake.frames()
    fresh(); market(upto(F, 1))
    tech, md = A.rooms["tech"], person("tech-md")
    A.run_pass(tech)
    old = md["name"]
    assert md["card"]["pending"] == 6
    md["place"] = "exit"
    A.replace(tech, md)
    A.run_pass(tech)                                                # the same close again, with the new hire at the desk
    assert md["name"] != old and md["card"]["pending"] == 0 and md["card"]["since"] is None
    assert A.LEDGER.card(old, "md", "tech")["pending"] == 6 and {c["people"]["md"] for c in A.LEDGER.to_dict()["calls"]} == {old}
    fresh()


def test_a_book_that_cannot_be_read_is_moved_aside_and_never_written_over():
    fresh()
    A.STATE_FILE.unlink(missing_ok=True)
    assert A.open_book() == "new" and not list(TMP.glob("book.json.unreadable-*"))
    A.save_state()
    good = A.STATE_FILE.read_text()
    assert A.open_book() == "loaded" and A.STATE_FILE.read_text() == good
    for junk in ('{"version": 2, "fund": {"rooms": "half a fi', json.dumps({**json.loads(good), "staff": {"tech-md": {"name": "Ivy"}}})):
        for old in TMP.glob("book.json.unreadable-*"):
            old.unlink()
        A.STATE_FILE.write_text(junk)
        import contextlib, io
        with contextlib.redirect_stdout(io.StringIO()) as out:
            assert A.open_book() == "set aside"
        aside = list(TMP.glob("book.json.unreadable-*"))
        assert len(aside) == 1 and aside[0].read_text() == junk and not A.STATE_FILE.exists() and "moved aside" in out.getvalue()
        assert A.FUND.snapshot()["aum"] == 1_000_000.0 and A.FUND.fills == []
        A.save_state()                                              # the new fund's first save
        assert aside[0].read_text() == junk and A.STATE_FILE.exists()
    for old in TMP.glob("book.json.unreadable-*"):
        old.unlink()
    fresh()


def test_a_pass_that_breaks_never_ends_the_room_and_talk_that_breaks_never_ends_a_pass():
    fresh(); market(fake.frames()); A.feed.clear()
    tech, real = A.rooms["tech"], A.run_pass
    def broken(room):
        raise TypeError("'<' not supported between instances of 'str' and 'float'")
    A.run_pass = broken
    try:
        assert A.room_turn(tech) == "failed" and A.room_turn(tech) == "failed"
    finally:
        A.run_pass = real
    assert "TypeError" in tech["error"] and tech["phase"] == "holding" and room_state("tech")["error"] == tech["error"]
    assert [f["who"] for f in A.feed] == ["Front desk"] and "holds what it has" in A.feed[0]["text"]     # said once, not on every try
    assert A.room_turn(tech) == "done" and tech["error"] is None and fills()
    kept = A.data["prices"]
    A.data["prices"] = {}
    assert A.room_turn(tech) == "waiting" and tech["phase"] == "waiting for data"
    A.data["prices"] = kept
    old = agents.enabled, agents.reply, agents.line
    def bad(*a, **k):
        raise KeyError("content")
    agents.enabled, agents.reply, agents.line = (lambda: True), bad, bad
    try:
        assert A.say(tech, person("tech-md"), "The rule line.") == "The rule line."
        assert A.say(tech, person("tech-md"), "Said to the owner.", "The owner hit you.") == "Said to the owner."
    finally:
        agents.enabled, agents.reply, agents.line = old
    assert A.R.clean_info({"shortName": "Apple Inc.", "forwardPE": "Infinity", "trailingPE": float("nan"), "revenueGrowth": 0.1, "marketCap": True,
                           "profitMargins": float("inf"), "earningsGrowth": None, "other": 1}) == {"shortName": "Apple Inc.", "revenueGrowth": 0.1}
    assert A.R.clean_info(None) == {} and A.R.clean_info({"shortName": 7}) == {}
    fresh()


def test_only_one_thread_at_a_time_writes_the_book_or_the_sleeves():
    import threading
    fresh()
    seen, real = [], A.FUND.to_dict
    A.FUND.to_dict = lambda: (seen.append(A.save_lock.locked()), real())[1]
    A.save_state()
    assert seen == [True] and not A.save_lock.locked() and json.loads(A.STATE_FILE.read_text())["fund"]["start"] == 1_000_000.0

    class Watched(type(TMP)):
        """A path that notes, each time it is written, whether another thread could have taken the incubator's lock."""
        def write_text(self, *a, **k):
            free = []
            t = threading.Thread(target=lambda: free.append(A.inc_lock.acquire(blocking=False) and (A.inc_lock.release() or True)))
            t.start(); t.join()
            seen.append(free[0])
            return super().write_text(*a, **k)
    old = A.INCUBATOR_FILE
    A.INCUBATOR_FILE = Watched(TMP / "incubator.json")
    try:
        with A.inc_lock:
            A.incubator["lab-x"], A.sleeve_funds["lab-x"] = A.new_sleeve("lab-x", "X"), A.F.Fund(list(A.R.ROOMS), A.SLEEVE_START)
        A.save_incubator()
    finally:
        A.INCUBATOR_FILE = old
    assert seen == [True, False] and json.loads(old.read_text())["sleeves"][0]["id"] == "lab-x"       # written while the lock was still held
    fresh()


def test_a_failed_price_download_is_said_plainly_and_tried_again_more_and_more_slowly():
    F = fake.frames()
    fresh(); market(F)
    A.data["prices_at"], calls = 0.0, []
    def nothing():
        calls.append("empty")
        return {}
    def down():
        calls.append("down")
        raise ConnectionError("no route to host")
    now = 1_900_000_000.0
    assert A.refresh_prices(now, nothing) is False and "only 0 of 19 symbols" in A.data["error"] and "Trying again in 1 minute." in A.data["error"]
    assert A.refresh_prices(now + 20, nothing) is False and A.refresh_prices(now + 59, nothing) is False and calls == ["empty"]   # not every twenty seconds
    assert A.refresh_prices(now + 60, down) is False and "The price download failed (ConnectionError" in A.data["error"] and "2 minutes" in A.data["error"]
    assert "keeps the prices it has" in A.data["error"] and state()["error"] == A.data["error"]
    t, waits = now + 60, []
    for _ in range(6):
        t = A.feeds["next_at"]
        assert A.refresh_prices(t - 1, nothing) is False and A.refresh_prices(t, nothing) is False
        waits.append(A.feeds["next_at"] - t)
    assert waits == [240, 480, 900, 900, 900, 900] and (A.RETRY_FIRST_S, A.RETRY_MOST_S) == (60, 900)    # doubling, never past the usual quarter hour
    short = {k: v for k, v in F.items() if k != "GS"}
    assert A.refresh_prices(A.feeds["next_at"], lambda: short) is True and A.feeds == {"fails": 0, "next_at": 0.0}
    assert "no prices for GS" in A.data["error"] and A.data["prices"] is short
    assert A.refresh_prices(A.data["prices_at"] + 10, down) is False and calls.count("down") == 1         # not due yet: nothing is fetched
    assert A.refresh_prices(A.data["prices_at"] + A.PRICE_REFRESH_S + 1, lambda: F) is True and A.data["error"] is None and A.data["prices"] is F
    fresh()


def test_helpers_run_at_low_priority_without_a_fork_hook_and_end_with_the_server():
    class Proc:
        def __init__(self, running):
            self.running, self.ended = running, False
        def poll(self):
            return None if self.running else 0
        def terminate(self):
            self.ended, self.running = True, False
    started, real, kept = [], A.subprocess.Popen, list(A.helpers)
    def popen(cmd, **how):
        started.append((cmd, how))
        return Proc(True)
    A.subprocess.Popen, A.helpers[:] = popen, [Proc(False)]
    try:
        proc = A.start_helper("lab.py", ["--state", "x.json"], TMP / "helper.log")
        cmd, how = started[0]
        assert "preexec_fn" not in how and how["cwd"] == A.ROOT and cmd[-4:] == [sys.executable, str(A.ROOT / "lab.py"), "--state", "x.json"]
        assert cmd[:-4] in ([], [A.shutil.which("nice"), "-n", "10"]) and (not A.shutil.which("nice") or cmd[1:3] == ["-n", "10"])
        assert A.helpers == [proc]                                  # the one that had already ended is forgotten
        A.helpers.append(Proc(False))
        assert A.stop_helpers() == 1 and proc.ended and A.helpers == [] and A.stop_helpers() == 0
    finally:
        A.subprocess.Popen, A.helpers[:] = real, kept
    (TMP / "helper.log").unlink(missing_ok=True)


def test_a_verdict_that_was_saved_stands_whatever_the_exit_code_and_says_what_claude_knew():
    fresh(); A.feed.clear()
    started, spawn, run, now, restore = lab_bench(limit=6, every_s=300.0)
    try:
        assert A.lab_tick(run, spawn, now) == "testing"
        started[0].finish("killed", "fit", at=now + 1, code=3)      # the trial is on file, and the process then ended badly
        assert A.lab_tick(run, spawn, now + 2) == "idle" and run["failed"] is False and state()["lab"]["error"] is None
        said = [f["text"] for f in A.feed if f["who"] == "Skeptic"]
        assert len(said) == 1 and said[0].startswith("Killed: ")
    finally:
        restore()
    plain, model = A.verdict_line(lab_trial(2)), A.verdict_line(lab_trial(2, by=agents.QUANT))
    extra = " Claude proposed this rule and was trained on text written in those years, so they are not a clean test of it."
    assert "Claude" in agents.QUANT and "Claude" not in plain and model == plain.replace(" It gets a $50,000", extra + " It gets a $50,000")
    assert any("Claude was trained on text written during them" in x for x in A.FLOOR_ASSUMPTIONS)


def asgi_get(path: str, host: str) -> int:
    """The status the server answers one GET with, asked the way a browser would, without a network."""
    import asyncio
    sent = []
    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}
    async def send(message):
        sent.append(message)
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET", "scheme": "http", "path": path, "raw_path": path.encode(),
             "query_string": b"", "root_path": "", "headers": [(b"host", host.encode())], "client": ("127.0.0.1", 50000), "server": ("127.0.0.1", 8060)}
    asyncio.run(A.app(scope, receive, send))
    return next(m["status"] for m in sent if m["type"] == "http.response.start")


def test_the_server_answers_only_to_its_own_two_names():
    fresh()
    assert A.HOSTS == ["127.0.0.1", "localhost"]
    assert asgi_get("/api/state", "127.0.0.1:8060") == 200 and asgi_get("/api/state", "localhost:8062") == 200
    for other in ("evil.example", "evil.example:8060", "127.0.0.1.evil.example", "192.168.1.20:8060", ""):
        assert asgi_get("/api/state", other) == 400, other          # a page on another site cannot reach the fund by pointing its own name here


class Cash:
    """A rule that never holds anything. Only for testing what a sleeve is compared with."""
    id = name = "cash"
    def decide(self, view, explain=False, book=None, risk=None):
        from types import SimpleNamespace
        return SimpleNamespace(weights={})


def stepped(strat, frames, steps, sleeve=None):
    """A sleeve stepped once a day over the last `steps` days of `frames`."""
    sleeve, fund = sleeve or A.new_sleeve("lab-t", "T"), A.F.Fund(list(A.R.ROOMS), A.SLEEVE_START)
    for k in range(steps, 0, -1):
        A.step_sleeve(sleeve, fund, strat, upto(frames, k))
    return sleeve


def test_a_sleeve_is_judged_against_holding_the_stocks_with_as_much_in_the_market_as_it_had():
    up = fake.steady({t: 0.002 for t in fake.TICKERS}, days=420)   # every stock rises a fifth of a percent a day
    cash = stepped(Cash(), up, 24)
    check = cash["checks"][0]
    assert len(cash["checks"]) == 1 and check["sleeve_pct"] == 0.0 and check["equal_pct"] > 4.0
    assert check["fair_pct"] == 0.0 and check["strike"] is False and cash["strikes"] == 0       # in cash by its own rule: level with cash, not struck
    assert cash["net"] == {rid: 0.0 for rid in A.R.ROOMS} and cash["fair_value"] == A.SLEEVE_START < cash["equal_value"]
    row = A.sleeve_row(cash)
    assert row["fair_pct"] == 0.0 and row["behind"] is False and row["equal_pct"] > 4.0 and "fair" in cash["rows"][-1]
    full = stepped(A.S.get("equal"), up, 24)                        # holding everything, under the book's limits
    assert all(0.85 < x < 0.92 for x in full["net"].values())
    seen = full["checks"][0]
    assert 0.85 * seen["equal_pct"] < seen["fair_pct"] < 0.92 * seen["equal_pct"] and abs(seen["sleeve_pct"] - seen["fair_pct"]) < 0.25
    # no hindsight: the share in the market is read off the book before the move it is applied to
    F = fake.frames()
    a, b = stepped(A.S.get("momentum"), F, 30), stepped(A.S.get("momentum"), fake.changed_after(F, F["SPY"].index[-3]), 30)
    assert a["rows"] == b["rows"] and a["net"] == b["net"] and a["fair"] == b["fair"] and a["fair_value"] != b["fair_value"]
    # a sleeve saved before this line existed: its running block is judged the old way, the next one the new way
    old = A.new_sleeve("lab-o", "O")
    for k in ("fair", "net", "fair_value"):
        del old[k]
    old.update(opened="2020-01-01", last_step="2020-01-01", equal={rid: 20_000.0 for rid in A.R.ROOMS}, equal_at=str(up["SPY"].index[-30].date()),
               block={"from": "2020-01-01", "nav": 50_000.0, "equal": 60_000.0, "days": 0})
    old = stepped(Cash(), up, 24, {**A.new_sleeve("lab-o", "O"), **old, "fair": None, "net": None})
    assert "fair_pct" not in old["checks"][0] and old["checks"][0]["strike"] is True and old["fair"] is not None and "fair" in old["block"]
    assert "with as much money in the market as the sleeve itself had" in A.SLEEVE_NOTE and "NOT part of the fund's $1,000,000" in A.SLEEVE_NOTE
    assert (A.SLEEVE_START, A.STRIKE_DAYS, A.SLEEVE_STRIKES) == (50_000.0, 20, 3)


def test_a_relative_data_dir_is_one_full_path_whatever_folder_a_process_starts_in():
    """The server starts its helpers in the code's folder. A relative DATA_DIR must not mean a different folder to each of them."""
    code = f"import sys; sys.path.insert(0, {str(A.ROOT)!r}); import app; print(app.DATA_DIR); print(app.STATE_FILE); print(app.figures_file())"
    env = {**os.environ, "DATA_DIR": "kept/here"}
    out = subprocess.run([sys.executable, "-c", code], cwd=TMP, env=env, capture_output=True, text=True, timeout=120).stdout.split("\n")
    where = Path(os.path.realpath(TMP)) / "kept" / "here"          # the folder the process was started in, by its real name
    assert out[:3] == [str(where), str(where / "book.json"), str(where / "figures.json")] and Path(out[0]).is_absolute()
    assert not where.exists()                                       # and importing the app still writes nothing
    assert A.DATA_DIR.is_absolute() and "os.path.abspath" in (A.ROOT / "backtest.py").read_text().split('ap.add_argument("--out"')[1][:200]


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("ok", t.__name__)
    print(len(tests), "passed")
