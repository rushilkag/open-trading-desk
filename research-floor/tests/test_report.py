"""The daily report: built from plain inputs, honest about what it shows, and safe to open in a browser.
No network, no saved file and no running floor: every input here is written out by hand.

  python -m pytest research-floor/tests/test_report.py     (or: python tests/test_report.py)
"""
import copy
import json
import sys
from html.parser import HTMLParser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import report as REPORT  # noqa: E402

GATES = ("trades", "fit", "check", "costs", "late", "luck", "copy")
NOTE = "Each sleeve is $50,000 of PAPER money and is NOT part of the fund's $1,000,000."
BAD = '<script>alert("x")</script><img src=x onerror=alert(1)>'          # what a hostile headline, name or model answer could hold


def card(**kw):
    return {"calls": 0, "right": 0, "wrong": 0, "passes": 0, "hit_pct": None, "bp": 0.0, "edge_bp": 0.0, "streak": 0, "pending": 0, "since": None,
            "last": [], **kw}


def room(rid="tech", name="Tech", **kw):
    people = [{"id": f"{rid}-{role}", "name": who, "role": role, "title": title, "shame": 0, "hires": 0, "score_text": "+$0.00", "card": card()}
              for role, title, who in (("tape", "Tape researcher", "Maya"), ("book", "Book researcher", "Leo"), ("long", "Long trader", "Priya"),
                                       ("short", "Short trader", "Sam"), ("md", "Managing Director", "Nora"))]
    return {"id": rid, "name": name, "strategy": {"id": "house", "name": "House rules"}, "people": people, "record": {},
            "risk": {"scale": 0.5, "forecast_vol": 0.31, "forecast_vol_after": 0.155, "drawdown": -0.12, "cut": True, "refused": False, "as_of": "2026-12-29",
                     "say": "Risk cut every target to 50% of its size.", "flags": ["Too little price history for AMD."],
                     "actions": [{"rule": "drawdown", "scale": 0.5, "detail": "The room is 12.0% below its past-year peak, so every target is cut to 50% of its size."}]},
            **kw}


def fund(pnl=-2500.0):
    book = {"start": 333_333.34, "cash": 280_000.0, "nav": 333_333.34 + pnl, "pnl": pnl, "gross": 80_000.0, "peak": 340_000.0,
            "costs": {"trading": 41.25, "borrow": 3.5}, "borrow_through": "2026-12-29",
            "positions": [{"ticker": "AAPL", "qty": 200, "avg": 250.0, "mark": 245.0, "value": 49_000.0, "pnl": -1000.0},
                          {"ticker": "AMD", "qty": -150, "avg": 200.0, "mark": 206.0, "value": -30_900.0, "pnl": -900.0}]}
    return {"aum": 1_000_000.0 + pnl, "start": 1_000_000.0, "pnl": pnl, "day_pnl": -310.5, "cash": 946_666.66, "rooms": {"tech": book},
            "costs": {"trading": 41.25, "borrow": 3.5}, "fills": [], "history": []}


def track(days=30, ret=-0.25, spy=1.4, **kw):
    return {"performance": {"days": days, "since": "2026-11-16", "through": "2026-12-30", "return_pct": ret, "spy_pct": spy, "max_drawdown_pct": -1.1,
                            "vol_pct": 3.2, "sharpe": -0.4, "best_day_pct": 0.3, "worst_day_pct": -0.5, "too_few_days": False, "note": "", **kw},
            "rows": [{"date": "2026-12-30", "aum": 997_500.0, "rooms": {"tech": 330_833.34}, "spy": 590.1}]}


def trial(k=0, verdict="killed", killed_by="check", **kw):
    detail = "Sharpe 0.31 after costs in 2015-2018, against 0.52 for holding the same stocks equally."
    t = {"id": f"lab-{k:08x}", "name": f"Lab idea {k:08x}", "summary": "Every day, buy the highest-scoring stock in the room.", "proposed_by": "Generator",
         "verdict": verdict, "killed_by": killed_by if verdict == "killed" else None, "n_trials": k + 1, "luck_bar": 0.42, "tested_at": 1798700000.0 + k,
         "reason": f"Killed by the {killed_by} check: {detail}" if verdict == "killed" else "It passed all 7 checks, which is not proof it will keep working.",
         "fit": {"sharpe": 0.9}, "check": {"sharpe": 0.31}, "equal_fit": {"sharpe": 0.5}, "equal_check": {"sharpe": 0.52},
         "gates": [{"gate": g, "passed": verdict != "killed" or g != killed_by, "detail": detail if g == killed_by else f"The {g} check, made up."} for g in GATES]}
    if verdict == "survived":
        t["holdout"] = {"start": "2019-01-02", "end": "2026-12-30", "return_pct": 987.6, "benchmark_pct": 160.2, "curve": [["2019-01-02", 100.0]]}
    return {**t, **kw}


def lab(trials=2, **kw):
    return {"status": "idle", "trials": trials, "trials_today": 2, "daily_limit": 12, "luck_bar": 0.46, "error": None, "note": NOTE,
            "survivors": [{"id": "lab-00000001", "name": "Lab idea 00000001", "summary": "Every day, buy the highest-scoring stock in the room.", "by": "Quant (Claude)",
                           "start": "2019-01-02", "end": "2026-12-30", "return_pct": 41.5, "benchmark_pct": 160.2, "equal_pct": 120.4, "max_drawdown_pct": -18.3,
                           "sharpe": 0.61, "beat_benchmark": False, "beat_equal": False, "sleeve": "open"}],
            "incubator": [{"id": "lab-00000001", "name": "Lab idea 00000001", "status": "open", "opened": "2026-12-28", "start": 50_000.0, "value": 49_800.0,
                           "return_pct": -0.4, "equal_pct": 0.7, "behind": True, "strikes": 1, "max_strikes": 3, "days": 21, "days_to_next_check": 19,
                           "last_step": "2026-12-29", "marked": "2026-12-30", "closed_on": None, "checks": []}], **kw}


SPEND = {"day": "2026-12-31", "usd": 0.0421, "cap_usd": 1.0, "calls": 37, "input_tokens": 41_000, "output_tokens": 2_900, "capped": False, "model": "claude-haiku-5-5"}
MARKET = {"spy": 590.1, "day": -0.004, "as_of": "2026-12-30", "decided_on": "2026-12-29"}


def built(**kw):
    args = {"fund": fund(), "rooms": [room()], "track": track(), "lab": lab(), "trials": [trial(0), trial(1, "survived")], "spend": SPEND,
            "assumptions": ["Paper only.", "Costs are estimates."], "market": MARKET, "made_at": 1798700000.0, "claude_live": False, **kw}
    return REPORT.build(**args)


class Page(HTMLParser):
    """Reads a page the way a browser would and keeps every tag and attribute it finds."""
    def __init__(self, text):
        super().__init__()
        self.tags, self.attrs, self.text = [], [], []
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        self.attrs += [name for name, _ in attrs]

    def handle_data(self, data):
        self.text.append(data)


def test_the_report_is_built_from_plain_inputs_and_changes_none_of_them():
    args = {"fund": fund(), "rooms": [room()], "track": track(), "lab": lab(), "trials": [trial(0), trial(1, "survived")], "spend": dict(SPEND),
            "assumptions": ["Paper only."], "market": dict(MARKET), "made_at": 1798700000.0, "claude_live": True}
    before = copy.deepcopy(args)
    rep = REPORT.build(**args)
    assert args == before and REPORT.build(**args) == rep and json.loads(json.dumps(rep, allow_nan=False)) == rep     # same in, same out, and plain JSON
    assert set(rep) == {"made_at", "as_of", "decided_on", "paper", "fund", "track", "rooms", "risk", "people", "lab", "claude", "assumptions"}
    assert rep["fund"] == {"value": 997_500.0, "start": 1_000_000.0, "pnl": -2500.0, "return_pct": -0.25, "day_pnl": -310.5, "cash": 946_666.66,
                           "costs": {"trading": 41.25, "borrow": 3.5, "total": 44.75}}
    tech = rep["rooms"][0]
    assert (tech["long"], tech["short"], tech["gross"], tech["net"]) == (49_000.0, 30_900.0, 79_900.0, 18_100.0)     # sums a reader could do by eye
    assert tech["long_pct"] == round(49_000.0 / tech["value"] * 100, 2) and tech["costs"]["total"] == 44.75 and tech["strategy"] == "House rules"
    assert abs(tech["below_peak_pct"] - (tech["value"] / 340_000.0 - 1) * 100) < 0.01 and tech["peak"] == 340_000.0
    assert rep["risk"] == [{"room": "Tech", "say": "Risk cut every target to 50% of its size.", "cut": True, "scale": 0.5, "forecast_vol": 0.31,
                            "drawdown": -0.12, "as_of": "2026-12-29", "flags": ["Too little price history for AMD."],
                            "actions": ["The room is 12.0% below its past-year peak, so every target is cut to 50% of its size."]}]
    assert [p["role"] for p in rep["people"]] == ["md", "tape", "book", "long", "short"] and rep["people"][0]["name"] == "Nora"
    assert rep["claude"] == {**SPEND, "live": True} and rep["as_of"] == "2026-12-30" and rep["decided_on"] == "2026-12-29" and rep["made_at"] == 1798700000.0
    source = (Path(REPORT.__file__)).read_text()
    imports = [x for x in source.splitlines() if x.startswith(("import ", "from "))]
    assert imports == ["from __future__ import annotations", "import time", "from html import escape"]        # no app, no network, no model, no file


def test_a_fund_behind_spy_is_reported_as_behind_and_a_few_days_are_never_called_a_result():
    say = lambda **kw: REPORT.against_spy(track(**kw)["performance"])
    assert say() == "Since 2026-11-16 the fund is -0.25% and SPY is +1.40%: the fund is 1.65 points behind SPY."
    assert say(ret=2.0, spy=1.4).endswith("the fund is 0.60 points ahead of SPY.") and say(ret=1.4, spy=1.4).endswith("the fund is level with SPY.")
    few = "2 days recorded. That is too few to mean anything, and no Sharpe ratio is shown under 20 days."
    assert say(days=2, note=few, too_few_days=True, sharpe=None).endswith("behind SPY. " + few)
    assert say(days=0, ret=None, spy=None, note="No days recorded yet.") == "There is no return to compare with SPY yet. No days recorded yet."
    assert "SPY was not recorded" in say(spy=None) and "behind" not in say(spy=None) and "ahead" not in say(spy=None)
    rep = built(track=track(days=2, note=few, too_few_days=True, sharpe=None, vol_pct=None))
    assert rep["track"]["against_spy"].endswith(few) and rep["track"]["sharpe"] is None and rep["track"]["rows"][0]["date"] == "2026-12-30"
    page = REPORT.html(rep)
    assert "1.65 points behind SPY" in page and "too few to mean anything" in page
    assert "<td>Sharpe ratio</td><td class=\"n\">n/a</td>" in page                # a number that does not exist is not invented
    assert 'class="tile"><span class="small">P&amp;L since the start</span><b class="down">-$2,500.00</b>' in page


def test_every_trial_is_listed_with_every_check_and_never_with_a_holdout_number():
    rep = built()
    listed = rep["lab"]["trial_list"]
    assert [t["verdict"] for t in listed] == ["survived", "killed"]              # newest first
    assert all([g["gate"] for g in t["gates"]] == list(GATES) and all(set(g) == {"gate", "passed", "detail"} for g in t["gates"]) for t in listed)
    killed = listed[1]
    assert killed["killed_by"] == "check" and [g["gate"] for g in killed["gates"] if not g["passed"]] == ["check"] and killed["by"] == "Generator"
    assert (killed["fit_sharpe"], killed["check_sharpe"], killed["equal_fit_sharpe"], killed["equal_check_sharpe"]) == (0.9, 0.31, 0.5, 0.52)
    assert "holdout" not in listed[0] and "987.6" not in json.dumps(listed)      # the later period is shown with the survivors, not as a check
    page = REPORT.html(rep)
    assert page.count("FAILED") == 1 and page.count(">passed<") == 13 and "KILLED" in page and "SURVIVED" in page
    assert "Sharpe 0.31 after costs in 2015-2018, against 0.52 for holding the same stocks equally." in page
    assert "+41.5%" in page and "+160.2%" in page and "+120.4%" in page          # a survivor that lost to SPY is shown losing to SPY
    many = [trial(k) for k in range(REPORT.SHOW_TRIALS + 7)]
    rep = built(trials=many, lab=lab(trials=len(many)))
    assert len(rep["lab"]["trial_list"]) == REPORT.SHOW_TRIALS and rep["lab"]["not_listed"] == 7 and rep["lab"]["trial_list"][0]["id"] == many[-1]["id"]
    assert "7 older trials are not listed here. Every one is kept in lab.json." in REPORT.html(rep)
    rep = built(trials=many[-REPORT.SHOW_TRIALS:], lab=lab(trials=400))          # the floor hands over only the newest ones
    assert rep["lab"]["not_listed"] == 400 - REPORT.SHOW_TRIALS


def test_the_page_says_paper_only_and_that_a_sleeve_is_not_part_of_the_fund():
    rep = built()
    page = REPORT.html(rep)
    assert rep["paper"] == REPORT.PAPER and "no broker and no real order" in rep["paper"] and REPORT.PAPER in page
    assert NOTE.replace("'", "&#x27;") in page and "1 of 3" in page and "$49,800.00" in page and rep["lab"]["note"] == NOTE
    assert "<li>Paper only.</li><li>Costs are estimates.</li>" in page and "Risk cut every target to 50% of its size." in page
    assert "Note: Too little price history for AMD." in page and "off or at its cap" in page and "$0.04" in page and "claude-haiku-5-5" in page
    for heading in ("Track record against SPY", "Rooms: exposure and P&amp;L", "Costs paid", "What the risk officer did", "Scorecards", "The idea lab",
                    "Survivors", "Paper sleeves", "Trials, newest first", "Claude spend", "Assumptions"):
        assert f">{heading}<" in page, heading
    assert "writing the talk now" in REPORT.html(built(claude_live=True))


def test_the_page_escapes_every_outside_string_and_has_no_script():
    person = lambda p: {**p, "name": BAD, "title": BAD, "score_text": BAD, "card": card(last=[{"ticker": BAD, "as_of": BAD, "result": BAD}], since=BAD)}
    r = room(name=BAD)
    r.update(strategy={"id": BAD, "name": BAD}, people=[person(p) for p in r["people"]],
             risk={**r["risk"], "say": BAD, "flags": [BAD], "as_of": BAD, "actions": [{"rule": BAD, "scale": 0.5, "detail": BAD}]})
    f = fund()
    f["rooms"]["tech"]["positions"][0]["ticker"] = BAD
    hostile = trial(0, name=BAD, summary=BAD, proposed_by=BAD, reason=BAD, verdict=BAD,
                    gates=[{"gate": BAD, "passed": False, "detail": BAD}])
    sleeve = {**lab()["incubator"][0], "name": BAD, "status": BAD, "opened": BAD, "closed_on": BAD, "days": BAD}
    survivor = {**lab()["survivors"][0], "name": BAD, "summary": BAD, "by": BAD, "start": BAD, "end": BAD, "sleeve": BAD}
    rep = REPORT.build(fund=f, rooms=[r], track=track(note=BAD, since=BAD, through=BAD), trials=[hostile],
                       lab=lab(status=BAD, error=BAD, note=BAD, trials=BAD, trials_today=BAD, daily_limit=BAD, incubator=[sleeve], survivors=[survivor]),
                       spend={**SPEND, "model": BAD}, assumptions=[BAD], market={"as_of": BAD, "decided_on": BAD}, made_at=1798700000.0)
    page = REPORT.html(rep)
    assert "<script" not in page.lower() and "<img" not in page.lower() and BAD not in page
    seen = Page(page)
    assert set(seen.tags) <= {"html", "head", "meta", "title", "style", "body", "main", "h1", "h2", "h3", "p", "div", "span", "b", "table", "tr", "th",
                              "td", "ul", "li"}                                  # nothing the inputs held became a tag
    assert set(seen.attrs) <= {"lang", "charset", "name", "content", "class"} and "script" not in seen.tags
    shown = sum(BAD in x for x in seen.text)                                     # and all of it is still there to read, as text
    assert shown >= 45 and page.count("&lt;script&gt;") >= shown
    assert "onerror" not in "".join(seen.attrs)


def test_missing_and_odd_inputs_still_give_a_page():
    empty = REPORT.build(fund={}, rooms=[], track={}, lab={}, trials=[], spend={}, assumptions=[])
    page = REPORT.html(empty)
    assert empty["fund"]["value"] is None and empty["rooms"] == [] and empty["lab"]["trial_list"] == [] and empty["made_at"] is None
    assert "Made n/a" in page and "No idea has been tested yet." in page and "Nothing to show yet." in page and "There is no return to compare with SPY yet." in page
    odd = REPORT.build(fund={"aum": float("nan"), "rooms": {"tech": {"nav": None, "positions": "none", "costs": None}}, "costs": "free"},
                       rooms=[{"id": "tech", "name": "Tech", "people": [{"name": "Maya", "role": "intern", "card": None}, "nobody"], "risk": None}, None],
                       track={"performance": None, "rows": None}, lab={"survivors": None, "incubator": "x", "trials": "many"}, trials=[None, "x", {"gates": [1]}],
                       spend=None, assumptions=None, market=None)
    page = REPORT.html(odd)
    assert odd["fund"]["value"] is None and odd["rooms"][0]["value"] is None and odd["rooms"][0]["positions"] == [] and odd["fund"]["costs"]["total"] == 0.0
    assert odd["risk"][0]["say"] == "No review yet: the room has not finished a pass." and odd["people"][0]["calls"] is None
    assert len(odd["lab"]["trial_list"]) == 1 and odd["lab"]["trial_list"][0]["gates"] == [] and odd["lab"]["not_listed"] == 0
    assert "nan" not in page.lower() and "None" not in page and "No review yet" in page and "n/a" in page
    assert REPORT.html(None).startswith("<!doctype html>") and REPORT.html({"lab": "x", "rooms": 3}).endswith("</html>")


# ---- added with the review of December 2026 ----
def test_the_page_names_which_moment_each_drawdown_is_from_and_what_a_hit_rate_includes():
    rep = built()
    tech = rep["rooms"][0]
    assert abs(tech["below_peak_pct"] - (tech["value"] / 340_000.0 - 1) * 100) < 0.01          # the room now, at the latest price
    assert tech["decision_below_peak_pct"] == -12.0 and tech["decision_as_of"] == "2026-12-29"   # what the risk officer acted on
    assert tech["decision_below_peak_pct"] == round(rep["risk"][0]["drawdown"] * 100, 2) != tech["below_peak_pct"]
    page = REPORT.html(rep)
    assert "Against its past-year peak, at the latest price" in page and "Against its past-year peak at its last decision" in page and "-12.0% on 2026-12-29" in page
    assert ">Against its past-year peak<" not in page and "The risk officer acts on the last column" in page
    quiet = REPORT.build(fund=fund(), rooms=[room(risk=None)], track=track(), lab=lab(), trials=[], spend=SPEND, assumptions=[], market=MARKET,
                         made_at=1.0, claude_live=False)
    assert quiet["rooms"][0]["decision_below_peak_pct"] is None and "no decision yet" in REPORT.html(quiet)
    assert "include whatever the whole market did that day" in page and "Hit rate, market included" in page and "Hit rate against the room" in page
    scored = room()
    scored["people"][0]["card"] = card(calls=9, right=8, wrong=1, hit_pct=88.9, edge_right=4, edge_wrong=5, edge_hit_pct=44.4, bp=310.0, edge_bp=-12.0)
    rep = built(rooms=[scored])
    maya = next(x for x in rep["people"] if x["name"] == "Maya")
    assert (maya["hit_pct"], maya["edge_hit_pct"], maya["edge_right"], maya["edge_wrong"]) == (88.9, 44.4, 4, 5)
    assert "88.9%" in REPORT.html(rep) and "44.4%" in REPORT.html(rep)


def test_the_page_says_what_the_luck_bar_is_measured_against_and_when_a_step_is_not_a_day():
    page = REPORT.html(built())
    assert "has to beat simply holding the same stocks equally by more than 0.46" in page and "beat a Sharpe ratio of 0.46" not in page
    assert "Best day" in page and "Worst day" in page and "Weekdays with no row" not in page
    gaps = REPORT.html(built(track=track(days_missed=7, steps_per_year=180.0, note="7 weekdays have no row, so a step is longer than a day.")))
    assert "Best step between two recorded days" in gaps and "Best day" not in gaps and "Weekdays with no row" in gaps
    assert "7 weekdays have no row, so a step is longer than a day." in gaps
    sleeves = REPORT.html(built(lab=lab(incubator=[{**lab()["incubator"][0], "fair_pct": -0.1}])))
    assert "what a strike is judged on" in sleeves and "-0.10%" in sleeves and "not kept for this sleeve yet" in page


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("ok", t.__name__)
    print(len(tests), "passed")
