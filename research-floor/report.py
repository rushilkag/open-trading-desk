"""The fund's daily report: the one page where the owner sees everything.

  build()   the report as a plain dict, from plain inputs: the fund's snapshot, the rooms as /api/state serves them,
            the track record, the idea lab and Claude's spend. It reads no global, no file, no clock and no network
  html()    the same report as one plain page: inline CSS, no scripts, and every string escaped

What is in it: the fund's value, its return against SPY since the track record began (with an honest note when there
are too few days to mean anything), each room's exposure and P&L, the costs paid, what the risk officer did, every
person's scorecard, the idea lab's trials with every check, the survivors and their paper sleeves, what Claude cost
today, and the assumptions behind all of it.

What this file never does: it never works out a price, a trade, a weight, a score or a verdict. Every figure was
computed by the code that owns it (fund.py, scorecards.py, risk.py, lab.py), and this file only lays them out. The
few sums it does are the ones a reader would do by eye: long and short exposure from the positions shown, and a
percentage from two dollar amounts. It never calls a model. Paper only, like the rest.

Results are shown as they are, including a fund behind SPY, a strategy that lost and an idea that was killed.

Names, headlines, model text and anything read from a saved file are outside text. html() passes every value through
html.escape() on its way into the page, numbers included, so nothing from outside can become markup.
"""
from __future__ import annotations

import time
from html import escape

SHOW_TRIALS = 50          # the newest trials listed with every check. The rest are counted, and stay in lab.json
PAPER = "Paper only. There is no broker and no real order behind any number on this page."
ROLE_ORDER = ("md", "tape", "book", "long", "short")
CSS = """
body{font:15px/1.5 -apple-system,Segoe UI,Helvetica,Arial,sans-serif;color:#1c1f24;background:#f6f5f1;margin:0;padding:24px}
main{max-width:1080px;margin:0 auto}
h1{font-size:26px;margin:0 0 4px}h2{font-size:18px;margin:32px 0 8px;padding-top:12px;border-top:2px solid #1c1f24}
h3{font-size:15px;margin:18px 0 6px}p{margin:6px 0}.small{color:#5b616b;font-size:13px}
table{border-collapse:collapse;width:100%;margin:8px 0 14px;background:#fff}
th,td{border:1px solid #d9d6cc;padding:5px 8px;text-align:left;vertical-align:top}th{background:#ebe8de;font-weight:600}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.up{color:#17703b}.down{color:#b3261e}.note{background:#fff8dc;border:1px solid #e3d48a;padding:8px 12px;margin:10px 0}
.tiles{display:flex;flex-wrap:wrap;gap:10px;margin:12px 0}.tile{background:#fff;border:1px solid #d9d6cc;padding:8px 14px;min-width:150px}
.tile b{display:block;font-size:20px}ul{margin:6px 0 12px 20px;padding:0}
"""


# ---- small helpers: numbers that may be missing ---------------------------------------------------------
def _num(x) -> float | None:
    """`x` as a float, or None when it is missing or not a number."""
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) and x == x and abs(x) != float("inf") else None


def _share(part, whole) -> float | None:
    """`part` as a percentage of `whole`, to two decimals. None when either is missing or `whole` is not above zero."""
    a, b = _num(part), _num(whole)
    return None if a is None or b is None or b <= 0 else round(a / b * 100, 2)


def _dict(x) -> dict:
    return x if isinstance(x, dict) else {}


def _list(x) -> list:
    return x if isinstance(x, list) else []


# ---- build: the report as a dict ------------------------------------------------------------------------
def against_spy(performance: dict) -> str:
    """One honest sentence on the fund against SPY since the track record began. It says so when there is nothing
    to compare yet, and never calls a few days a result."""
    days, ret, spy = performance.get("days") or 0, _num(performance.get("return_pct")), _num(performance.get("spy_pct"))
    note = str(performance.get("note") or "")
    if days < 2 or ret is None:
        return f"There is no return to compare with SPY yet. {note}".strip()
    if spy is None:
        return f"Since {performance.get('since')} the fund is {ret:+.2f}%. SPY was not recorded for those days, so there is no comparison. {note}".strip()
    gap = round(ret - spy, 2)
    where = "level with SPY" if gap == 0 else f"{abs(gap):.2f} points {'ahead of' if gap > 0 else 'behind'} SPY"
    return f"Since {performance.get('since')} the fund is {ret:+.2f}% and SPY is {spy:+.2f}%: the fund is {where}. {note}".strip()


def _room(room: dict, book: dict) -> dict:
    """One room: what it is worth, what it holds on each side, what it has paid, and what the risk officer did."""
    positions = [p for p in _list(book.get("positions")) if isinstance(p, dict)]
    long = round(sum(p.get("value", 0.0) for p in positions if p.get("value", 0.0) > 0), 2)
    short = round(-sum(p.get("value", 0.0) for p in positions if p.get("value", 0.0) < 0), 2)
    nav, costs = _num(book.get("nav")), _dict(book.get("costs"))
    paid = {"trading": _num(costs.get("trading")) or 0.0, "borrow": _num(costs.get("borrow")) or 0.0}
    officer = _dict(room.get("risk"))                       # the risk officer's own drawdown, measured at the decision close
    acted_on = _num(officer.get("drawdown"))
    return {"id": room.get("id"), "name": room.get("name"), "strategy": _dict(room.get("strategy")).get("name"),
            "value": nav, "start": _num(book.get("start")), "pnl": _num(book.get("pnl")), "return_pct": _share(book.get("pnl"), book.get("start")),
            "cash": _num(book.get("cash")), "long": long, "short": short, "gross": round(long + short, 2), "net": round(long - short, 2),
            "long_pct": _share(long, nav), "short_pct": _share(short, nav), "gross_pct": _share(long + short, nav),
            "peak": _num(book.get("peak")), "below_peak_pct": None if _share(nav, book.get("peak")) is None else round(_share(nav, book.get("peak")) - 100, 2),
            "costs": {**paid, "total": round(paid["trading"] + paid["borrow"], 2)},
            # added: below_peak_pct is the room at the LATEST price. The risk officer acts on the room at its last decision
            # close, which is this figure. The two are different moments and are shown under different names
            "decision_below_peak_pct": None if acted_on is None else round(acted_on * 100, 2), "decision_as_of": officer.get("as_of"),
            "positions": [{k: p.get(k) for k in ("ticker", "qty", "avg", "mark", "value", "pnl")} for p in positions],
            "risk": _dict(room.get("risk")) or None, "record": _dict(room.get("record"))}


def _person(room: dict, p: dict) -> dict:
    card = _dict(p.get("card"))
    return {"room": room.get("name"), "name": p.get("name"), "title": p.get("title"), "role": p.get("role"), "strikes": p.get("shame"),
            "hires": p.get("hires"), "score_text": p.get("score_text"),
            **{k: card.get(k) for k in ("calls", "right", "wrong", "passes", "hit_pct", "bp", "edge_bp", "streak", "pending", "since")},
            **{k: card.get(k) for k in ("edge_right", "edge_wrong", "edge_hit_pct")},       # added: the same calls against the room's other stocks
            "last": _list(card.get("last"))}


def _trial(t: dict) -> dict:
    """One tested idea with every check, and nothing from its holdout: that is shown with the survivors."""
    sharpe = lambda key: _dict(t.get(key)).get("sharpe")
    return {"id": t.get("id"), "name": t.get("name"), "by": t.get("proposed_by"), "summary": t.get("summary"), "verdict": t.get("verdict"),
            "killed_by": t.get("killed_by"), "reason": t.get("reason"), "n_trials": t.get("n_trials"), "luck_bar": t.get("luck_bar"),
            "fit_sharpe": sharpe("fit"), "check_sharpe": sharpe("check"), "equal_fit_sharpe": sharpe("equal_fit"), "equal_check_sharpe": sharpe("equal_check"),
            "tested_at": t.get("tested_at"),
            "gates": [{"gate": g.get("gate"), "passed": bool(g.get("passed")), "detail": g.get("detail")} for g in _list(t.get("gates")) if isinstance(g, dict)]}


def build(fund: dict, rooms: list[dict], track: dict, lab: dict, trials: list[dict], spend: dict, assumptions: list[str],
          market: dict | None = None, made_at: float | None = None, claude_live: bool = False) -> dict:
    """The daily report as a plain dict that json.dumps can take.

    `fund` is Fund.snapshot(). `rooms` are the rooms as /api/state serves them (name, strategy, risk, record and
    people, each with a card). `track` is {"performance", "rows"} from the ledger. `lab` is /api/state's "lab".
    `trials` are the lab's saved trials, oldest first: the newest SHOW_TRIALS are listed with every check.
    `spend` is agents.spend_state(). Nothing handed in is changed.
    """
    fund, track, lab, market = _dict(fund), _dict(track), _dict(lab), _dict(market)
    performance, books = _dict(track.get("performance")), _dict(fund.get("rooms"))
    costs = _dict(fund.get("costs"))
    paid = {"trading": _num(costs.get("trading")) or 0.0, "borrow": _num(costs.get("borrow")) or 0.0}
    room_rows = [_room(r, _dict(books.get(r.get("id")))) for r in rooms if isinstance(r, dict)]
    people = [_person(r, p) for r in rooms if isinstance(r, dict) for p in _list(r.get("people")) if isinstance(p, dict)]
    people.sort(key=lambda p: (str(p["room"]), ROLE_ORDER.index(p["role"]) if p["role"] in ROLE_ORDER else len(ROLE_ORDER)))
    listed = [t for t in _list(trials) if isinstance(t, dict)]
    return {
        "made_at": made_at, "as_of": market.get("as_of"), "decided_on": market.get("decided_on"), "paper": PAPER,
        "fund": {"value": _num(fund.get("aum")), "start": _num(fund.get("start")), "pnl": _num(fund.get("pnl")),
                 "return_pct": _share(fund.get("pnl"), fund.get("start")), "day_pnl": _num(fund.get("day_pnl")), "cash": _num(fund.get("cash")),
                 "costs": {**paid, "total": round(paid["trading"] + paid["borrow"], 2)}},
        "track": {**performance, "against_spy": against_spy(performance), "rows": _list(track.get("rows"))},
        "rooms": room_rows,
        "risk": [{"room": r["name"], "say": r["risk"].get("say"), "cut": bool(r["risk"].get("cut")), "scale": r["risk"].get("scale"),
                  "forecast_vol": r["risk"].get("forecast_vol"), "drawdown": r["risk"].get("drawdown"), "as_of": r["risk"].get("as_of"),
                  "actions": [a.get("detail") for a in _list(r["risk"].get("actions")) if isinstance(a, dict)],
                  "flags": _list(r["risk"].get("flags"))} if r["risk"] else
                 {"room": r["name"], "say": "No review yet: the room has not finished a pass.", "cut": False, "scale": None, "forecast_vol": None,
                  "drawdown": None, "as_of": None, "actions": [], "flags": []} for r in room_rows],
        "people": people,
        "lab": {**{k: lab.get(k) for k in ("status", "trials", "trials_today", "daily_limit", "luck_bar", "note", "error")},
                "survivors": _list(lab.get("survivors")), "incubator": _list(lab.get("incubator")),
                "trial_list": [_trial(t) for t in listed[-SHOW_TRIALS:][::-1]], "not_listed": max(0, int(_num(lab.get("trials")) or len(listed)) - min(len(listed), SHOW_TRIALS))},
        "claude": {**_dict(spend), "live": bool(claude_live)},
        "assumptions": [str(a) for a in _list(assumptions)],
    }


# ---- html: the same report as one page --------------------------------------------------------------------
def _t(x) -> str:
    """Anything as safe page text. Every value in the page goes through here."""
    return escape("n/a" if x is None else str(x), quote=True)


def _usd(x, signed: bool = False) -> str:
    v = _num(x)
    return "n/a" if v is None else (f"{'-' if v < 0 else '+'}${abs(v):,.2f}" if signed else f"{'-' if v < 0 else ''}${abs(v):,.2f}")


def _pct(x, signed: bool = True, places: int = 2) -> str:
    v = _num(x)
    return "n/a" if v is None else f"{v:+.{places}f}%" if signed else f"{v:.{places}f}%"


def _n(x, places: int = 2) -> str:
    v = _num(x)
    return "n/a" if v is None else f"{v:,.{places}f}"


def _tone(x) -> str:
    v = _num(x)
    return "" if not v else " up" if v > 0 else " down"


def _table(head: list[str], rows: list[list], right: tuple = ()) -> str:
    """A table. A cell is plain text, or (text, extra class). Columns listed in `right` are right-aligned numbers."""
    if not rows:
        return '<p class="small">Nothing to show yet.</p>'
    cls = lambda i, extra="": f' class="{("n" if i in right else "") + extra}"' if i in right or extra else ""
    out = ["<table><tr>" + "".join(f"<th{cls(i)}>{_t(h)}</th>" for i, h in enumerate(head)) + "</tr>"]
    for row in rows:
        cells = [(c if isinstance(c, tuple) else (c, "")) for c in row]
        out.append("<tr>" + "".join(f"<td{cls(i, _t(extra))}>{_t(text)}</td>" for i, (text, extra) in enumerate(cells)) + "</tr>")
    return "".join(out) + "</table>"


def _tile(label: str, value: str, tone: str = "") -> str:
    return f'<div class="tile"><span class="small">{_t(label)}</span><b class="{_t(tone.strip())}">{_t(value)}</b></div>'


def _when(t) -> str:
    v = _num(t)
    return "n/a" if v is None else time.strftime("%Y-%m-%d %H:%M", time.localtime(v))


def _fund_part(r: dict) -> str:
    f, tr = _dict(r.get("fund")), _dict(r.get("track"))
    tiles = [_tile("Fund value", _usd(f.get("value"))), _tile("P&L since the start", _usd(f.get("pnl"), True), _tone(f.get("pnl"))),
             _tile("Return since the start", _pct(f.get("return_pct")), _tone(f.get("return_pct"))),
             _tile("Today, at the latest price", _usd(f.get("day_pnl"), True), _tone(f.get("day_pnl"))),
             _tile("Cash", _usd(f.get("cash"))), _tile("Costs paid so far", _usd(_dict(f.get("costs")).get("total")))]
    rows = [["Days recorded", tr.get("days")], ["From", tr.get("since")], ["Through", tr.get("through")],
            ["Fund return", (_pct(tr.get("return_pct")), _tone(tr.get("return_pct")))], ["SPY return", (_pct(tr.get("spy_pct")), _tone(tr.get("spy_pct")))],
            ["Worst drop", _pct(tr.get("max_drawdown_pct"))], ["Yearly swing", _pct(tr.get("vol_pct"), False)],
            ["Sharpe ratio", _n(tr.get("sharpe"))]]
    gaps = bool(_num(tr.get("days_missed")))                # a step over days the server did not record is more than one day
    rows += [["Best step between two recorded days" if gaps else "Best day", _pct(tr.get("best_day_pct"))],
             ["Worst step between two recorded days" if gaps else "Worst day", _pct(tr.get("worst_day_pct"))]]
    if gaps:
        rows.append(["Weekdays with no row", tr.get("days_missed")])
    small = f'<p class="small">{_t(tr.get("note"))}</p>' if tr.get("note") else ""
    return (f'<div class="tiles">{"".join(tiles)}</div><h2>Track record against SPY</h2><p class="note">{_t(tr.get("against_spy"))}</p>'
            + _table(["Since the track record began", ""], rows, right=(1,)) + small)


def _rooms_part(r: dict) -> str:
    rows = [[x.get("name"), x.get("strategy"), _usd(x.get("value")), (_usd(x.get("pnl"), True), _tone(x.get("pnl"))),
             (_pct(x.get("return_pct")), _tone(x.get("return_pct"))), f"{_usd(x.get('long'))} ({_pct(x.get('long_pct'), False, 1)})",
             f"{_usd(x.get('short'))} ({_pct(x.get('short_pct'), False, 1)})", _pct(x.get("gross_pct"), False, 1), _usd(x.get("cash")),
             _pct(x.get("below_peak_pct"), True, 1),
             "no decision yet" if x.get("decision_below_peak_pct") is None else f"{_pct(x.get('decision_below_peak_pct'), True, 1)} on {x.get('decision_as_of')}"]
            for x in _list(r.get("rooms"))]
    out = ["<h2>Rooms: exposure and P&amp;L</h2>",
           _table(["Room", "Strategy", "Value", "P&L", "Return", "Long", "Short", "Gross exposure", "Cash", "Against its past-year peak, at the latest price",
                   "Against its past-year peak at its last decision"], rows, right=tuple(range(2, 11))),
           '<p class="small">The risk officer acts on the last column: the room at the close its last decision was made on. The column before it is '
           "the room now, at the latest price, so the two can differ.</p>"]
    for x in _list(r.get("rooms")):
        pos = [[p.get("ticker"), _n(p.get("qty"), 0), _usd(p.get("avg")), _usd(p.get("mark")), _usd(p.get("value")),
                (_usd(p.get("pnl"), True), _tone(p.get("pnl")))] for p in _list(x.get("positions"))]
        out.append(f"<h3>{_t(x.get('name'))}: positions</h3>" + _table(["Stock", "Shares", "Average price", "Latest price", "Value", "P&L"], pos, right=(1, 2, 3, 4, 5)))
    return "".join(out)


def _costs_part(r: dict) -> str:
    rows = [[x.get("name"), _usd(_dict(x.get("costs")).get("trading")), _usd(_dict(x.get("costs")).get("borrow")), _usd(_dict(x.get("costs")).get("total"))]
            for x in _list(r.get("rooms"))]
    c = _dict(_dict(r.get("fund")).get("costs"))
    rows.append(["The fund", _usd(c.get("trading")), _usd(c.get("borrow")), _usd(c.get("total"))])
    return "<h2>Costs paid</h2>" + _table(["Room", "Trading costs", "Short borrow", "Total"], rows, right=(1, 2, 3))


def _risk_part(r: dict) -> str:
    out = ["<h2>What the risk officer did</h2>"]
    for x in _list(r.get("risk")):
        extra = [str(a) for a in _list(x.get("actions"))] + [f"Note: {f}" for f in _list(x.get("flags"))]
        out.append(f"<h3>{_t(x.get('room'))}{' (as of the ' + _t(x.get('as_of')) + ' close)' if x.get('as_of') else ''}</h3><p>{_t(x.get('say'))}</p>"
                   + ("<ul>" + "".join(f"<li>{_t(e)}</li>" for e in extra) + "</ul>" if extra else ""))
    return "".join(out)


def _people_part(r: dict) -> str:
    rows = []
    for p in _list(r.get("people")):
        hit = "too few calls" if p.get("hit_pct") is None else _pct(p.get("hit_pct"), False, 1)
        edge_hit = "too few calls" if p.get("edge_hit_pct") is None else _pct(p.get("edge_hit_pct"), False, 1)
        last = _dict(next(iter(_list(p.get("last"))), None))
        latest = f"{last.get('ticker')} on {last.get('as_of')}: {last.get('result')}" if last else "none scored yet"
        rows.append([p.get("room"), p.get("name"), p.get("title"), p.get("calls"), p.get("right"), p.get("wrong"), p.get("passes"), hit,
                     (_n(p.get("bp"), 1), _tone(p.get("bp"))), edge_hit, (_n(p.get("edge_bp"), 1), _tone(p.get("edge_bp"))), p.get("streak"),
                     p.get("pending"), p.get("strikes"), latest])
    return ("<h2>Scorecards</h2><p class=\"small\">A call is scored with the next close after it was made. Right, wrong, the hit rate and bp (basis "
            "points in the direction of the call) are the stock's own move, so they include whatever the whole market did that day: on a day "
            "everything rises, every LONG is right. The two edge columns take that out. They count the same calls against the room's other "
            "stocks that day. A hit rate is shown only after 5 right-or-wrong calls.</p>"
            + _table(["Room", "Name", "Desk", "Scored", "Right", "Wrong", "Passes", "Hit rate, market included", "bp, market included",
                      "Hit rate against the room", "Edge bp", "Streak", "Waiting", "Strikes", "Latest scored call"],
                     rows, right=tuple(range(3, 14))))


def _lab_part(r: dict) -> str:
    lab = _dict(r.get("lab"))
    out = [f"<h2>The idea lab</h2><p>Status: {_t(lab.get('status'))}. Ideas tested so far: {_t(lab.get('trials'))} "
           f"({_t(lab.get('trials_today'))} today, at most {_t(lab.get('daily_limit'))} a day). "
           f"To count as more than luck, the next idea's Sharpe ratio has to beat simply holding the same stocks equally by more than "
           f"{_t(_n(lab.get('luck_bar')))}. That is the largest margin the best of this many worthless ideas would be expected to show.</p>"]
    if lab.get("error"):
        out.append(f'<p class="note">{_t(lab.get("error"))}</p>')
    out.append("<h3>Survivors</h3>" + _table(
        ["Idea", "Rule", "Proposed by", "Later period", "Return", "SPY", "Same stocks held equally", "Worst drop", "Sleeve"],
        [[s.get("name"), s.get("summary"), s.get("by"), f"{s.get('start')} to {s.get('end')}", (_pct(s.get("return_pct"), True, 1), _tone(s.get("return_pct"))),
          _pct(s.get("benchmark_pct"), True, 1), _pct(s.get("equal_pct"), True, 1), _pct(s.get("max_drawdown_pct"), True, 1), s.get("sleeve")]
         for s in _list(lab.get("survivors"))], right=(4, 5, 6, 7)))
    out.append(f"<h3>Paper sleeves</h3><p class=\"note\">{_t(lab.get('note'))}</p>" + _table(
        ["Idea", "Status", "Opened", "Value", "Return", "Same stocks held equally, fully invested",
         "Held equally with as much in the market as the sleeve (what a strike is judged on)", "Strikes", "Market days", "Days to next check", "Closed on"],
        [[s.get("name"), s.get("status"), s.get("opened"), _usd(s.get("value")), (_pct(s.get("return_pct")), _tone(s.get("return_pct"))),
          _pct(s.get("equal_pct")), "not kept for this sleeve yet" if s.get("fair_pct") is None else _pct(s.get("fair_pct")),
          f"{s.get('strikes')} of {s.get('max_strikes')}", s.get("days"), s.get("days_to_next_check"), s.get("closed_on")]
         for s in _list(lab.get("incubator"))], right=(3, 4, 5, 6, 8, 9)))
    out.append("<h3>Trials, newest first</h3>")
    if lab.get("not_listed"):
        out.append(f'<p class="small">{_t(lab.get("not_listed"))} older trials are not listed here. Every one is kept in lab.json.</p>')
    if not _list(lab.get("trial_list")):
        out.append('<p class="small">No idea has been tested yet.</p>')
    for t in _list(lab.get("trial_list")):
        verdict = str(t.get("verdict") or "no verdict")
        out.append(f"<h3>{_t(t.get('name'))}: <span class=\"{'up' if verdict == 'survived' else 'down'}\">{_t(verdict.upper())}</span> "
                   f"<span class=\"small\">from {_t(t.get('by'))}, tested {_t(_when(t.get('tested_at')))}</span></h3>"
                   f"<p>{_t(t.get('summary'))}</p><p>{_t(t.get('reason'))}</p>"
                   + _table(["Check", "Result", "What was measured"],
                            [[g.get("gate"), ("passed", " up") if g.get("passed") else ("FAILED", " down"), g.get("detail")] for g in _list(t.get("gates"))]))
    return "".join(out)


def _claude_part(r: dict) -> str:
    c = _dict(r.get("claude"))
    cap = "no cap" if c.get("cap_usd") is None else _usd(c.get("cap_usd"))
    state = "writing the talk now" if c.get("live") else "off or at its cap: the floor is on its rule-based lines"
    rows = [["Claude is", state], ["Model", c.get("model")], ["Spent today", _usd(c.get("usd"))], ["Daily cap", cap], ["Calls today", c.get("calls")],
            ["Tokens in", _n(c.get("input_tokens"), 0)], ["Tokens out", _n(c.get("output_tokens"), 0)], ["Cap reached", "yes" if c.get("capped") else "no"]]
    return "<h2>Claude spend</h2>" + _table(["Today", ""], rows, right=(1,))


def html(report: dict) -> str:
    """The report as one self-contained page: inline CSS, no scripts, no outside files. Every value is escaped."""
    r = _dict(report)
    head = (f"<h1>Fund Floor: daily report</h1><p class=\"small\">Made {_t(_when(r.get('made_at')))}. Latest prices are dated {_t(r.get('as_of'))}; "
            f"decisions were made on the {_t(r.get('decided_on'))} close.</p><p class=\"note\">{_t(r.get('paper'))}</p>")
    assumptions = "<h2>Assumptions</h2><ul>" + "".join(f"<li>{_t(a)}</li>" for a in _list(r.get("assumptions"))) + "</ul>"
    body = head + _fund_part(r) + _rooms_part(r) + _costs_part(r) + _risk_part(r) + _people_part(r) + _lab_part(r) + _claude_part(r) + assumptions
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            f"<title>Fund Floor: daily report</title><style>{CSS}</style></head><body><main>{body}</main></body></html>")
