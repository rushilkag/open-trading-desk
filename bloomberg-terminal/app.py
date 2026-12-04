"""Bloomberg-style market screen in the terminal (Textual). Run:  textual serve "python app.py"

Read-only: this app shows data. It has no order entry and never asks for exchange keys.
"""
from __future__ import annotations

import time
from datetime import datetime, timedelta

from rich.table import Table
from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical
from textual.message import Message
from textual.screen import ModalScreen
from textual.widget import Widget
from textual.widgets import Input, Static
from textual_plotext import PlotextPlot

import feeds
from feeds import UTC, Quote, now_utc

AMBER, GREEN, RED, MENU = "#e2b07a", "#8fd68c", "#dd5a55", "#6e1a1e"
WHITE, DIM, BLUE = "#ececec", "#8f8271", "#2f6fed"
FLASH_UP, FLASH_DN = "#1f5f2a", "#7a1f1f"
SEA, LAND_NODATA = "#0c2440", "#2f3b36"
A_RGB, G_RGB, R_RGB = (226, 176, 122), (143, 214, 140), (221, 90, 85)

CRYPTO_SECS, QUOTE_SECS, NEWS_SECS, MAP_SECS, CANDLE_SECS = 5, 30, 120, 300, 15
RANGES = {"1D": ("5m", 401), "5D": ("30m", 240), "1M": ("4h", 180), "6M": ("1d", 182),
          "YTD": ("1d", None), "1Y": ("1d", 365)}
HISTORY_SHOWN = 144  # five-minute candles drawn on the 1D chart (12 hours), next to 44 forecast steps


# ------------------------------------------------------------------ formatting
def decimals(ticker: str, v: float) -> int:
    a = abs(v)
    if ticker in ("USGG10YR", "DXY"):
        return 3
    if ticker.endswith("USD") and a >= 10000:
        return 0
    if a < 2 or ticker in ("EURUSD",):
        return 4
    return 2


def fmt_time(q: Quote) -> str:
    if not q.time:
        return ""
    t = q.time.astimezone(UTC)
    if q.dated_only or t.date() != now_utc().date():
        return t.strftime("%d %b")
    return t.strftime("%H:%M")


def colour(v: float | None) -> str:
    if v is None or abs(v) < 1e-12:
        return WHITE
    return GREEN if v > 0 else RED


def _mix(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def move_colour(pct: float | None) -> str:
    """Country colour: grey at 0, full green at +2% and beyond, full red at -2% and beyond."""
    if pct is None:
        return LAND_NODATA
    grey, green, red = (112, 108, 96), (46, 170, 74), (221, 60, 56)
    t = max(-1.0, min(1.0, pct / 2.0))
    c = _mix(grey, green, t) if t >= 0 else _mix(grey, red, -t)
    return "#%02x%02x%02x" % c


# ------------------------------------------------------------------ small widgets
class View(Widget):
    """A widget whose content is built from live state each time it is drawn."""

    def __init__(self, builder, **kw):
        super().__init__(**kw)
        self._builder = builder

    def render(self):
        return self._builder(self.size.width, self.size.height)


class Chip(Static):
    """A clickable tab."""

    class Pressed(Message):
        def __init__(self, chip: "Chip"):
            super().__init__()
            self.chip = chip

    def __init__(self, label: str, group: str, value: str, on: bool = False):
        super().__init__(label, classes="chip " + group + (" on" if on else ""))
        self.group, self.value = group, value

    def on_click(self) -> None:
        self.post_message(self.Pressed(self))


def panel_title(left: str, right: str = "") -> Static:
    t = f"[{BLUE}]█[/] [b]{left}[/b]"
    if right:
        t += f" [{DIM}]│[/] [b]{right}[/b]"
    return Static(t, classes="ptitle")


# ------------------------------------------------------------------ GP: price chart screen
class ChartScreen(ModalScreen):
    BINDINGS = [("escape", "dismiss", "Close")]

    def __init__(self, shown: str, symbol: str):
        super().__init__()
        self.shown, self.symbol = shown, symbol

    def compose(self) -> ComposeResult:
        with Vertical(id="gpbox"):
            yield Static(f"[{BLUE}]█[/] [b]{self.shown}[/b] [{DIM}]│[/] [b]GP[/b]  loading 2 years of "
                         f"daily candles for {self.symbol} …", id="gptitle", classes="ptitle")
            plot = PlotextPlot(id="gpplot")
            plot.theme = "bbterm"
            yield plot
            yield Static(f"[{DIM}]Esc closes · candles: OpenBB (Yahoo) · averages computed here "
                         f"from the closes[/]", id="gpfoot")

    def on_mount(self) -> None:
        self.load()

    @work(thread=True)
    def load(self) -> None:
        try:
            df = feeds.history(self.symbol, years=2.0)
            df["ma50"] = df["close"].rolling(50).mean()
            df["ma200"] = df["close"].rolling(200).mean()
            cut = df.index[-1] - timedelta(days=730)
            df = df[df.index >= cut]
            self.app.call_from_thread(self.draw, df)
        except Exception as e:
            self.app.call_from_thread(
                self.query_one("#gptitle", Static).update,
                f"[{BLUE}]█[/] [b]{self.shown} GP[/b]  [{RED}]no data: {type(e).__name__}: {str(e)[:90]}[/]")

    def draw(self, df) -> None:
        plot = self.query_one("#gpplot", PlotextPlot)
        plt = plot.plt
        plt.clear_figure()
        plt.date_form("d/m/Y")
        dates = [d.strftime("%d/%m/%Y") for d in df.index]
        plt.candlestick(dates, {"Open": list(df["open"]), "Close": list(df["close"]),
                                "High": list(df["high"]), "Low": list(df["low"])}, colors=[G_RGB, R_RGB])
        for col, rgb, label in (("ma50", A_RGB, "50 day avg"), ("ma200", (110, 160, 255), "200 day avg")):
            s = df[col].dropna()
            if len(s):
                plt.plot([d.strftime("%d/%m/%Y") for d in s.index], list(s), color=rgb, label=label,
                         marker="braille")
        _style(plt)
        plot.refresh()
        last, prev = float(df["close"].iloc[-1]), float(df["close"].iloc[-2])
        d = decimals(self.shown, last)
        ma50, ma200 = df["ma50"].iloc[-1], df["ma200"].iloc[-1]
        self.query_one("#gptitle", Static).update(
            f"[{BLUE}]█[/] [b]{self.shown}[/b] [{DIM}]│[/] [b]GP[/b]  {self.symbol} · daily · "
            f"{df.index[0]:%d %b %Y} – {df.index[-1]:%d %b %Y}   Last [b]{last:,.{d}f}[/b] "
            f"[{colour(last - prev)}]{last - prev:+,.{d}f} ({(last - prev) / prev * 100:+.2f}%)[/]   "
            f"[{AMBER}]50d {ma50:,.{d}f}[/]  [#6ea0ff]200d {ma200:,.{d}f}[/]")


# chart colours: black canvas, amber ticks (the widget re-applies its theme on every draw)
from plotext._dict import themes as _plotext_themes
from textual_plotext.plot import _rgbify_theme
_plotext_themes["bbterm"] = _rgbify_theme((0, 0, 0), (0, 0, 0), A_RGB, "default",
                                          [(240, 240, 240), A_RGB, G_RGB, R_RGB])


def _style(plt, yvalues=None) -> None:
    plt.xaxes(True, False)
    plt.yaxes(True, False)
    if yvalues:
        lo, hi = min(yvalues), max(yvalues)
        span = (hi - lo) or 1
        step = next((s for s in (1, 2, 5, 10, 20, 50, 100, 200, 250, 500, 1000, 2000, 5000, 10000, 20000)
                     if span / s <= 6), 50000)
        ticks = [v for v in range(int(lo // step) * step, int(hi) + step, step) if lo <= v <= hi]
        if len(ticks) >= 2:
            plt.yticks(ticks, [f"{v:,}" for v in ticks])


# ------------------------------------------------------------------ the terminal
class Terminal(App):
    TITLE = "Global Markets"
    CSS_PATH = "terminal.tcss"
    BINDINGS = [("ctrl+q", "quit", "Quit"), ("escape", "focus_cmd", "Command line")]

    def __init__(self):
        super().__init__()
        self.idx: list[Quote] = []
        self.stk: list[Quote] = []
        self.mac: list[Quote] = [Quote(t, n) for t, n, _, _ in feeds.MACRO]
        self.moves: dict[str, float] = {}
        self.stories: list[feeds.Story] = []
        self.candles = None            # BTC candles for the active range
        self.candles_5m = None         # BTC five-minute candles (Kronos input)
        self.paths = None              # (timestamps, array[n_paths, steps], anchor_candle_time)
        self.kronos_note = "waiting for candles"
        self.kronos_busy = False
        self.range = "1D"
        self.map_mode = "map"
        self.news_filter = "all"
        self.flash: dict[str, tuple[int, float]] = {}
        self.status: dict[str, tuple[bool, str, datetime | None]] = {}

    # ---------------------------------------------------------------- layout
    def compose(self) -> ComposeResult:
        with Horizontal(id="cmdbar"):
            yield Static("▟▛", id="logo")
            yield Input(placeholder="ticker + GP + Enter   (NVDA GP · SPX GP · BTC GP)   HELP", id="cmd")
            yield Static("", id="clock")
        with Horizontal(id="menubar"):
            yield Static("Global Markets ▾", classes="menu active")
            for m in ("QuickTake", "Markets", "News", "Research ▾", "Analytics ▾", "Portfolios ▾"):
                yield Static(m, classes="menu")
            yield Static("", id="menufill")
            yield Static("Options ▾", classes="menu")
        with Horizontal(id="row1"):
            with Vertical(classes="panel", id="p_idx"):
                yield panel_title("GLOBAL EQUITIES", "MAJOR INDICES")
                yield View(lambda w, h: self.quote_table(self.idx, w, flags=True), id="v_idx")
            with Vertical(classes="panel", id="p_stk"):
                yield panel_title("GLOBAL EQUITIES", "KEY STOCKS (US)")
                yield View(lambda w, h: self.quote_table(self.stk, w), id="v_stk")
            with Vertical(classes="panel", id="p_map"):
                yield panel_title("GLOBAL MARKETS", "MARKET IMPACT")
                with Horizontal(classes="chips"):
                    yield Chip("World Map", "mapmode", "map", on=True)
                    yield Chip("Equity Move", "mapmode", "equity")
                    yield Chip("Currency Move", "mapmode", "fx")
                    yield Chip("Commodity Move", "mapmode", "commodity")
                yield View(self.map_view, id="v_map")
        with Horizontal(id="row2"):
            with Vertical(classes="panel", id="p_mac"):
                yield panel_title("GLOBAL MACRO INDICATORS", "RATES • FX • COMMODITIES • CRYPTO")
                yield View(lambda w, h: self.quote_table(self.mac, w), id="v_mac")
            with Vertical(classes="panel", id="p_btc"):
                yield panel_title("MARKET MOVE", "INTRADAY (BTC)")
                with Horizontal(classes="chips"):
                    for r in RANGES:
                        yield Chip(r, "range", r, on=(r == "1D"))
                yield Static("", id="kronos")
                plot = PlotextPlot(id="btcplot")
                plot.theme = "bbterm"
                yield plot
            with Vertical(classes="panel", id="p_top"):
                yield panel_title("GLOBAL MARKET THEMES", "TOP STORIES")
                yield View(self.top_stories, id="v_top")
        with Vertical(classes="panel", id="p_news"):
            with Horizontal(id="newshead"):
                yield panel_title("LATEST GLOBAL NEWS & MARKET IMPACT")
                yield Static("", id="newsfill")
                for label, val in (("All News", "all"), ("Equities", "equities"), ("Macro", "macro"),
                                   ("Commodities", "commodities"), ("Crypto", "crypto")):
                    yield Chip(label, "newsfilter", val, on=(val == "all"))
            yield View(self.news_table, id="v_news")
        yield Static("", id="feeds")

    def on_mount(self) -> None:
        self.tick_clock()
        self.set_interval(1, self.tick_clock)
        self.load_quotes(); self.set_interval(QUOTE_SECS, self.load_quotes)
        self.load_crypto(); self.set_interval(CRYPTO_SECS, self.load_crypto)
        self.load_candles(); self.set_interval(CANDLE_SECS, self.load_candles)
        self.load_news(); self.set_interval(NEWS_SECS, self.load_news)
        self.load_map(); self.set_interval(MAP_SECS, self.load_map)
        self.query_one("#cmd", Input).focus()

    # ---------------------------------------------------------------- feeds (threads)
    def _ok(self, name: str, text: str = "") -> None:
        self.status[name] = (True, text, now_utc())

    def _fail(self, name: str, e: Exception) -> None:
        old = self.status.get(name)
        self.status[name] = (False, f"{type(e).__name__}: {str(e)[:60]}", old[2] if old else None)

    @work(thread=True, exclusive=True, group="quotes")
    def load_quotes(self) -> None:
        try:
            idx, stk, mac = feeds.indices(), feeds.stocks(), feeds.macro()
            bad = [q.ticker for q in idx + stk + mac if q.error and q.error != "pending"]
            self._ok("Yahoo", f"{len(bad)} missing: {' '.join(bad[:4])}" if bad else "")
            ten = next((q for q in mac if q.ticker == "USGG10YR"), None)
            if ten is not None:
                self.status["US10Y"] = (ten.source == "FRED", ten.source, now_utc())
            self.call_from_thread(self.apply_quotes, idx, stk, mac)
        except Exception as e:
            self._fail("Yahoo", e)
        self.call_from_thread(self.draw_status)

    def apply_quotes(self, idx, stk, mac) -> None:
        crypto = {q.ticker: q for q in self.mac if q.source and q.symbol and "/" in q.symbol}
        mac = [crypto.get(q.ticker, q) if q.error == "pending" else q for q in mac]
        for new, old in ((idx, self.idx), (stk, self.stk), (mac, self.mac)):
            self._mark_flashes(new, old)
        self.idx, self.stk, self.mac = idx, stk, mac
        for v in ("#v_idx", "#v_stk", "#v_mac", "#v_news", "#v_map"):
            self.query_one(v).refresh()

    @work(thread=True, exclusive=True, group="crypto")
    def load_crypto(self) -> None:
        try:
            qs = feeds.crypto_quotes()
            self._ok(feeds._EX["name"].capitalize())
            self.call_from_thread(self.apply_crypto, qs)
        except Exception as e:
            self._fail("Crypto", e)
        self.call_from_thread(self.draw_status)

    def apply_crypto(self, qs: list[Quote]) -> None:
        by = {q.ticker: q for q in qs}
        new = [by.get(q.ticker, q) for q in self.mac]
        self._mark_flashes(new, self.mac)
        self.mac = new
        self.query_one("#v_mac").refresh()

    def _mark_flashes(self, new: list[Quote], old: list[Quote]) -> None:
        prev = {q.ticker: q.last for q in old}
        for q in new:
            p = prev.get(q.ticker)
            if p is not None and q.last is not None and q.last != p:
                self.flash[q.ticker] = (1 if q.last > p else -1, time.time() + 4)

    @work(thread=True, exclusive=True, group="candles")
    def load_candles(self) -> None:
        try:
            tf, limit = RANGES[self.range]
            if limit is None:
                limit = now_utc().timetuple().tm_yday
            rng = self.range
            df = feeds.crypto_candles("BTC", tf, limit)
            five = df if rng == "1D" else feeds.crypto_candles("BTC", "5m", 401)
            self.call_from_thread(self.apply_candles, rng, df, five)
        except Exception as e:
            self._fail("Candles", e)
            self.call_from_thread(self.draw_status)

    def apply_candles(self, rng, df, five) -> None:
        if rng != self.range:
            return
        self.candles, self.candles_5m = df, five
        self.status.pop("Candles", None)
        closed = five.iloc[:-1]  # the last row is still forming
        anchor = closed["timestamps"].iloc[-1]
        # one forecast at a time: on a CPU a run can take longer than one candle
        if not self.kronos_busy and (self.paths is None or self.paths[2] != anchor):
            self.kronos_busy = True
            self.run_kronos(closed, anchor)
        self.draw_btc()

    @work(thread=True, group="kronos")
    def run_kronos(self, closed, anchor) -> None:
        try:
            self.kronos_note = "next run in progress…" if self.paths else "Kronos computing 100 paths…"
            self.call_from_thread(self.draw_btc)
            import kronos_paths
            t0 = time.time()
            ts, arr = kronos_paths.paths(closed)
            self.paths = (ts, arr, anchor)
            self.kronos_note = ""
            self._ok("Kronos", f"{arr.shape[0]} paths in {time.time() - t0:.0f}s")
        except Exception as e:
            self.kronos_note = f"Kronos off: {type(e).__name__}"
            self._fail("Kronos", e)
        self.kronos_busy = False
        self.call_from_thread(self.draw_btc)
        self.call_from_thread(self.draw_status)

    @work(thread=True, exclusive=True, group="news")
    def load_news(self) -> None:
        try:
            stories, st = feeds.news()
            bad = [k for k, v in st.items() if not v.startswith("ok")]
            if stories:
                self._ok("RSS", f"{len(st) - len(bad)}/{len(st)} feeds")
                self.stories = stories
            else:
                self.status["RSS"] = (False, "; ".join(f"{k}: {v}" for k, v in list(st.items())[:2]), None)
            self.call_from_thread(self.query_one("#v_news").refresh)
            self.call_from_thread(self.query_one("#v_top").refresh)
        except Exception as e:
            self._fail("RSS", e)
        self.call_from_thread(self.draw_status)

    @work(thread=True, exclusive=True, group="map")
    def load_map(self) -> None:
        try:
            self.moves = feeds.country_moves()
            self._ok("Map", f"{len(self.moves)}/{len(feeds.COUNTRY_INDEX)} countries")
            self.call_from_thread(self.query_one("#v_map").refresh)
        except Exception as e:
            self._fail("Map", e)
        self.call_from_thread(self.draw_status)

    # ---------------------------------------------------------------- drawing
    def tick_clock(self) -> None:
        n = now_utc()
        self.query_one("#clock", Static).update(
            f"LIVE DATA  •  {n:%d %b %Y}".upper() + f"  [{AMBER}]■[/]  [{AMBER}]{n:%H:%M:%S}[/]  GMT ")
        if self.flash:
            live = {k: v for k, v in self.flash.items() if v[1] > time.time()}
            if len(live) != len(self.flash):
                self.flash = live
                for v in ("#v_idx", "#v_stk", "#v_mac"):
                    self.query_one(v).refresh()

    def draw_status(self) -> None:
        parts = []
        for name, (ok, text, t) in self.status.items():
            mark = f"[{GREEN}]●[/]" if ok else f"[{RED}]●[/]"
            when = f" {t:%H:%M:%S}" if t else ""
            parts.append(f"{mark} {name}{when}" + (f" [{DIM}]{text}[/]" if text else ""))
        self.query_one("#feeds", Static).update(f"[{DIM}]FEEDS[/]  " + "   ".join(parts))

    def quote_table(self, rows: list[Quote], width: int, flags: bool = False) -> Table:
        t = Table(box=None, expand=True, padding=(0, 1), header_style=f"{AMBER}", show_edge=False)
        if flags:
            t.add_column("", width=2, no_wrap=True)
        t.add_column("Ticker", no_wrap=True, min_width=6)
        t.add_column("Name", no_wrap=True, ratio=1, overflow="ellipsis")
        for h in ("Last", "Net Chg", "% Chg", "Time"):
            t.add_column(h, justify="right", no_wrap=True)
        if not rows:
            t.add_row(*([""] if flags else []), Text("loading…", style=DIM), "", "", "", "", "")
            return t
        for q in rows:
            cells = [Text(q.country, style=DIM)] if flags else []
            cells += [Text(q.ticker, style=AMBER), Text(q.name, style=AMBER)]
            if q.last is None:
                why = "" if q.error in ("", "pending") else q.error[:18]
                cells += [Text("—", style=DIM), Text("", style=DIM), Text("", style=DIM), Text(why, style=DIM)]
            else:
                d = decimals(q.ticker, q.last)
                fl = self.flash.get(q.ticker)
                bg = "" if not fl else f" on {FLASH_UP if fl[0] > 0 else FLASH_DN}"
                c = colour(q.chg)
                cells += [Text(f"{q.last:,.{d}f}", style=f"bold {WHITE}{bg}"),
                          Text("" if q.chg is None else f"{q.chg:+,.{d}f}", style=c),
                          Text("" if q.pct is None else f"{q.pct:+.2f}%", style=c),
                          Text(fmt_time(q), style=AMBER)]
            t.add_row(*cells)
        return t

    def map_view(self, w: int, h: int):
        if self.map_mode != "map":
            return self.movers(w, h)
        if w < 8 or h < 4:
            return Text("")
        grid = feeds.world_grid(w, h * 2)
        legend = [(2.0, "+2.0%"), (1.0, "+1.0%"), (0.0, "+0.0%"), (-1.0, "-1.0%"), (-2.0, "-2.0%")]
        l0 = h - len(legend) - 1
        caption = " Equity index % change, latest session " if self.moves else " loading country indices… "
        out = Text()
        for row in range(h):
            top, bot = grid[row * 2], grid[row * 2 + 1]
            col = 0
            if l0 <= row < l0 + len(legend):
                v, label = legend[row - l0]
                out.append(" ", style="on #000000")
                out.append("██", style=f"{move_colour(v)} on #000000")
                out.append(f" {label} ", style=f"{AMBER} on #000000")
                col = 10
            end = w
            if row == h - 1 and w > len(caption) + 12:
                end = w - len(caption)
            for x in range(col, end):
                a = move_colour(self.moves.get(top[x])) if top[x] else SEA
                b = move_colour(self.moves.get(bot[x])) if bot[x] else SEA
                out.append("▀", style=f"{a} on {b}")
            if end < w:
                out.append(caption, style=f"{AMBER} on #000000")
            if row < h - 1:
                out.append("\n")
        return out

    def movers(self, w: int, h: int) -> Table:
        if self.map_mode == "equity":
            rows = sorted((q for q in self.idx + self.stk if q.pct is not None), key=lambda q: -q.pct)
        elif self.map_mode == "fx":
            rows = [q for q in self.mac if q.ticker in ("DXY", "EURUSD", "USDJPY", "USGG10YR") and q.pct is not None]
        else:
            rows = [q for q in self.mac if q.ticker in ("GC1", "SI1", "CL1", "BTCUSD", "ETHUSD") and q.pct is not None]
        t = Table(box=None, expand=True, padding=(0, 1), show_header=False)
        t.add_column(no_wrap=True); t.add_column(justify="right", no_wrap=True); t.add_column(ratio=1, no_wrap=True)
        if not rows:
            t.add_row(Text("loading…", style=DIM), "", "")
            return t
        if len(rows) > h:
            half = h // 2
            rows = rows[:half] + rows[-(h - half):]
        big = max(abs(q.pct) for q in rows) or 1
        barw = max(4, w - 22)
        for q in rows:
            n = max(1, round(abs(q.pct) / big * barw))
            t.add_row(Text(q.ticker, style=AMBER), Text(f"{q.pct:+.2f}%", style=colour(q.pct)),
                      Text("█" * n, style=colour(q.pct)))
        return t

    def pct_of(self, tag: str) -> float | None:
        alias = {"BTC": "BTCUSD", "ETH": "ETHUSD", "SOL": "SOLUSD", "XRP": "XRPUSD"}
        want = alias.get(tag, tag)
        for q in self.idx + self.stk + self.mac:
            if q.ticker == want:
                return q.pct
        return None

    def top_stories(self, w: int, h: int) -> Table:
        t = Table(box=None, expand=True, padding=(0, 1), show_header=False)
        t.add_column(justify="right", width=3, no_wrap=True)
        t.add_column(ratio=1, no_wrap=True, overflow="ellipsis")
        t.add_column(justify="right", no_wrap=True)
        picked, used = [], {}
        for s in self.stories:  # newest first, tagged, at most 3 per source
            if s.tags and used.get(s.source, 0) < 3:
                picked.append(s); used[s.source] = used.get(s.source, 0) + 1
            if len(picked) >= min(10, max(1, h)):
                break
        if not picked:
            t.add_row("", Text("loading news…" if "RSS" not in self.status else "no stories", style=DIM), "")
        for i, s in enumerate(picked, 1):
            t.add_row(Text(str(i), style=WHITE), Text(s.title, style=AMBER), Text(f"{s.time:%H:%M}", style=WHITE))
        return t

    def news_table(self, w: int, h: int) -> Table:
        t = Table(box=None, expand=True, padding=(0, 1), header_style=AMBER, show_edge=False)
        t.add_column("Time", no_wrap=True, width=6)
        t.add_column("Source", no_wrap=True, width=16, overflow="ellipsis")
        t.add_column("Headline", ratio=1, no_wrap=True, overflow="ellipsis")
        t.add_column("Market Impact", no_wrap=True, width=17)
        t.add_column("Related", no_wrap=True, width=22, overflow="ellipsis")
        # only stories a rule could tie to something on screen; the rest are not market news
        rows = [s for s in self.stories if s.tags and self.news_filter in ("all", s.category)]
        if not rows:
            t.add_row("", "", Text("loading news…" if "RSS" not in self.status else "no stories", style=DIM), "", "")
        today = now_utc().date()
        for s in rows[: max(1, h - 1)]:
            impact = Text("")
            if s.tags:
                p = self.pct_of(s.tags[0])
                impact = Text(f"[{s.tags[0]}" + (f" {p:+.2f}%]" if p is not None else "]"),
                              style=colour(p) if p is not None else DIM)
            when = f"{s.time:%H:%M}" if s.time.date() == today else f"{s.time:%d %b}"
            t.add_row(Text(when, style=WHITE), Text(s.source, style=AMBER), Text(s.title, style=AMBER),
                      impact, Text(" │ ".join(s.tags), style=AMBER))
        return t

    def draw_btc(self) -> None:
        df = self.candles
        note = self.query_one("#kronos", Static)
        if df is None or len(df) == 0:
            note.update(f"[{DIM}]loading candles…[/]")
            return
        plot = self.query_one("#btcplot", PlotextPlot)
        plt = plot.plt
        plt.clear_figure()
        one_day = self.range == "1D"
        if one_day:
            df = df.tail(HISTORY_SHOWN)
        closes = list(df["close"])
        n = len(closes)
        last = closes[-1]
        plt.plot(list(range(n)), closes, color=(240, 240, 240), marker="braille")
        stamps = list(df["timestamps"])
        text = f"[{DIM}]{self.kronos_note}[/]" if one_day else f"[{DIM}]forecast shown on 1D[/]"
        extra = 0
        if one_day and self.paths is not None:
            ts, arr, anchor = self.paths
            # paths start at the close of the candle they were computed from
            pos = [i for i, s in enumerate(stamps) if s == anchor]
            if pos:
                x0, y0 = pos[0], closes[pos[0]]
                steps = arr.shape[1]
                xs = [x0 + i for i in range(steps + 1)]
                for k in range(arr.shape[0]):
                    hue = k / arr.shape[0]
                    plt.plot(xs, [y0] + list(arr[k]), color=_rainbow(hue), marker="braille")
                med = [float(v) for v in __import__("numpy").median(arr, axis=0)]
                plt.plot(xs, [y0] + med, color=(255, 255, 255), marker="braille")
                extra = max(0, x0 + steps - (n - 1))
                end = med[-1]
                c = colour(end - y0)
                text = (f"[b]KRONOS[/b] [{DIM}]·[/] {arr.shape[0]} PATHS  "
                        f"med +{steps * 5 // 60}h{steps * 5 % 60:02d} [{c}]{end - y0:+,.0f} "
                        f"({(end - y0) / y0 * 100:+.2f}%)[/]  [{DIM}]from {anchor:%H:%M}[/]")
        plt.hline(last, color=A_RGB)
        ticks, labels, seen = [], [], set()
        for i, s in enumerate(stamps):
            if one_day:
                key, ok, lab = (s.day, s.hour), s.minute == 0 and s.hour % 2 == 0, f"{s:%H:%M}"
            elif self.range == "5D":
                key, ok, lab = s.day, s.hour == 0 and s.minute == 0, f"{s:%d %b}"
            elif self.range == "1M":
                key, ok, lab = s.day, s.hour == 0 and s.day % 5 == 0, f"{s:%d %b}"
            else:
                key, ok, lab = (s.year, s.month), s.day == 1, f"{s:%b %y}"
            if ok and key not in seen:
                seen.add(key); ticks.append(i); labels.append(lab)
        if extra:
            ticks.append(n - 1 + extra // 2); labels.append("NEXT")
        plt.xticks(ticks, labels)
        plt.xlim(0, n - 1 + extra)
        drawn = closes + ([float(v) for v in self.paths[1].ravel()] if extra else [])
        _style(plt, drawn)
        plot.refresh()
        note.update(text)

    # ---------------------------------------------------------------- input
    def on_chip_pressed(self, msg: Chip.Pressed) -> None:
        chip = msg.chip
        for c in self.query(f".{chip.group}"):
            c.set_class(c is chip, "on")
        if chip.group == "mapmode":
            self.map_mode = chip.value
            self.query_one("#v_map").refresh()
        elif chip.group == "range":
            self.range, self.candles = chip.value, None
            self.query_one("#kronos", Static).update(f"[{DIM}]loading {chip.value}…[/]")
            self.load_candles()
        elif chip.group == "newsfilter":
            self.news_filter = chip.value
            self.query_one("#v_news").refresh()

    def on_input_submitted(self, ev: Input.Submitted) -> None:
        raw = ev.value.strip().upper()
        ev.input.value = ""
        if not raw:
            return
        tok = raw.replace("<GO>", "").split()
        if tok[0] in ("QUIT", "EXIT"):
            self.exit()
        elif tok[0] == "HELP":
            self.notify("TICKER GP  → 2 years of daily candles with the 50 and 200 day averages.\n"
                        "Examples: NVDA GP · SPX GP · BTC GP · GC1 GP · EURUSD GP. Esc closes. QUIT exits.",
                        title="Commands", timeout=10)
        elif len(tok) >= 2 and tok[-1] == "GP" or len(tok) == 1:
            shown = tok[0]
            self.push_screen(ChartScreen(shown, feeds.ALIASES.get(shown, shown)))
        else:
            self.notify(f"Unknown command: {raw}. Try NVDA GP or HELP.", severity="warning")

    def action_focus_cmd(self) -> None:
        self.query_one("#cmd", Input).focus()


def _rainbow(h: float) -> tuple[int, int, int]:
    import colorsys
    r, g, b = colorsys.hsv_to_rgb(h, 0.75, 1.0)
    return int(r * 255), int(g * 255), int(b * 255)


if __name__ == "__main__":
    feeds.load_env()
    Terminal().run()
