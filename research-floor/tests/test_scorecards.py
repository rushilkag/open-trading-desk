"""Scorecard tests. No network: prices are made up in fake_prices.py or typed in here, and every file goes in a temp folder.

  python -m pytest research-floor/tests/test_scorecards.py     (or: python tests/test_scorecards.py)
"""
import json
import re
import sys
import tempfile
import threading
from datetime import date
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fake_prices as fake  # noqa: E402
import scorecards as SC  # noqa: E402
import strategies as S  # noqa: E402

TMP = Path(tempfile.mkdtemp())                                  # never the real data/ folder
TECH = fake.TICKERS[:6]
STAFF = {"tape": "Maya", "book": "Leo", "long": "Priya", "short": "Sam", "md": "Nora"}
D0, D1, D2 = "2026-12-28", "2026-12-29", "2026-12-30"
DATES = [f"2026-11-{d:02d}" for d in range(2, 31)]
AS_MADE = ("room", "strategy", "as_of", "ticker", "stance", "weight", "price", "tape_score", "book_stand", "risk", "people")
N = 500                                                         # the row of fake.frames() the calls are made on


def call(ticker, price=100.0, stance="LONG", weight=0.15, tape=0.5, stand="agree", risk="low", people=STAFF):
    return {"ticker": ticker, "stance": stance, "weight": weight, "price": price, "tape_score": tape, "book_stand": stand,
            "risk": risk, "people": dict(people)}


def day(frames, n):
    return str(frames["SPY"].index[n].date())


def floor_calls(frames, n=N, **kw):
    """Six calls made on row n, each at that row's close."""
    return [call(t, float(frames[t]["Close"].iloc[n]), **kw) for t in TECH]


def made_on(frames, n=N, **kw):
    L = SC.Ledger()
    assert L.record_calls("tech", "trend", day(frames, n), floor_calls(frames, n, **kw)) == 6
    return L


def as_made(L):
    return [{k: r[k] for k in AS_MADE} for r in L.to_dict()["calls"]]


def scores(L):
    return [{k: v for k, v in r.items() if k not in AS_MADE and k != "recorded_at"} for r in L.to_dict()["calls"]]


def moved(**pct):
    """Closes for a call made on D0 at 100: each stock moves by its percentage by D1."""
    return {t: {D0: 100.0, D1: 100.0 * (1 + p / 100)} for t, p in pct.items()}


def play(L, outcomes, ticker="NVDA", start=0, room="tech", people=STAFF, **kw):
    """One call a day at 100, each scored the next day: R the stock rises 2%, F it falls 2.1%, P it closes flat."""
    for i, o in enumerate(outcomes):
        d0, d1 = DATES[start + i], DATES[start + i + 1]
        assert L.record_calls(room, "house", d0, [call(ticker, people=people, **kw)]) == 1
        assert L.score({ticker: {d0: 100.0, d1: {"R": 102.0, "F": 97.9, "P": 100.0}[o]}}) == 1


def numbers(text):
    """Every figure in a piece of text, the way agents.numbers() reads them."""
    return {f"{float(m.replace(',', '')):.6f}".rstrip("0").rstrip(".") for m in re.findall(r"\d[\d,]*(?:\.\d+)?", text)}


# ---- no hindsight ------------------------------------------------------------------------------------
def test_a_call_is_scored_only_with_closes_dated_after_the_decision():
    frames = fake.frames()
    L, D = made_on(frames), day(frames, N)
    assert L.score({t: f.iloc[:N + 1] for t, f in frames.items()}) == 0            # nothing is dated after the decision yet
    assert L.card("Nora", "md", "tech")["pending"] == 6 and L.card("Nora", "md", "tech")["calls"] == 0
    assert L.score(frames) == 6
    for r in L.to_dict()["calls"]:
        c = frames[r["ticker"]]["Close"]
        assert r["price"] == float(c.iloc[N]) and r["as_of"] == D
        for h in (1, 5, 21):
            assert r[f"ret_{h}d"] == round(float(c.iloc[N + h]) / r["price"] - 1, 6)
            assert r[f"date_{h}d"] == day(frames, N + h) > D
    wrecked = {t: f.copy() for t, f in frames.items()}                             # a different past, the same future
    for f in wrecked.values():
        f.iloc[:N + 1, f.columns.get_loc("Close")] *= np.random.default_rng(3).uniform(0.2, 5.0, N + 1)
    M = made_on(frames)
    assert M.score(wrecked) == 6 and scores(M) == scores(L)                        # no close on or before the decision was read
    typed = {t: {str(d.date()): float(c) for d, c in f["Close"].items()} for t, f in frames.items()}
    P = made_on(frames)
    assert P.score(typed) == 6 and scores(P) == scores(L)                          # plain {date: close} gives the same answer


def test_changing_later_closes_changes_scores_but_never_a_recorded_call():
    frames = fake.frames()
    other = fake.changed_after(frames, day(frames, N))
    L, M = made_on(frames), made_on(other)
    before = as_made(L)
    assert before == as_made(M)                                                    # the same past: the same calls, to the last digit
    assert L.score(frames) == 6 and M.score(other) == 6
    assert as_made(L) == before == as_made(M)                                      # scoring changed nothing that was recorded
    assert all(a["ret_1d"] != b["ret_1d"] and a["bp"] != b["bp"] for a, b in zip(scores(L), scores(M)))


def test_a_score_reads_no_close_past_its_own_horizon():
    frames = fake.frames()
    L = made_on(frames)
    L.score(frames)
    for h, same, differ in ((1, ["ret_1d", "bp", "edge_bp"], ["ret_5d", "ret_21d"]), (5, ["ret_1d", "ret_5d"], ["ret_21d"])):
        M = made_on(frames)
        M.score(fake.changed_after(frames, day(frames, N + h)))
        for a, b in zip(scores(L), scores(M)):
            assert all(a[k] == b[k] for k in same) and all(a[k] != b[k] for k in differ)


def test_scores_arrive_as_later_closes_do_and_are_kept_once_made():
    frames = fake.frames()
    L, upto = made_on(frames), lambda k: {t: f.iloc[:k] for t, f in frames.items()}
    assert L.score(upto(N + 2)) == 6 and all("ret_1d" in s and "ret_5d" not in s for s in scores(L))
    first = [s["ret_1d"] for s in scores(L)]
    assert L.score(upto(N + 2)) == 0 and L.score(upto(N + 5)) == 0                 # four later closes: still only the 1-day score
    assert L.score(upto(N + 6)) == 6 and all("ret_5d" in s and "ret_21d" not in s for s in scores(L))
    assert L.score(upto(N + 21)) == 0 and L.score(upto(N + 22)) == 6 and L.score(frames) == 0
    assert L.score(fake.changed_after(frames, day(frames, N))) == 0                # a revised history does not re-open a score
    assert [s["ret_1d"] for s in scores(L)] == first and L.card("Nora", "md", "tech")["pending"] == 0


def test_closes_that_do_not_reach_back_to_the_decision_leave_the_call_waiting():
    """With only some later dates on hand, the first of them might not be the next trading day. The ledger does not guess."""
    L = SC.Ledger()
    L.record_calls("tech", "house", D0, [call("NVDA")])
    assert L.score({"NVDA": {D2: 120.0}}) == 0 and L.score({"AMD": {D0: 1.0, D1: 2.0}}) == 0 and L.score({}) == 0
    assert L.score({"NVDA": {D0: 55.5, D1: 110.0, D2: 120.0}}) == 1                # D0's own close (55.5) is on hand and never read
    assert L.to_dict()["calls"][0]["ret_1d"] == 0.1 and L.to_dict()["calls"][0]["date_1d"] == D1


def test_a_gap_in_the_dates_leaves_the_call_waiting_for_the_real_next_day():
    """The decision date itself has to be among the dates. Some older date is not enough to know which day comes next."""
    L = SC.Ledger()
    L.record_calls("tech", "house", "2026-11-02", [call("NVDA")])
    assert L.score({"NVDA": {"2026-10-01": 90.0, "2026-11-16": 150.0}}) == 0       # two weeks on is not the next day
    assert L.card("Nora", "md", "tech")["pending"] == 1
    assert L.score({"NVDA": {"2026-10-01": 90.0, "2026-11-02": 100.0, "2026-11-03": 98.0, "2026-11-16": 150.0}}) == 1
    rec = L.to_dict()["calls"][0]
    assert (rec["ret_1d"], rec["date_1d"]) == (-0.02, "2026-11-03") and "ret_5d" not in rec


def test_what_the_close_on_the_decision_date_was_never_decides_anything():
    """Only the date of that row is looked at. Whatever price sits in it, a number or none, the score is the same."""
    seen = []
    for past in (100.0, 55.5, 0.0, -3.0, float("nan"), None, "?"):
        L = SC.Ledger()
        L.record_calls("tech", "house", D0, [call("A"), call("B", stance="SHORT", weight=-0.1)])
        assert L.score({"A": {D0: past, D1: 110.0}, "B": {"2026-12-01": past, D0: past, D1: 95.0}}) == 2, past
        seen.append(scores(L))
    assert all(s == seen[0] for s in seen) and [s["ret_1d"] for s in seen[0]] == [0.1, -0.05]


def test_a_stock_with_a_day_missing_is_scored_a_day_late_and_kept_out_of_the_others_edge():
    """A close that cannot be used is not a close. The stock is scored with its next real one, the date used is
    written down, and its two-day move is not what the room's one-day moves are measured against."""
    L = SC.Ledger()
    L.record_calls("tech", "house", D0, [call("A"), call("B"), call("C")])
    closes = {"A": {D0: 100.0, D1: 101.0, D2: 102.0}, "B": {D0: 100.0, D1: float("nan"), D2: 110.0}, "C": {D0: 100.0, D1: 103.0, D2: 90.0}}
    assert L.score({t: {d: c for d, c in days.items() if d != D2} for t, days in closes.items()}) == 2   # B has no close yet
    assert L.card("Nora", "md", "tech")["pending"] == 1
    assert L.score(closes) == 1
    by = {r["ticker"]: r for r in L.to_dict()["calls"]}
    assert [(by[t]["ret_1d"], by[t]["date_1d"]) for t in "ABC"] == [(0.01, D1), (0.1, D2), (0.03, D1)]
    assert [(by[t]["others_1d"], by[t]["edge_bp"]) for t in "ABC"] == [(0.03, -200.0), (None, None), (0.01, 200.0)]
    assert SC.Ledger.from_dict(L.to_dict()).to_dict() == L.to_dict()               # and loading works out the same edges


def test_a_close_the_room_has_seen_past_takes_no_new_or_reworded_calls():
    """Once one of the room's calls for a close is scored, whoever sends another could know how the day went."""
    L = SC.Ledger()
    assert L.record_calls("tech", "house", D0, [call("A"), call("B")]) == 2
    assert L.score({"A": {D0: 100.0, D1: 90.0}}) == 1                              # B has no later close yet, A lost 10%
    before = as_made(L)
    flip = [call("A", stance="SHORT", weight=-0.1), call("B", stance="SHORT", weight=-0.1), call("C", stance="SHORT", weight=-0.1)]
    assert L.record_calls("tech", "house", D0, flip) == 0 and as_made(L) == before  # B is not reworded, C is not added
    assert L.score({"B": {D0: 100.0, D1: 90.0}, "C": {D0: 100.0, D1: 90.0}}) == 1
    c = L.card("Nora", "md", "tech")
    assert (c["calls"], c["right"], c["wrong"], c["bp"]) == (2, 0, 2, -2000.0)     # both stand as the losing longs they were
    assert L.record_calls("banks", "house", D0, flip) == 3                         # another room has seen nothing yet
    assert L.record_calls("tech", "house", D1, [call("A")]) == 1                   # and the next close is open as usual


def test_a_backdated_call_is_refused_once_the_room_has_a_later_one():
    """The later call was made at the later close, so that close was already known when the older date turned up."""
    L = SC.Ledger()
    assert L.record_calls("tech", "house", D1, [call("A")]) == 1
    assert L.record_calls("tech", "house", D0, [call("B", stance="SHORT", weight=-0.1)]) == 0      # D1 is on record, unscored
    assert L.score({"A": {D1: 100.0, D2: 90.0}, "B": {D0: 100.0, D1: 90.0, D2: 80.0}}) == 1
    assert L.record_calls("tech", "house", D0, [call("B", stance="SHORT", weight=-0.1)]) == 0
    assert L.record_calls("tech", "house", D1, [call("B", stance="SHORT", weight=-0.1)]) == 0      # D1 itself is scored now
    assert [r["ticker"] for r in L.to_dict()["calls"]] == ["A"] and L.card("Nora", "md", "tech")["right"] == 0
    assert L.record_calls("tech", "house", D1, [call("A")]) == 0                   # a repeat of a judged call is still ignored


def test_a_date_that_has_not_happened_yet_is_refused():
    """One stray future date would shut every real date behind it, for calls and for the track record alike."""
    today, real = date(2026, 12, 30), SC._today
    SC._today = lambda: today
    try:
        L = SC.Ledger()
        assert L.record_calls("tech", "house", "2027-12-31", [call("A")]) == 0 and L.record_day("2027-12-31", 1e6, {}, 400.0) is False
        assert L.record_calls("tech", "house", "2027-01-01", [call("A")]) == 0 and L.record_day("2027-01-01", 1e6, {}, 400.0) is False
        assert L.record_calls("tech", "house", "2026-12-31", [call("A")]) == 1     # tomorrow by this clock: a time zone, not a mistake
        assert L.record_day("2026-12-31", 1e6, {}, 400.0) is True and SC.FUTURE_SLACK_DAYS == 1
        assert L.record_calls("tech", "house", D0, [call("A")]) == 0               # the room has a later call, as above
        assert SC.Ledger().record_calls("tech", "house", D0, [call("A")]) == 1 and SC.Ledger().record_day(D0, 1e6, {}, 400.0) is True
    finally:
        SC._today = real
    assert SC._today() == date.today()


def test_calls_recorded_from_a_real_strategy_do_not_change_when_the_future_does():
    """The live path: decide on frames cut with iloc[:-1], record, and score only once later closes exist."""
    frames = fake.frames()
    live = {t: f.iloc[:N + 2] for t, f in frames.items()}                          # the last row is the latest close
    other = fake.changed_after(live, day(frames, N))
    for strat in S.STRATEGIES.values():
        ledgers = []
        for fr in (live, other):
            view = S.make_view({t: f.iloc[:-1] for t, f in fr.items()}, TECH, None, "momentum")
            calls = [{"ticker": t, "stance": th["stance"], "weight": th["weight"], "price": th["price"],
                      "tape_score": th["notes"]["trend"]["score"], "book_stand": th["desk"]["book"]["stand"], "risk": th["risk"],
                      "people": STAFF} for t, th in strat.decide(view).theses.items()]
            L = SC.Ledger()
            assert L.record_calls("tech", strat.id, str(view.date.date()), calls) == 6
            assert L.score({t: f.iloc[:-1] for t, f in fr.items()}) == 0           # the cut the desk saw holds nothing to score with
            assert L.score(fr) == 6
            ledgers.append(L)
        assert as_made(ledgers[0]) == as_made(ledgers[1])
        assert [s["ret_1d"] for s in scores(ledgers[0])] != [s["ret_1d"] for s in scores(ledgers[1])]


# ---- recording ---------------------------------------------------------------------------------------
def test_recording_again_before_scoring_replaces_and_after_scoring_is_ignored():
    L, mine = SC.Ledger(), call("AAPL", stance="LONG", weight=0.15)
    assert L.record_calls("tech", "house", D0, [mine]) == 1
    mine["stance"], mine["people"]["md"] = "SHORT", "Someone else"                # the caller's own dict is not the record
    assert as_made(L)[0]["stance"] == "LONG" and as_made(L)[0]["people"]["md"] == "Nora"
    assert L.record_calls("tech", "trend", D0, [call("AAPL", stance="SHORT", weight=-0.1)]) == 1
    assert len(L.to_dict()["calls"]) == 1                                         # one record per room, stock and close
    assert (as_made(L)[0]["stance"], as_made(L)[0]["weight"], as_made(L)[0]["strategy"]) == ("SHORT", -0.1, "trend")
    assert L.score(moved(AAPL=3)) == 1
    kept = L.to_dict()["calls"]
    assert L.record_calls("tech", "house", D0, [call("AAPL", stance="LONG")]) == 0  # judged already: it cannot be reworded
    assert L.to_dict()["calls"] == kept and L.card("Nora", "md", "tech")["wrong"] == 1
    assert L.record_calls("tech", "house", D1, [call("AAPL")]) == 1 and L.record_calls("banks", "house", D0, [call("AAPL")]) == 1
    assert len(L.to_dict()["calls"]) == 3                                         # another close, or another room, is another record


def test_a_call_that_cannot_be_scored_is_not_recorded():
    L = SC.Ledger()
    bad = [call("A", price=0), call("B", price=float("nan")), call("C", stance="MAYBE"), call(""), "not a call", None,
           call("D", price=10 ** 400), call(["E"]), {**call("F"), "stance": ["LONG"]}]            # 10 ** 400 is too long to be a price
    assert L.record_calls("tech", "house", D0, bad) == 0 and L.record_calls("tech", "house", "not a date", [call("A")]) == 0
    assert L.record_calls("tech", "house", D0, None) == 0 and L.record_calls(None, "house", D0, [call("A")]) == 0
    odd = {**call("G"), "weight": 10 ** 400, "tape_score": "?", "book_stand": ["agree"], "people": {"md": ["Nora"], "tape": "Maya"}}
    assert L.record_calls("banks", "house", D0, [odd]) == 1                         # the unusable parts get plain defaults too
    assert as_made(L)[0] == {"room": "banks", "strategy": "house", "as_of": D0, "ticker": "G", "stance": "LONG", "weight": 0.0,
                             "price": 100.0, "tape_score": 0.0, "book_stand": "", "risk": "low", "people": {"tape": "Maya"}}
    assert L.score({"G": {D0: 100.0, D1: 10 ** 400}}) == 0 and L.score({"G": {D0: 100.0, D1: 10 ** 400, D2: 101.0}}) == 1
    assert (scores(L)[0]["ret_1d"], scores(L)[0]["date_1d"]) == (0.01, D2)          # a close too long to be a price is no close
    L = SC.Ledger()
    assert L.record_calls("tech", "house", D0, [{"ticker": "A", "stance": "watch", "price": 10}]) == 1    # missing fields get plain defaults
    assert as_made(L) == [{"room": "tech", "strategy": "house", "as_of": D0, "ticker": "A", "stance": "WATCH", "weight": 0.0,
                           "price": 10.0, "tape_score": 0.0, "book_stand": "", "risk": "", "people": {}}]


# ---- what right means, role by role --------------------------------------------------------------------
def test_the_md_is_right_when_the_call_goes_its_way():
    L = SC.Ledger()
    L.record_calls("tech", "house", D0, [call("A", stance="LONG"), call("B", stance="LONG"), call("C", stance="SHORT", weight=-0.1),
                                         call("D", stance="SHORT", weight=-0.1), call("E", stance="LONG")])
    assert L.score(moved(A=2, B=-2, C=-2, D=2, E=0)) == 5
    c = L.card("Nora", "md", "tech")
    assert (c["calls"], c["right"], c["wrong"], c["passes"]) == (5, 2, 2, 1)      # a stock that closed flat is nobody's win
    assert [(x["ticker"], x["result"]) for x in c["last"]] == [("E", "pass"), ("D", "wrong"), ("C", "right"), ("B", "wrong"), ("A", "right")]
    assert c["bp"] == 0.0 and [x["bp"] for x in c["last"]] == [0.0, -200.0, 200.0, -200.0, 200.0]


def test_watch_is_a_pass_not_right_or_wrong():
    L = SC.Ledger()
    L.record_calls("tech", "house", D0, [call("A", stance="WATCH", weight=0.0), call("B", stance="WATCH", weight=0.0)])
    L.score(moved(A=5, B=-5))
    c = L.card("Nora", "md", "tech")
    assert (c["calls"], c["right"], c["wrong"], c["passes"], c["bp"], c["streak"], c["hit_pct"]) == (2, 0, 0, 2, 0.0, 0, None)
    assert all(r["bp"] == 0.0 and r["edge_bp"] == 0.0 for r in L.to_dict()["calls"])


def test_the_tape_is_judged_on_the_sign_of_its_read():
    L = SC.Ledger()
    L.record_calls("tech", "house", D0, [call("A", stance="WATCH", tape=0.3), call("B", stance="WATCH", tape=-0.3),
                                         call("C", stance="LONG", tape=0.0), call("D", stance="SHORT", tape=-0.9)])
    L.score(moved(A=2, B=2, C=2, D=-2))
    c = L.card("Maya", "tape", "tech")                                            # whatever the call was, the read is what counts
    assert [(x["ticker"], x["result"]) for x in c["last"]] == [("D", "right"), ("C", "pass"), ("B", "wrong"), ("A", "right")]
    assert (c["right"], c["wrong"], c["passes"], c["bp"]) == (2, 1, 1, 200.0)     # a read of zero is a pass


def test_the_book_is_right_when_it_backs_a_good_read_or_doubts_a_bad_one():
    L = SC.Ledger()
    L.record_calls("tech", "house", D0, [call("A", tape=0.5, stand="agree"), call("B", tape=0.5, stand="differ"),
                                         call("C", tape=0.5, stand="flag"), call("D", tape=0.5, stand="clear"),
                                         call("E", tape=0.0, stand="flag"), call("F", tape=-0.5, stand="differ")])
    L.score(moved(A=2, B=2, C=-2, D=-2, E=2, F=2))
    c = L.card("Leo", "book", "tech")
    results = {r["ticker"]: SC.verdict(SC.role_sign(r, "book"), r["ret_1d"]) for r in L.to_dict()["calls"]}
    assert results == {"A": "right", "B": "wrong", "C": "right", "D": "wrong", "E": "pass", "F": "right"}
    assert (c["calls"], c["right"], c["wrong"], c["passes"]) == (6, 3, 2, 1)
    tape = {r["ticker"]: SC.verdict(SC.role_sign(r, "tape"), r["ret_1d"]) for r in L.to_dict()["calls"]}
    assert tape == {"A": "right", "B": "right", "C": "wrong", "D": "wrong", "E": "pass", "F": "wrong"}


def test_traders_answer_only_for_their_own_side_of_the_book():
    L = SC.Ledger()
    L.record_calls("tech", "house", D0, [call("A", weight=0.15), call("B", weight=0.15), call("C", stance="SHORT", weight=-0.1),
                                         call("D", stance="SHORT", weight=-0.1), call("E", stance="WATCH", weight=0.0)])
    L.record_calls("tech", "house", D1, [call("A", weight=0.15), call("C", stance="SHORT", weight=-0.1)])     # not scored yet
    L.score(moved(A=2, B=-1, C=-3, D=-4, E=9))
    lng, sht = L.card("Priya", "long", "tech"), L.card("Sam", "short", "tech")
    assert (lng["calls"], lng["right"], lng["wrong"], lng["bp"], lng["pending"]) == (2, 1, 1, 100.0, 1)
    assert (sht["calls"], sht["right"], sht["wrong"], sht["bp"], sht["pending"]) == (2, 2, 0, 700.0, 1)
    assert {x["ticker"] for x in lng["last"]} == {"A", "B"} and {x["ticker"] for x in sht["last"]} == {"C", "D"}
    assert L.card("Priya", "short", "tech")["calls"] == 0 and L.card("Nora", "janitor", "tech")["calls"] == 0


def test_a_trader_answers_for_the_weight_held_whatever_the_call_was_named():
    """The long trader's calls are the ones with a weight above zero and the short trader's the ones below it."""
    L = SC.Ledger()
    L.record_calls("tech", "house", D0, [call("A", stance="WATCH", weight=0.15), call("B", stance="LONG", weight=0.0),
                                         call("C", stance="WATCH", weight=-0.1), call("D", stance="SHORT", weight=0.0),
                                         call("E", stance="SHORT", weight=0.05), call("F", stance="LONG", weight=-0.05)])
    L.score(moved(A=2, B=3, C=4, D=-5, E=-6, F=7))
    lng, sht, md = L.card("Priya", "long", "tech"), L.card("Sam", "short", "tech"), L.card("Nora", "md", "tech")
    assert sorted((x["ticker"], x["result"], x["bp"]) for x in lng["last"]) == [("A", "right", 200.0), ("E", "wrong", -600.0)]
    assert sorted((x["ticker"], x["result"], x["bp"]) for x in sht["last"]) == [("C", "wrong", -400.0), ("F", "wrong", -700.0)]
    assert (lng["calls"], lng["right"], lng["wrong"]) == (2, 1, 1) and (sht["calls"], sht["right"], sht["wrong"]) == (2, 0, 2)
    assert (md["calls"], md["right"], md["wrong"], md["passes"]) == (6, 4, 0, 2)  # the MD is judged on the name of the call


def test_edge_is_measured_against_the_rooms_other_stocks_that_day():
    L = SC.Ledger()
    L.record_calls("tech", "house", D0, [call("A"), call("B"), call("C"), call("D"), call("E", stance="SHORT", weight=-0.1),
                                         call("F", stance="WATCH", weight=0.0)])
    L.record_calls("banks", "house", D0, [call("JPM")])
    L.score(moved(A=3, B=1, C=1, D=1, E=1, F=1, JPM=-50))                         # everything in the room rose
    by = {r["ticker"]: r for r in L.to_dict()["calls"]}
    assert (by["A"]["bp"], by["A"]["edge_bp"]) == (300.0, 200.0)                  # the one long that beat the room
    assert (by["B"]["bp"], by["B"]["edge_bp"]) == (100.0, -40.0)                  # a long that only rose with the room
    assert (by["E"]["bp"], by["E"]["edge_bp"]) == (-100.0, 40.0)                  # a losing short of a stock that lagged
    assert (by["F"]["bp"], by["F"]["edge_bp"]) == (0.0, 0.0) and by["B"]["others_1d"] == 0.014
    assert (by["JPM"]["bp"], by["JPM"]["edge_bp"]) == (-5000.0, None)             # other rooms are not in the average, and it has no other stock
    md = L.card("Nora", "md", "tech")
    assert (md["right"], md["wrong"], md["passes"], md["bp"], md["edge_bp"]) == (4, 1, 1, 500.0, 120.0)


# ---- cards -------------------------------------------------------------------------------------------
def test_a_new_hire_starts_empty_and_the_old_record_is_kept():
    L = SC.Ledger()
    play(L, "RRF")
    hired = {**STAFF, "md": "Ivy"}
    L.record_calls("tech", "house", DATES[5], [call("NVDA", people=hired)])
    old, new = L.card("Nora", "md", "tech"), L.card("Ivy", "md", "tech")
    assert (new["calls"], new["right"], new["wrong"], new["bp"], new["last"], new["pending"], new["since"]) == (0, 0, 0, 0.0, [], 1, DATES[5])
    assert (old["calls"], old["right"], old["wrong"], old["pending"], old["since"]) == (3, 2, 1, 0, DATES[0])
    assert sum(r["people"]["md"] == "Nora" for r in L.to_dict()["calls"]) == 3    # the fired person's calls stay in the file
    assert L.card("Maya", "tape", "tech")["pending"] == 1                         # the rest of the room carries on
    assert L.card("Nora", "md", "banks")["calls"] == 0 and L.card("Nora", "tape", "tech")["calls"] == 0   # a person is name, role and room
    assert L.card("Nobody", "md", "tech") == {"calls": 0, "right": 0, "wrong": 0, "passes": 0, "hit_pct": None, "bp": 0.0, "edge_bp": 0.0,
                                              "streak": 0, "pending": 0, "since": None, "last": [],
                                              "edge_right": 0, "edge_wrong": 0, "edge_hit_pct": None}


def test_a_desk_fired_three_times_gets_an_empty_card_each_time_when_hiring_skips_names_on_record():
    """The floor's hiring rule takes the first spare name nobody on the floor has right now, so it comes back to a
    name it used before. The ledger knows a person only by name, role and room: names() is how hiring avoids that."""
    spare, floor = ["Ivy", "Max", "Noor", "Eli", "Uma"], set(STAFF.values())

    def run(skip_names_on_record):
        L, md, starts = SC.Ledger(), "Nora", []
        for hire in range(5):                                                     # the first MD, then four replacements
            starts.append((md, L.card(md, "md", "tech")["calls"], L.memory(md, "md", "tech", "NVDA")))
            play(L, "RR", start=2 * hire, people={**STAFF, "md": md})             # two winning calls, then three strikes
            used = (floor - {"Nora"}) | {md} | (L.names() if skip_names_on_record else set())
            md = next(n for n in spare if n not in used)
        return L, starts
    L, starts = run(True)
    assert [s[0] for s in starts] == ["Nora", "Ivy", "Max", "Noor", "Eli"]         # nobody gets a name with calls on record
    assert all(s[1] == 0 and s[2] == ["No scored calls yet."] for s in starts)
    assert all(L.card(n, "md", "tech")["calls"] == 2 for n in ("Nora", "Ivy", "Max", "Noor", "Eli"))   # every fired MD's record is kept
    assert L.names() == floor | {"Ivy", "Max", "Noor", "Eli"} and SC.Ledger().names() == set()
    L, starts = run(False)                                                        # the hiring rule alone: this is the fault
    assert [s[:2] for s in starts] == [("Nora", 0), ("Ivy", 0), ("Max", 0), ("Ivy", 2), ("Max", 2)]
    assert starts[3][2][0] == "Your record: 2 of 2 calls right, +400 bp in total."   # the second Ivy is handed the first one's card


def test_no_hit_rate_is_shown_until_five_calls_are_right_or_wrong():
    L = SC.Ledger()
    play(L, "RRFP")
    c = L.card("Nora", "md", "tech")
    assert (c["calls"], c["right"], c["wrong"], c["passes"], c["hit_pct"]) == (4, 2, 1, 1, None)
    play(L, "R", start=4)
    assert L.card("Nora", "md", "tech")["hit_pct"] is None                        # five scored, but only four right or wrong
    play(L, "F", start=5)
    c = L.card("Nora", "md", "tech")
    assert (c["calls"], c["right"], c["wrong"], c["hit_pct"]) == (6, 3, 2, 60.0) and SC.MIN_JUDGED == 5
    assert len(c["last"]) == 5 and [x["as_of"] for x in c["last"]] == DATES[5:0:-1]   # the five most recent, newest first
    assert c["last"][0] == {"as_of": DATES[5], "ticker": "NVDA", "stance": "LONG", "weight": 0.15, "price": 100.0, "lean": 1,
                            "book_stand": "agree", "scored_on": DATES[6], "ret_1d": -0.021, "ret_5d": None, "ret_21d": None,
                            "result": "wrong", "bp": -210.0, "edge_bp": None}


def test_a_streak_counts_the_latest_run_and_skips_passes():
    for outcomes, streak in (("", 0), ("R", 1), ("RRF", -1), ("FRR", 2), ("RPR", 2), ("RFPF", -2), ("FFFP", -3), ("PP", 0)):
        L = SC.Ledger()
        play(L, outcomes)
        assert L.card("Nora", "md", "tech")["streak"] == streak, outcomes


def test_a_rooms_record_is_split_by_the_strategy_that_made_the_calls():
    L = SC.Ledger()
    L.record_calls("tech", "house", D0, [call("A"), call("B"), call("C", stance="WATCH", weight=0.0)])
    L.record_calls("tech", "trend", D1, [call("A", stance="SHORT", weight=-0.1), call("B")])
    L.record_calls("tech", "trend", D2, [call("A")])
    L.score({"A": {D0: 100.0, D1: 102.0, D2: 95.0}, "B": {D0: 100.0, D1: 99.0, D2: 90.0}, "C": {D0: 100.0, D1: 101.0, D2: 90.0}})
    rec = L.room_record("tech")
    assert list(rec) == ["house", "trend"] and L.room_record("banks") == {}
    assert rec["house"] == {"calls": 3, "right": 1, "wrong": 1, "passes": 1, "hit_pct": None, "bp": 100.0, "edge_bp": -50.0,
                            "pending": 0, "since": D0, "edge_right": 1, "edge_wrong": 1, "edge_hit_pct": None}      # edge: A +2% against 0% is +200, B -1% against +1.5% is -250
    assert (rec["trend"]["calls"], rec["trend"]["right"], rec["trend"]["wrong"], rec["trend"]["bp"], rec["trend"]["pending"]) == (2, 1, 1, -500.0, 1)


# ---- memory ------------------------------------------------------------------------------------------
def test_memory_lines_contain_only_numbers_from_the_ledger():
    L = SC.Ledger()
    play(L, "RFRRF")
    play(L, "RR", ticker="AMD", start=10)
    lines = L.memory("Maya", "tape", "tech", "NVDA")
    assert lines == ["Your record: 5 of 7 reads right, +580 bp in total.", "On NVDA you are 3 of 5.",
                     f"Last time ({DATES[4]}) you read it up and it fell 2.1%."]
    mine = [r for r in L.to_dict()["calls"] if r["people"]["tape"] == "Maya" and "ret_1d" in r]       # worked out again from the raw records
    nvda = [r for r in mine if r["ticker"] == "NVDA"]
    right = lambda rs: sum(r["tape_score"] * r["ret_1d"] > 0 for r in rs)
    wrong = lambda rs: sum(r["tape_score"] * r["ret_1d"] < 0 for r in rs)
    last = max(nvda, key=lambda r: r["as_of"])
    allowed = [right(mine), right(mine) + wrong(mine), abs(round(sum(r["ret_1d"] * 10_000 for r in mine))), right(nvda),
               right(nvda) + wrong(nvda), *last["as_of"].split("-"), f"{abs(last['ret_1d']) * 100:.1f}"]
    assert numbers(" ".join(lines)) <= numbers(" ".join(str(x) for x in allowed))
    for role, name in STAFF.items():                                              # and for every role, whatever it says
        said, card = L.memory(name, role, "tech", "NVDA"), L.card(name, role, "tech")
        seen = [card["right"], card["right"] + card["wrong"], abs(round(card["bp"])), 3, 5, *DATES[4].split("-"), "2.1"]
        assert len(said) == (1 if role == "short" else 3), (role, said)           # the room was never short: nothing to remember
        assert numbers(" ".join(said)) <= numbers(" ".join(str(x) for x in seen)), (role, said)


def test_memory_says_what_each_role_did_last_time():
    L = SC.Ledger()
    play(L, "RF", stance="SHORT", weight=-0.1, tape=-0.4, stand="differ")
    last = lambda role: L.memory(STAFF[role], role, "tech", "NVDA")[-1]
    assert last("md") == f"Last time ({DATES[1]}) you called it SHORT and it fell 2.1%."
    assert last("tape") == f"Last time ({DATES[1]}) you read it down and it fell 2.1%."
    assert last("book") == f"Last time ({DATES[1]}) you doubted the tape's read that it would fall and it fell 2.1%."
    assert last("short") == f"Last time ({DATES[1]}) you were short and it fell 2.1%."
    assert L.memory("Sam", "short", "tech", "NVDA")[:2] == ["Your record: 1 of 2 shorts right, +10 bp in total.", "On NVDA you are 1 of 2."]
    assert L.memory("Priya", "long", "tech", "NVDA") == ["No scored calls yet."]  # the room was never long, so nothing is theirs
    assert L.memory("Nora", "md", "tech", "AMD") == ["Your record: 1 of 2 calls right, +10 bp in total.", "No scored calls on AMD yet."]
    W = SC.Ledger()
    play(W, "RP", stance="WATCH", weight=0.0, tape=0.0)
    assert W.memory("Nora", "md", "tech", "NVDA") == ["Your record: 2 scored, all passes, so nothing right or wrong yet.",
                                                      "On NVDA you have nothing right or wrong yet.",
                                                      f"Last time ({DATES[1]}) you had it on WATCH and it closed flat."]
    assert W.memory("Leo", "book", "tech", "NVDA")[-1] == f"Last time ({DATES[1]}) there was no tape read for you to check and it closed flat."


def test_the_total_in_a_memory_line_is_the_cards_own_figure_not_a_rounded_one():
    L = SC.Ledger()
    L.record_calls("tech", "house", D0, [call("NVDA")])
    L.score({"NVDA": {D0: 100.0, D1: 100.345}})
    assert L.card("Nora", "md", "tech")["bp"] == 34.5
    assert L.memory("Nora", "md", "tech", "NVDA")[0] == "Your record: 1 of 1 calls right, +34.5 bp in total."
    L.record_calls("tech", "house", D1, [call("NVDA")])
    L.score({"NVDA": {D1: 100.0, D2: 98.655}})
    assert L.card("Nora", "md", "tech")["bp"] == -100.0
    assert L.memory("Nora", "md", "tech", "NVDA")[0] == "Your record: 1 of 2 calls right, -100 bp in total."


def test_memory_says_so_when_nothing_is_scored_yet():
    L = SC.Ledger()
    assert L.memory("Nora", "md", "tech", "NVDA") == ["No scored calls yet."]
    L.record_calls("tech", "house", D0, [call("NVDA")])
    assert L.memory("Nora", "md", "tech", "NVDA") == ["No scored calls yet.", "1 call is waiting for a later close."]
    L.record_calls("tech", "house", D0, [call("AMD"), call("AAPL")])
    assert L.memory("Maya", "tape", "tech", "NVDA") == ["No scored calls yet.", "3 calls are waiting for a later close."]


# ---- the file ----------------------------------------------------------------------------------------
def test_the_ledger_survives_a_save_and_load():
    path = TMP / "round-trip" / "scorecards.json"
    L = SC.Ledger(path)
    assert L.to_dict() == {"version": SC.VERSION, "calls": [], "days": []} and not path.exists()       # nothing to keep yet
    play(L, "RRFRFR")
    L.record_calls("tech", "trend", DATES[9], [call("AMD", stance="SHORT", weight=-0.1)])
    L.record_day(D0, 1_000_000.0, {"tech": 333_333.34, "banks": 333_333.33}, 400.0)
    saved = json.loads(path.read_text())
    assert saved["version"] == SC.VERSION and len(saved["calls"]) == 7 and len(saved["days"]) == 1 and saved["saved_at"] > 0
    assert not list(path.parent.glob("*.tmp"))                                    # written whole, then swapped in
    M = SC.Ledger(path)
    assert M.to_dict() == L.to_dict() and M.track() == L.track()
    for role, name in STAFF.items():
        assert M.card(name, role, "tech") == L.card(name, role, "tech")
        assert M.card(name, role, "tech")["calls"] == (0 if role == "short" else 6)   # the one short call is still waiting
    assert M.card("Sam", "short", "tech")["pending"] == 1
    assert M.memory("Nora", "md", "tech", "NVDA") == L.memory("Nora", "md", "tech", "NVDA")
    assert SC.Ledger.from_dict(json.loads(json.dumps(L.to_dict()))).to_dict() == L.to_dict()
    L.to_dict()["calls"][0]["stance"] = "SHORT"                                   # to_dict hands out a copy
    assert L.to_dict() == M.to_dict() and SC.Ledger().save() is False             # and a ledger with no path writes nothing


def test_a_call_that_is_only_waiting_is_already_in_the_file():
    path = TMP / "waiting" / "scorecards.json"
    L = SC.Ledger(path)
    assert L.record_calls("tech", "house", D0, [call("NVDA"), call("AMD", stance="SHORT", weight=-0.1)]) == 2
    M = SC.Ledger(path)                                                           # no score and no day has been saved since
    assert M.to_dict() == L.to_dict() and M.card("Nora", "md", "tech")["pending"] == 2
    saved = path.read_text()
    assert L.record_calls("tech", "house", D0, [call("NVDA"), call("AMD", stance="SHORT", weight=-0.1)]) == 2
    assert path.read_text() == saved                                              # a repeat that changes nothing writes nothing


def test_a_save_that_fails_half_way_leaves_the_old_file_whole():
    path = TMP / "half" / "scorecards.json"
    L, write = SC.Ledger(path), Path.write_text
    play(L, "RR")
    before = path.read_text()

    def half(self, text, *a, **kw):
        write(self, text[:len(text) // 2])
        raise OSError("the disk filled up")
    Path.write_text = half
    try:
        assert L.record_calls("tech", "house", DATES[5], [call("AMD")]) == 1 and L.save() is False
    finally:
        Path.write_text = write
    assert path.read_text() == before and SC.Ledger(path).card("Nora", "md", "tech")["right"] == 2   # the file was never half-written
    assert L.card("Nora", "md", "tech")["pending"] == 1 and L.save() is True     # nothing was lost in memory, and the next save lands
    assert SC.Ledger(path).to_dict() == L.to_dict()


def test_fields_at_the_top_of_the_file_that_this_version_does_not_know_are_written_back():
    path = TMP / "newer" / "scorecards.json"
    path.parent.mkdir(parents=True)
    good = {"room": "tech", "strategy": "house", "as_of": D0, "ticker": "NVDA", "stance": "LONG", "price": 100.0, "people": STAFF}
    path.write_text(json.dumps({"version": 7, "saved_at": 1.0, "calls": [good], "days": [], "lab": {"ideas": [1, 2, 3]}, "note": "hi"}))
    L = SC.Ledger(path)
    assert L.to_dict()["lab"] == {"ideas": [1, 2, 3]} and L.to_dict()["version"] == 7 and "saved_at" not in L.to_dict()
    assert L.record_day(D0, 1_000_000.0, {}, 400.0) is True and L.score({"NVDA": {D0: 100.0, D1: 101.0}}) == 1
    saved = json.loads(path.read_text())
    assert sorted(saved) == ["calls", "days", "lab", "note", "saved_at", "version"]
    assert (saved["lab"], saved["note"], saved["version"]) == ({"ideas": [1, 2, 3]}, "hi", 7)     # a later version's number is not turned back
    assert saved["saved_at"] > 1.0 and len(saved["calls"]) == 1 and len(saved["days"]) == 1
    assert SC.Ledger(path).to_dict() == L.to_dict() == SC.Ledger.from_dict(L.to_dict()).to_dict()
    assert [x.name for x in path.parent.iterdir()] == ["scorecards.json"]         # it all loaded, so nothing was set aside
    L.to_dict()["lab"]["ideas"].append(4)
    assert L.to_dict()["lab"] == {"ideas": [1, 2, 3]}                             # to_dict hands out a copy of these too
    old = SC.Ledger.from_dict({"version": "?", "calls": [good], "days": [], "version ": 3, 5: "not a field", "saved_at": 2.0})
    assert old.to_dict() == {"version": SC.VERSION, "calls": old.to_dict()["calls"], "days": [], "version ": 3}
    nest = json.loads("[" * 60 + "]" * 60)                                        # odd, but well inside MAX_DEPTH: kept like any other field
    odd = SC.Ledger.from_dict({"calls": [{**good, "added_later": nest}], "days": [], "lab": {"x": nest, "y": (1, {2}, float("inf"))}})
    assert odd.to_dict()["calls"][0]["added_later"] == nest and odd.to_dict()["lab"] == {"x": nest, "y": [1, None, None]}
    assert json.loads(json.dumps(odd.to_dict(), allow_nan=False)) == odd.to_dict() and SC.MAX_DEPTH == 100


def test_a_ledger_this_version_can_only_partly_read_is_set_aside_before_anything_is_written():
    folder = TMP / "partly"
    folder.mkdir()
    good = {"room": "tech", "strategy": "house", "as_of": DATES[0], "ticker": "NVDA", "stance": "LONG", "price": 100.0, "people": STAFF}
    later = {"version": 2, "calls": {"tech|NVDA|2026-11-02": good}, "days": "x", "lab": [1]}       # calls kept some other way
    mixed = {"version": 1, "calls": [good, {**good, "ticker": "AMD", "stance": "HEDGE"}], "days": [{"date": D0, "aum": 5.0}, "?"]}
    for n, (d, calls, days) in enumerate([(later, 0, 0), (mixed, 1, 1)]):
        path, text = folder / f"part{n}.json", json.dumps(d)
        path.write_text(text)
        L = SC.Ledger(path)
        aside = list(folder.glob(f"part{n}.json.corrupt-*"))
        assert len(aside) == 1 and aside[0].read_text() == text                   # the whole file as it was, under a new name
        assert (len(L.to_dict()["calls"]), len(L.track())) == (calls, days)       # what could be read is kept
        assert json.loads(path.read_text())["calls"] == L.to_dict()["calls"]      # and is the file from now on
        play(L, "R", start=3)
        assert SC.Ledger(path).card("Nora", "md", "tech")["right"] == 1 and len(list(folder.glob(f"part{n}.json.corrupt-*"))) == 1
    assert json.loads((folder / "part0.json").read_text())["lab"] == [1]
    path, text, move = folder / "stuck.json", json.dumps(mixed), Path.replace
    path.write_text(text)
    Path.replace = lambda self, to: (_ for _ in ()).throw(OSError("read-only folder"))
    try:
        L = SC.Ledger(path)                                                       # it cannot be set aside
    finally:
        Path.replace = move
    play(L, "R", start=3)
    assert L.save() is False and path.read_text() == text                         # so it is never written over: memory only
    assert L.card("Nora", "md", "tech")["right"] == 1 and len(L.to_dict()["calls"]) == 2


def test_an_older_or_newer_file_still_loads():
    path = TMP / "old" / "scorecards.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"calls": [{"room": "tech", "strategy": "house", "as_of": D0, "ticker": "NVDA", "stance": "LONG",
                                           "price": 100.0, "people": {"md": "Nora"}, "ret_1d": 0.02, "date_1d": D1,
                                           "added_later": {"x": 1, "y": float("nan")}}]}))   # no version, no days, a field this code does not know
    L = SC.Ledger(path)
    rec = L.to_dict()["calls"][0]
    assert rec["added_later"] == {"x": 1, "y": None} and rec["weight"] == 0.0 and rec["bp"] == 200.0 and L.track() == []
    assert L.save() is True and json.loads(path.read_text())["calls"][0]["added_later"] == {"x": 1, "y": None}
    assert L.card("Nora", "md", "tech")["right"] == 1 and L.performance()["days"] == 0
    assert SC.Ledger.from_dict({"version": 99, "calls": L.to_dict()["calls"], "days": [], "more": 1}).card("Nora", "md", "tech")["right"] == 1


def test_a_corrupt_or_missing_file_means_an_empty_ledger():
    folder = TMP / "corrupt"
    folder.mkdir()
    assert SC.Ledger(folder / "missing.json").to_dict()["calls"] == []
    good = {"room": "tech", "strategy": "house", "as_of": D0, "ticker": "NVDA", "stance": "LONG", "price": 100.0, "people": STAFF}
    deep = json.dumps({"version": 1, "calls": [{**good, "added_later": "DEEP"}], "days": []}).replace('"DEEP"', "[" * 5000 + "]" * 5000)
    top = json.dumps({"version": 1, "calls": [good], "days": [], "lab": "DEEP"}).replace('"DEEP"', '{"a": ' * 300 + "1" + "}" * 300)
    long_price = json.dumps({"calls": [{**good, "price": "LONG"}], "days": []}).replace('"LONG"', "1" + "0" * 400)
    long_aum = json.dumps({"calls": [], "days": [{"date": D0, "aum": "LONG"}]}).replace('"LONG"', "1" + "0" * 400)
    damaged = ["{not json", "", '{"version": 1, "calls": [', "\x00\x01", "[" * 200_000, deep, top, long_price, long_aum]
    for n, text in enumerate(damaged):
        path = folder / f"bad{n}.json"
        path.write_text(text)
        L = SC.Ledger(path)
        assert L.to_dict() == {"version": SC.VERSION, "calls": [], "days": []} and L.performance()["days"] == 0
        aside = list(folder.glob(f"bad{n}.json.corrupt-*"))
        assert len(aside) == 1 and aside[0].read_text() == text                   # what was there is kept beside it, not thrown away
        play(L, "R")
        assert SC.Ledger(path).card("Nora", "md", "tech")["right"] == 1           # and the ledger works from there
    path = folder / "twice.json"
    for text in ("{first", "{second", "{third"):                                  # damaged again and again, within the same second
        path.write_text(text)
        assert SC.Ledger(path).to_dict()["calls"] == []
    assert sorted(x.read_text() for x in folder.glob("twice.json.corrupt-*")) == ["{first", "{second", "{third"]
    for d in ({"calls": [{**good, "added_later": json.loads("[" * 500 + "]" * 500)}]}, {"calls": [], "lab": json.loads("[" * 500 + "]" * 500)}):
        assert SC.Ledger.from_dict(d).to_dict() == {"version": SC.VERSION, "calls": [], "days": []}
    for n, text in enumerate(["[1, 2, 3]", "null", '{"version": 2, "fund": {"start": 1000000.0}}']):
        path = folder / f"other{n}.json"                                          # readable, but somebody else's file
        path.write_text(text)
        L = SC.Ledger(path)
        play(L, "R")
        assert L.card("Nora", "md", "tech")["right"] == 1 and L.save() is False   # the ledger works, in memory only
        assert path.read_text() == text and sorted(x.name for x in folder.glob("other*")) == [f"other{k}.json" for k in range(n + 1)]
    junk = {"version": 1, "days": ["x", None, {"date": D0, "aum": "nan"}, {"date": "never", "aum": 5}, {"date": D1, "aum": 1_000_000.0},
                                   {"date": D0, "aum": 990_000.0, "rooms": {"tech": "?", "banks": 5.0}, "spy": "?"}],
            "calls": [3, None, "x", {"room": "tech"}, {**good, "as_of": "never"}, {**good, "price": -1}, {**good, "stance": 7},
                      {**good, "ticker": "AMD", "people": "?", "weight": "?"},
                      {**good, "ticker": "AAPL", "ret_1d": 0.5, "date_1d": D0},   # a score dated on the decision close is not a score
                      {**good, "ticker": "MSFT", "ret_5d": 0.5, "date_5d": D2},   # nor is a 5-day score with no 1-day score
                      {**good, "ret_1d": 0.01, "date_1d": D1, "bp": 999.0}]}
    L = SC.Ledger.from_dict(junk)
    assert [r["ticker"] for r in L.to_dict()["calls"]] == ["AMD", "AAPL", "MSFT", "NVDA"]
    assert [("ret_1d" in r, "ret_5d" in r) for r in L.to_dict()["calls"]] == [(False, False)] * 3 + [(True, False)]
    assert L.to_dict()["calls"][3]["bp"] == 100.0 and L.card("Nora", "md", "tech")["pending"] == 2      # bp is worked out again, not trusted
    assert L.track() == [{"date": D0, "aum": 990_000.0, "rooms": {"banks": 5.0}, "spy": None}, {"date": D1, "aum": 1_000_000.0, "rooms": {}, "spy": None}]
    for d in ("x", None, 3, [], {"calls": "x", "days": 4}, {"calls": {"a": 1}}):
        assert SC.Ledger.from_dict(d).to_dict()["calls"] == []


def test_the_ledger_keeps_only_the_newest_calls_and_days():
    keep = SC.KEEP_CALLS, SC.KEEP_DAYS
    assert keep == (20_000, 5_000)
    SC.KEEP_CALLS, SC.KEEP_DAYS = 10, 3
    try:
        L = SC.Ledger()
        for i, d in enumerate(DATES[:8]):
            L.record_calls("tech", "house", d, [call("NVDA"), call("AMD")])
            L.record_day(d, 1_000_000.0 + i, {"tech": 1.0}, 400.0)
        assert [(r["as_of"], r["ticker"]) for r in L.to_dict()["calls"]] == [(d, t) for d in DATES[3:8] for t in ("NVDA", "AMD")]
        assert [r["date"] for r in L.track()] == DATES[5:8]
        path = TMP / "trim" / "scorecards.json"                                   # three stocks a close and room for ten calls
        L, up = SC.Ledger(path), {"A": 1.03, "B": 1.01, "C": 1.01}
        for i, d in enumerate(DATES[:6]):
            assert L.record_calls("tech", "house", d, [call(t) for t in up]) == 3
            assert L.score({t: {d: 100.0, DATES[i + 1]: 100.0 * x} for t, x in up.items()}) == 3
            kept = L.to_dict()["calls"]
            assert len(kept) == min(3 * (i + 1), 9) and len(kept) % 3 == 0        # a room's close is kept whole or not at all
            assert [(r["ticker"], r["edge_bp"]) for r in kept[:3]] == [("A", 200.0), ("B", -100.0), ("C", -100.0)]
            assert L.card("Nora", "md", "tech")["edge_bp"] == 0.0                 # so no kept edge has lost what it was measured against
            assert SC.Ledger(path).to_dict() == L.to_dict() and SC.Ledger(path).card("Nora", "md", "tech") == L.card("Nora", "md", "tech")
        assert [r["as_of"] for r in L.to_dict()["calls"]] == [d for d in DATES[3:6] for _ in up]
        SC.KEEP_CALLS = 2                                                         # one close alone is over the limit now
        assert L.record_day(DATES[6], 1_000_000.0, {}, 400.0) is True             # any change trims
        assert [(r["as_of"], r["ticker"], r["edge_bp"]) for r in L.to_dict()["calls"]] == [(DATES[5], "B", 0.0), (DATES[5], "C", 0.0)]
        assert SC.Ledger(path).to_dict() == L.to_dict()                           # a split that cannot be helped: the edges are redone at once
    finally:
        SC.KEEP_CALLS, SC.KEEP_DAYS = keep


def test_many_threads_can_use_one_ledger_at_once():
    path = TMP / "threads" / "scorecards.json"
    L, errors = SC.Ledger(path), []
    closes = {t: {d: 100.0 + i for i, d in enumerate(DATES)} for t in TECH}

    def work(room):
        try:
            for i, d in enumerate(DATES[:12]):
                L.record_calls(room, "house", d, [call(t) for t in TECH])
                L.score(closes)
                L.card("Nora", "md", room), L.memory("Maya", "tape", room, "NVDA"), L.room_record(room), L.to_dict()
                L.record_day(d, 1_000_000.0 + i, {room: 1.0}, 400.0), L.performance()
        except Exception as e:                                                    # a thread's failure must fail the test
            errors.append(e)
    threads = [threading.Thread(target=work, args=(f"room{k}",)) for k in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == [] and len(L.to_dict()["calls"]) == 6 * 12 * 6
    assert all(L.card("Nora", "md", f"room{k}")["calls"] == 72 for k in range(6)) and len(L.track()) == 12
    assert SC.Ledger(path).to_dict() == L.to_dict()                               # the file on disk is the final state, whole


def test_threads_that_switch_at_every_step_still_cannot_break_the_ledger():
    """Recording, scoring and reading at once, with Python told to hand over between threads as often as it can.
    Without the lock a reader walks the calls while a writer adds one, and this fails every time."""
    path = TMP / "switching" / "scorecards.json"
    L, errors, rooms = SC.Ledger(path), [], [f"room{k}" for k in range(4)]
    closes = {t: {d: 100.0 + i for i, d in enumerate(DATES)} for t in TECH}

    def write(room):
        for d in DATES[:10]:
            for stance, weight in (("LONG", 0.15), ("SHORT", -0.1)):              # every call is reworded once before it is scored
                L.record_calls(room, "house", d, [call(t, stance=stance, weight=weight) for t in TECH])
                L.record_calls("shared", "house", DATES[0], [call("NVDA", stance=stance, weight=weight)])
            L.record_day(d, 1_000_000.0, {room: 1.0}, 400.0)

    def score(room):
        for _ in range(25):
            L.score(closes)

    def read(room):
        for _ in range(25):
            for r in L.to_dict()["calls"]:
                assert ("ret_1d" in r) == ("bp" in r) and r["room"] in rooms + ["shared"]         # never a half-scored call
            c = L.card("Nora", "md", room)
            assert c["calls"] == c["right"] + c["wrong"] + c["passes"] and c["calls"] % 6 == 0   # a room's close is scored whole
            L.memory("Maya", "tape", room, "NVDA"), L.room_record(room), L.performance(room), L.track(), L.names()

    def guarded(work, room):
        try:
            work(room)
        except BaseException as e:                                                # a thread's failure must fail the test
            errors.append(repr(e))
    threads = [threading.Thread(target=guarded, args=(work, room)) for room in rooms for work in (write, score, read)]
    pace = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    finally:
        sys.setswitchinterval(pace)
    assert errors == []
    L.score(closes)
    calls = L.to_dict()["calls"]
    assert len(calls) == 4 * 10 * 6 + 1 and all("ret_1d" in r for r in calls)
    assert len({(r["room"], r["ticker"], r["as_of"]) for r in calls}) == len(calls) and len(L.track()) == 10
    for room in rooms:                                                            # each room's calls were all scored, as LONG or as SHORT
        c = L.card("Nora", "md", room)
        assert (c["calls"], c["right"] + c["wrong"], c["pending"]) == (60, 60, 0)
    assert SC.Ledger(path).to_dict() == L.to_dict() and not list(path.parent.glob("*.tmp"))


# ---- the fund's track record -------------------------------------------------------------------------
def test_performance_on_a_known_series():
    L, rooms = SC.Ledger(), lambda v: {"tech": v / 2, "banks": v / 2}
    for d, aum, spy in zip(DATES, (1_000_000.0, 1_010_000.0, 989_800.0, 1_009_596.0), (400.0, 404.0, 410.0, 420.0)):
        assert L.record_day(d, aum, rooms(aum), spy) is True                      # +1%, -2%, +2%
    p, steps = L.performance(), np.array([0.01, -0.02, 0.02])
    assert (p["days"], p["since"], p["through"]) == (4, DATES[0], DATES[3])
    assert (p["return_pct"], p["spy_pct"], p["max_drawdown_pct"], p["best_day_pct"], p["worst_day_pct"]) == (0.96, 5.0, -2.0, 2.0, -2.0)
    assert p["vol_pct"] == round(float(steps.std(ddof=1) * np.sqrt(252) * 100), 2) == 33.05
    assert p["sharpe"] is None and p["too_few_days"] is True and "too few" in p["note"]              # four days prove nothing
    assert L.performance("tech") == {**p, "spy_pct": 5.0} and L.performance("nowhere")["days"] == 0
    R = SC.Ledger()                                                               # two rooms that go their own ways inside one fund
    for d, tech, banks in zip(DATES, (500_000.0, 520_000.0, 494_000.0, 494_000.0), (500_000.0, 490_000.0, 490_000.0, 514_500.0)):
        R.record_day(d, tech + banks, {"tech": tech, "banks": banks}, 400.0)
    fund, t, b = R.performance(), R.performance("tech"), R.performance("banks")
    assert (fund["return_pct"], fund["max_drawdown_pct"], fund["best_day_pct"], fund["worst_day_pct"]) == (0.85, -2.57, 2.49, -2.57)
    assert (t["return_pct"], t["max_drawdown_pct"], t["best_day_pct"], t["worst_day_pct"]) == (-1.2, -5.0, 4.0, -5.0)
    assert (b["return_pct"], b["max_drawdown_pct"], b["best_day_pct"], b["worst_day_pct"]) == (2.9, -2.0, 5.0, -2.0)
    assert t["vol_pct"] == round(float(np.array([0.04, -0.05, 0.0]).std(ddof=1) * np.sqrt(252) * 100), 2) != fund["vol_pct"]
    assert (t["days"], t["since"], t["spy_pct"]) == (4, DATES[0], 0.0)
    assert L.track()[1] == {"date": DATES[1], "aum": 1_010_000.0, "rooms": {"tech": 505_000.0, "banks": 505_000.0}, "spy": 404.0}
    M, aum, navs = SC.Ledger(), 1_000_000.0, []
    for i, d in enumerate(DATES[:21]):                                            # up 1%, down 0.5%, over and over
        navs.append(round(aum, 2))
        M.record_day(d, aum, {}, 400.0 + i)
        aum *= 1.01 if i % 2 == 0 else 0.995
    q, r = M.performance(), np.diff(navs) / np.array(navs[:-1])
    assert q["days"] == 21 and q["too_few_days"] is False and "under a year" in q["note"]
    assert q["sharpe"] == round(float(r.mean() / r.std(ddof=1) * np.sqrt(252)), 2) and q["sharpe"] > 0
    assert q["return_pct"] == round((navs[-1] / navs[0] - 1) * 100, 2) and q["max_drawdown_pct"] == -0.5 and q["spy_pct"] == 5.0


def test_too_few_days_is_said_plainly():
    L = SC.Ledger()
    assert L.performance() == {"days": 0, "since": None, "through": None, "return_pct": None, "spy_pct": None, "max_drawdown_pct": None,
                               "vol_pct": None, "sharpe": None, "best_day_pct": None, "worst_day_pct": None, "too_few_days": True,
                               "note": "No days recorded yet.", "steps_per_year": None, "days_missed": 0}
    L.record_day(D0, 1_000_000.0, {}, None)
    p = L.performance()
    assert (p["days"], p["return_pct"], p["max_drawdown_pct"], p["vol_pct"], p["sharpe"], p["best_day_pct"], p["spy_pct"]) == (1, 0.0, 0.0, None, None, None, None)
    assert p["note"] == "1 day recorded. There is nothing to compare it with yet."
    L.record_day(D1, 1_020_000.0, {}, None)
    p = L.performance()
    assert (p["days"], p["return_pct"], p["vol_pct"], p["sharpe"], p["best_day_pct"], p["worst_day_pct"]) == (2, 2.0, None, None, 2.0, 2.0)
    assert p["note"] == "2 days recorded. That is too few to mean anything, and no Sharpe ratio is shown under 20 days."
    for d in DATES[:19]:                                                          # nineteen days: one short of a Sharpe ratio
        L = L if d != DATES[0] else SC.Ledger()
        L.record_day(d, 1_000_000.0 + 1000 * DATES.index(d) ** 2, {}, 400.0)
    assert L.performance()["days"] == 19 and L.performance()["sharpe"] is None and SC.MIN_DAYS_FOR_SHARPE == 20
    L.record_day(DATES[19], 1_500_000.0, {}, 400.0)
    assert L.performance()["days"] == 20 and L.performance()["sharpe"] is not None


def test_no_sharpe_ratio_is_shown_when_the_value_barely_moves():
    """The ratio divides by the day-to-day spread. When that spread shows as 0.00% the answer is in the millions."""
    L, aum = SC.Ledger(), 1_000_000.0
    for d in DATES[:25]:                                                          # up 0.1% a day, every day
        L.record_day(d, aum, {"tech": 1_000_000.0}, 400.0)
        aum *= 1.001
    p = L.performance()
    assert (p["days"], p["return_pct"], p["vol_pct"], p["sharpe"], p["too_few_days"]) == (25, 2.43, 0.0, None, False)
    assert p["note"] == ("25 days recorded. That is under a year, so read every number here as early. "
                         "The value barely moved from day to day, so no Sharpe ratio is shown.")
    flat = L.performance("tech")                                                  # a value that never moved at all
    assert (flat["vol_pct"], flat["sharpe"], flat["return_pct"]) == (0.0, None, 0.0) and flat["note"] == p["note"]
    M, aum = SC.Ledger(), 1_000_000.0
    for i, d in enumerate(DATES[:25]):                                            # the smallest spread that still shows: 0.01% a year
        M.record_day(d, aum, {}, 400.0)
        aum *= 1.001 + (0.00001 if i % 2 else -0.00001)
    q = M.performance()
    assert q["vol_pct"] > 0 and q["sharpe"] is not None and q["note"] == "25 days recorded. That is under a year, so read every number here as early."


def test_record_day_overwrites_the_same_date_and_never_an_earlier_one():
    L = SC.Ledger()
    assert L.record_day(D0, 1_000_000.0, {"tech": 500_000.0}, 400.0) is True
    assert L.record_day(D0, 1_000_000.0, {"tech": 500_000.0}, 400.0) is False     # nothing changed
    assert L.record_day(D0, 1_004_000.0, {"tech": 504_000.0}, 401.5) is True      # the day is not over: the later value stands
    assert L.track() == [{"date": D0, "aum": 1_004_000.0, "rooms": {"tech": 504_000.0}, "spy": 401.5}]
    assert L.record_day(D1, 1_010_000.0, {"tech": 510_000.0}, 403.0) is True
    assert L.record_day(D0, 2_000_000.0, {"tech": 1.0}, 1.0) is False             # D0 is over now, and a finished day is not rewritten
    assert [(r["date"], r["aum"]) for r in L.track()] == [(D0, 1_004_000.0), (D1, 1_010_000.0)]
    for bad in (("never", 1.0), (D2, float("nan")), (D2, 0.0), (D2, -5.0), (D2, None), (D2, 10 ** 400)):
        assert L.record_day(bad[0], bad[1], {}, 400.0) is False
    assert len(L.track()) == 2 and L.performance()["return_pct"] == 0.6
    assert L.record_day(D2, 1_020_000.0, {"tech": 10 ** 400, "banks": 5.0}, 10 ** 400) is True   # numbers too long to be money are left out
    assert L.track()[2] == {"date": D2, "aum": 1_020_000.0, "rooms": {"banks": 5.0}, "spy": None}


# ---- added after the review: who owns a call, the market's share of a record, days with no row, restated prices ----
def test_a_new_hire_is_never_handed_the_calls_the_fired_person_made():
    """The room writes the same close down again on every pass. A hire who sits down between two passes must not
    take over calls that were made before they arrived."""
    L, hired = SC.Ledger(), {**STAFF, "md": "Ivy", "tape": "Max"}
    assert L.record_calls("tech", "house", D0, [call("AAPL"), call("MSFT", stance="SHORT", weight=-0.1)]) == 2
    assert L.record_calls("tech", "house", D0, [call("AAPL", weight=0.12, people=hired), call("MSFT", stance="SHORT", weight=-0.1, people=hired)]) == 2
    by = {r["ticker"]: r for r in L.to_dict()["calls"]}
    assert by["AAPL"]["weight"] == 0.12                                           # the call itself is still the latest one
    assert all(r["people"] == STAFF for r in by.values())                         # and it still belongs to whoever first made it
    assert L.score(moved(AAPL=2, MSFT=1)) == 2
    old, new = L.card("Nora", "md", "tech"), L.card("Ivy", "md", "tech")
    assert (old["calls"], old["right"], old["wrong"]) == (2, 1, 1)
    assert (new["calls"], new["pending"], new["since"]) == (0, 0, None) and L.card("Max", "tape", "tech")["calls"] == 0
    assert "Ivy" not in L.names() and "Max" not in L.names()
    assert L.record_calls("tech", "house", D1, [call("AAPL", people=hired)]) == 1  # the next close is the hire's own
    assert L.card("Ivy", "md", "tech")["pending"] == 1 and L.card("Nora", "md", "tech")["pending"] == 0


def test_a_card_also_counts_its_calls_against_the_rooms_other_stocks():
    """On a day everything rose every long is right. The card has to say how much of the record is the market's."""
    L = SC.Ledger()
    L.record_calls("tech", "house", D0, [call("A"), call("B"), call("C"), call("D"), call("E", stance="SHORT", weight=-0.1),
                                         call("F", stance="WATCH", weight=0.0)])
    L.score(moved(A=3, B=1, C=1, D=1, E=1, F=1))                                  # everything in the room rose
    md = L.card("Nora", "md", "tech")
    assert (md["right"], md["wrong"], md["hit_pct"]) == (4, 1, 80.0)              # four longs "right" because the market rose
    assert (md["edge_right"], md["edge_wrong"], md["edge_hit_pct"]) == (2, 3, 40.0)   # only A beat the room, and E lagged it
    assert L.room_record("tech")["house"]["edge_hit_pct"] == 40.0
    assert L.memory("Nora", "md", "tech", "A")[0] == ("Your record: 4 of 5 calls right, +500 bp in total and +120 bp measured against "
                                                      "the room's other stocks.")
    alone = SC.Ledger()                                                           # one stock has no room to be measured against
    play(alone, "RR")
    assert alone.memory("Nora", "md", "tech", "NVDA")[0] == "Your record: 2 of 2 calls right, +400 bp in total."
    assert (alone.card("Nora", "md", "tech")["edge_right"], alone.card("Nora", "md", "tech")["edge_hit_pct"]) == (0, None)


def test_a_record_with_missing_days_is_not_annualised_as_if_every_step_were_one_day():
    """The same fund seen every market day and seen once a week has the same yearly swing and Sharpe ratio, give or
    take chance. Counting a five-day step as one day would more than double the weekly one."""
    import pandas as pd
    days = [str(d.date()) for d in pd.bdate_range("2025-01-06", periods=401)]
    nav = 1_000_000.0 * np.cumprod(1 + np.random.default_rng(3).normal(0.0012, 0.01, 401))
    daily, weekly = SC.Ledger(), SC.Ledger()
    for i, (d, v) in enumerate(zip(days, nav)):
        daily.record_day(d, float(v), {}, 400.0)
        if i % 5 == 0:
            weekly.record_day(d, float(v), {}, 400.0)
    a, b = daily.performance(), weekly.performance()
    assert (a["days"], a["steps_per_year"], a["days_missed"]) == (401, 252.0, 0)
    assert (b["days"], b["steps_per_year"], b["days_missed"]) == (81, 50.4, 320) and "320 weekdays in that span have no row" in b["note"]
    assert a["return_pct"] == b["return_pct"] and a["sharpe"] > 0.5
    assert 0.75 < b["sharpe"] / a["sharpe"] < 1.3 and 0.75 < b["vol_pct"] / a["vol_pct"] < 1.3
    steps = np.diff(nav[::5]) / nav[::5][:-1]
    as_if_daily = float(steps.mean() / steps.std(ddof=1) * np.sqrt(252))        # what counting each step as one day would claim
    assert as_if_daily / a["sharpe"] > 1.7 and b["sharpe"] == round(as_if_daily / np.sqrt(5), 2)
    assert "no row" not in a["note"]


def test_a_restated_price_series_rescales_open_calls_and_never_a_score_already_made():
    """After a split Yahoo halves every earlier close. A call still waiting must be scored in the new prices."""
    path = TMP / "restated" / "scorecards.json"
    L = SC.Ledger(path)
    old = {d: 100.0 + i for i, d in enumerate(DATES[:24])}
    L.record_calls("tech", "house", DATES[0], [call("OLD", 100.0)])
    assert L.score({"OLD": old}) == 1 and "ret_21d" in L.to_dict()["calls"][0]    # every horizon scored: finished
    L.record_calls("tech", "house", DATES[25], [call("AAPL", 200.0), call("MSFT", 100.0)])
    L.record_day(DATES[25], 1_000_000.0, {"tech": 1_000_000.0}, 400.0)
    done = L.to_dict()["calls"][0]
    assert L.restate({"AAPL": 0.5, "OLD": 0.5, "SPY": 0.99, "NOBODY": 2.0, "MSFT": float("nan")}, "SPY") == 2
    by = {r["ticker"]: r for r in L.to_dict()["calls"]}
    assert (by["AAPL"]["price"], by["AAPL"]["price_as_called"]) == (100.0, 200.0)
    assert by["MSFT"]["price"] == 100.0 and "price_as_called" not in by["MSFT"] and by["OLD"] == done
    assert L.track() == [{"date": DATES[25], "aum": 1_000_000.0, "rooms": {"tech": 1_000_000.0}, "spy": 396.0, "spy_as_recorded": 400.0}]
    assert L.score({"AAPL": {DATES[25]: 100.0, DATES[26]: 103.0}, "MSFT": {DATES[25]: 100.0, DATES[26]: 101.0}}) == 2
    assert {r["ticker"]: r.get("ret_1d") for r in L.to_dict()["calls"]} == {"OLD": 0.01, "AAPL": 0.03, "MSFT": 0.01}   # not a 48% fall
    assert L.restate({"AAPL": 0.5}) == 1 and L.to_dict()["calls"][1]["price_as_called"] == 200.0     # the first price is the one kept
    assert L.to_dict()["calls"][1]["ret_1d"] == 0.03                              # a score, once made, is never worked out again
    for junk in (None, "x", {}, {"AAPL": 0}, {"AAPL": -2}, {"AAPL": 1.0}, {"AAPL": "half"}):
        assert L.restate(junk, "SPY") == 0
    assert SC.Ledger(path).to_dict() == L.to_dict()                               # and the file keeps both prices


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("ok", t.__name__)
    print(len(tests), "passed")
