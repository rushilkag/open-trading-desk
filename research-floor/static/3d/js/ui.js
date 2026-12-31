// The flat parts of the page: the fund display, the prompt under the crosshair, a person's screen and the
// strategy picker. Every piece of server text goes in through textContent, never as HTML.
import * as D from "./boards.js";
import { sfx } from "./audio.js";

const $ = id => document.getElementById(id);
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
const has = (o, k) => o != null && Object.prototype.hasOwnProperty.call(o, k);
let state = null, screenId = null, st = null, stKey = null, eqKey = null;

export const isOpen = () => !!(screenId || st);
export const screenOpen = () => !!screenId;
export const stratOpen = () => !!st;
export function setState(s) { state = s; render(); }
export function openScreen(id) { st = null; screenId = id; sfx.open(); render(); }
export function openStrategy(ri) {
  const room = state && state.rooms[ri]; if (!room) return;
  const list = choices(room), active = room.strategy && room.strategy.id;
  screenId = null; st = { ri, sel: Math.max(0, list.findIndex(c => c.id === active)), confirm: false, msg: "", bad: false, busy: false };
  sfx.open(); render(); $("strat").scrollTop = 0;
}
export function closeAll() { if (isOpen()) sfx.close(); screenId = null; st = null; render(); }
export function wheel(dy) { const box = st ? $("strat") : screenId ? $("screen") : null; if (box) box.scrollTop += dy; }
$("scClose").onclick = closeAll; $("stClose").onclick = closeAll;

function render() { if (!state) return; renderScreen(); renderStrategy(); }

// ---- the fund display ----
export function hud(s) {
  const f = s.fund || {}, pnl = $("pnl");
  $("aum").textContent = D.usd(f.aum); pnl.textContent = D.usd(f.pnl, true); pnl.className = D.num(f.pnl) ? (f.pnl < 0 ? "down" : "up") : "";
  const mode = $("mode"); mode.textContent = s.claude ? "Claude on" : "rules desk"; mode.className = "tag" + (s.claude ? " on" : "");
  const hist = Array.isArray(f.history) ? f.history.map(h => h && h[1]).filter(D.num) : [], key = hist.length + ":" + hist[hist.length - 1];
  if (key !== eqKey) {
    eqKey = key; const c = $("eq"), g = c.getContext("2d"); g.clearRect(0, 0, c.width, c.height);
    D.spark(g, hist, 6, 7, c.width - 12, c.height - 14, 3, f.pnl < 0 ? D.DOWN : D.UP);      // nothing is drawn until there are two real points
  }
}
export function where(room, book) {
  const w = $("where");
  if (!room) { w.replaceChildren(); return; }
  const pnl = book && book.pnl;
  w.style.setProperty("--c", /^#[0-9a-f]{6}$/i.test(room.color || "") ? room.color : "#fff");
  w.replaceChildren(el("b", "", D.str(room.name)), ` · ${D.str(room.phase)} · room P&L `, el("span", D.num(pnl) ? (pnl < 0 ? "down" : "up") : "", D.usd(pnl, true)),
    room.strategy && room.strategy.name ? ` · ${room.strategy.name}` : "");
}
export function prompt(who, keys, red, hot) {
  $("cross").className = hot ? "hot" : "";
  const p = $("prompt"); p.hidden = !who; if (!who) return;
  const w = $("pWho"); if (w.textContent !== who) w.textContent = who; w.className = red ? "red" : "";
  const k = $("pKeys"); if (k.textContent !== keys) k.textContent = keys;
}
export function banner(text, soft) { const b = $("banner"); b.hidden = !text; if (text && b.textContent !== text) b.textContent = text; b.className = soft ? "soft" : ""; }
export function hint(text) { const h = $("hint"); h.hidden = !text; if (text && h.textContent !== text) h.textContent = text; }
export function perf(text) { const p = $("perf"); p.hidden = !text; if (text) p.textContent = text; }
export function sound(on) { $("snd").textContent = on ? "sound on" : "sound off"; }
export function started(ok) { $("start").hidden = ok; }
export function status(text, bad) { const s = $("status"); s.textContent = text; s.className = bad ? "bad" : ""; }

// ---- one person's screen, the same content as the 2D view ----
function findPerson(id) { for (const r of state.rooms) for (const p of r.people || []) if (p && p.id === id) return p; return null; }
function renderScreen() {
  const box = $("screen"), p = screenId && findPerson(screenId);
  box.hidden = !p; if (!p) { screenId = null; return; }
  const sc = p.screen || {}, lines = Array.isArray(sc.lines) ? sc.lines : [], rows = Array.isArray(sc.rows) ? sc.rows : [];
  $("scTitle").textContent = D.str(sc.title || p.name) + (sc.ticker ? " · " + sc.ticker : "");
  $("scMeta").replaceChildren(`${D.str(p.activity)} · score `, el("b", p.score < 0 ? "down" : "up", p.score_text || "n/a"), p.red ? " · underperforming" : "",
    p.shame ? ` · strike ${p.shame} of ${state.strikes}` : "", p.hires ? ` · hire no. ${p.hires + 1} at this desk` : "");
  const ch = $("scChart"), c = ch.getContext("2d"); c.clearRect(0, 0, ch.width, ch.height);
  ch.hidden = !D.spark(c, sc.chart, 10, 10, ch.width - 20, ch.height - 20, 2.5);
  $("scLines").replaceChildren(...lines.map(l => el("li", "", D.str(l))));
  $("scRows").replaceChildren(...rows.map(r => { const tr = el("tr"); tr.append(el("td", "", D.str(r && r[0])), el("td", "", D.str(r && r[1]))); return tr; }));
  if (!lines.length && !rows.length && ch.hidden) $("scLines").replaceChildren(el("li", "missing", "The server sent nothing for this screen."));
}

// ---- the strategy picker ----
const choices = room => (Array.isArray(room.strategies) ? room.strategies : []).filter(c => c && c.id != null);
const nameOf = (room, id) => { const c = choices(room).find(x => x.id === id); return c && c.name ? c.name : D.str(id); };
function nums(parent, pairs) {                 // "Return +4.8% · SPY +6.1%", each number coloured by its sign
  const d = el("span", "nums");
  pairs.forEach(([label, v], i) => { if (i) d.append(" · "); d.append(label + " ", el("b", D.num(v) ? (v < 0 ? "down" : "up") : "", D.pct(v))); });
  parent.append(d);
}
function renderStrategy() {
  const box = $("strat"); box.hidden = !st; if (!st) { stKey = null; return; }
  const room = state.rooms[st.ri]; if (!room) { st = null; box.hidden = true; return; }
  const list = choices(room), cur = room.strategy && typeof room.strategy === "object" ? room.strategy : null, bt = room.backtest && typeof room.backtest === "object" ? room.backtest : null;
  st.sel = Math.max(0, Math.min(list.length - 1, st.sel));
  const key = JSON.stringify([room.name, cur, list, room.next_strategy, bt, room.backtest_status, st, state.backtests && state.backtests.assumptions]);
  if (key === stKey) return; stKey = key;
  $("stTitle").textContent = `Strategy · ${D.str(room.name)} room`;
  const body = $("stBody"), out = [];
  const now = el("div", "now");
  if (cur) now.append("Running now: ", el("b", "", D.str(cur.name || cur.id)), el("div", "", D.str(cur.summary)));
  else now.append(el("span", "missing", "The server has not sent a strategy for this room." + (room.style ? ` Room style, as sent: ${room.style}.` : "")));
  out.push(now);
  if (room.next_strategy) out.push(el("div", "pending", `Switching to ${nameOf(room, room.next_strategy)} when this room starts its next pass.`));
  if (st.msg) out.push(el("div", "msg" + (st.bad ? " bad" : ""), st.msg));

  out.push(el("h3", "", "Choose a strategy"));
  if (!list.length) out.push(el("div", "missing", "The server did not send a list of strategies, so there is nothing to choose yet."));
  list.forEach((c, i) => {
    const b = el("button", "opt" + (i === st.sel ? " sel" : "")); b.type = "button";
    b.append(el("span", "nm", `${i + 1}. ${D.str(c.name || c.id)}`));
    if (cur && c.id === cur.id) b.append(el("span", "badge", "running"));
    if (c.id === room.next_strategy) b.append(el("span", "badge next", "next"));
    b.append(el("span", "sum", D.str(c.summary)));
    if (has(c, "return_pct") || has(c, "benchmark_pct") || has(c, "max_drawdown_pct"))
      nums(b, [["Backtest return", c.return_pct], [(bt && bt.benchmark_name) || "benchmark", c.benchmark_pct], ["worst drop", c.max_drawdown_pct]]);
    b.onclick = () => { st.sel = i; pick(); };
    out.push(b);
  });
  if (list.length) { const k = el("div", "keysline"); k.append(el("b", "", "↑ ↓"), " or a number: choose · ", el("b", "", "Enter"), ": select · ", el("b", "", "Esc"), ": close · mouse wheel scrolls"); out.push(k); }

  out.push(el("h3", "", "Rules of the running strategy"));
  const rules = cur && Array.isArray(cur.rules) ? cur.rules : [];
  if (rules.length) { const ol = el("ol"); rules.forEach(r => ol.append(el("li", "", D.str(r)))); out.push(ol); }
  else out.push(el("div", "missing", "The server sent no rules."));

  out.push(el("h3", "", bt ? `Backtest of the running strategy, ${D.str(bt.start) || "?"} to ${D.str(bt.end) || "?"}` : "Backtest"));
  if (bt) {
    const cv = el("canvas"); cv.id = "stChart"; cv.width = 1640; cv.height = 520; D.drawCurves(cv.getContext("2d"), bt, 0, 0, 1640, 520, 5); out.push(cv);
    const bn = D.str(bt.benchmark_name) || "Benchmark", en = D.str(bt.equal_name) || "Equal weight", eq = has(bt, "equal_pct") || has(bt, "equal_curve");
    const lg = el("div", "legend");
    for (const [color, label] of [["#ffd866", D.str(cur && cur.name) || "Strategy"], ["#9aa0b5", bn], ...(eq ? [["#8a7fd6", en]] : [])]) { const s = el("span"), i = el("i"); i.style.background = color; s.append(i, label); lg.append(s); }
    lg.append("All start at 100."); out.push(lg);
    const tb = el("table"), row = (...cells) => { const tr = el("tr"); cells.forEach((c, i) => { const td = el("td", "", c); if (i) td.style.textAlign = "right"; td.style.color = i ? "#fff" : ""; tr.append(td); }); tb.append(tr); };
    const two = (label, v) => { const tr = el("tr"), td = el("td", "", v); td.colSpan = eq ? 3 : 2; tr.append(el("td", "", label), td); tb.append(tr); };
    const cols = (label, a, b, e, f) => row(label, f(a), f(b), ...(eq ? [f(e)] : []));
    const r2 = v => D.num(v) ? v.toFixed(2) : "n/a";
    row("", "Strategy", bn, ...(eq ? [en] : []));
    cols("Return over the period", bt.return_pct, bt.benchmark_pct, bt.equal_pct, D.pct);
    if (has(bt, "cagr_pct")) cols("Return per year", bt.cagr_pct, bt.benchmark_cagr_pct, null, D.pct);
    cols("Worst drop", bt.max_drawdown_pct, bt.benchmark_max_drawdown_pct, bt.equal_max_drawdown_pct, D.pct);
    cols("Sharpe", bt.sharpe, bt.benchmark_sharpe, bt.equal_sharpe, r2);
    two("Paper trades", D.num(bt.trades) ? bt.trades.toLocaleString("en-US") : "n/a");
    two("Cost per trade", D.num(bt.costs_bps) ? `${bt.costs_bps} bp of its value` : "n/a");
    if (has(bt, "borrow_pct")) two("Cost of a short, per year", D.num(bt.borrow_pct) ? bt.borrow_pct + "%" : "n/a");
    if (has(bt, "costs_paid_pct")) two("All costs paid, of starting money", D.num(bt.costs_paid_pct) ? bt.costs_paid_pct + "%" : "n/a");
    if (has(bt, "turnover_per_year")) two("Room value traded per year", D.num(bt.turnover_per_year) ? bt.turnover_per_year + " times" : "n/a");
    if (has(bt, "lagged_return_pct")) two("Return if every trade were a day late", D.pct(bt.lagged_return_pct));
    if (typeof bt.beat_benchmark === "boolean") two(`Beat ${bn}`, bt.beat_benchmark ? "yes" : "no");
    if (typeof bt.beat_equal === "boolean") two("Beat holding the same stocks equally", bt.beat_equal ? "yes" : "no");
    if (has(bt, "fully_backtested")) two("Fully backtested", bt.fully_backtested === true ? "yes" : bt.fully_backtested === false ? "no, see the note" : "n/a");
    if (bt.chosen_on && typeof bt.chosen_on === "object") two("Settings were chosen on", `${D.str(bt.chosen_on.start) || "?"} to ${D.str(bt.chosen_on.end) || "?"}`);
    out.push(tb, el("div", "note", bt.note ? D.str(bt.note) : "The server sent no note with this backtest."));
  } else out.push(el("div", "missing", room.backtest_status === "running" ? "The server is still computing this backtest." : room.backtest_status === "failed" ? "The server could not compute this backtest." : "The server has not sent a backtest for this strategy."));
  const assume = state.backtests && Array.isArray(state.backtests.assumptions) ? state.backtests.assumptions : [];
  if (assume.length) { out.push(el("h3", "", "Assumptions behind every backtest")); const ul = el("ul"); assume.forEach(a => ul.append(el("li", "", D.str(a)))); out.push(ul); }

  if (st.confirm) {
    const c = list[st.sel], bar = el("div", "confirm"), yes = el("button", "", st.busy ? "Sending…" : "Enter: confirm"), no = el("button", "no", "Backspace: back");
    yes.type = no.type = "button"; yes.onclick = submit; no.onclick = () => { st.confirm = false; render(); };
    bar.append(cur && c.id === cur.id ? `Cancel the pending switch and keep ${D.str(c.name || c.id)}?` : `Switch the ${D.str(room.name)} room to ${D.str(c.name || c.id)}? It starts on the room's next pass.`, yes, no);
    out.push(bar);
  }
  body.replaceChildren(...out);
  const sel = body.querySelector(st.confirm ? ".confirm" : ".opt.sel"); if (sel && st.moved) { sel.scrollIntoView({ block: "nearest" }); st.moved = false; }
}
function pick() {
  const room = state.rooms[st.ri], c = choices(room)[st.sel]; if (!c) return;
  if (room.strategy && c.id === room.strategy.id && !room.next_strategy) { st.msg = `${D.str(c.name || c.id)} is already running in this room.`; st.bad = false; sfx.deny(); }
  else { st.confirm = true; st.msg = ""; st.moved = true; sfx.pick(); }
  render();
}
async function submit() {
  if (!st || st.busy) return;
  const mine = st, room = state.rooms[st.ri], c = choices(room)[st.sel]; if (!c) return;
  mine.busy = true; render();
  let msg, bad = true;
  try {
    const r = await fetch("/api/strategy", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ room: room.id, strategy: c.id }) });
    let b = null; try { b = await r.json(); } catch (e) { /* not JSON */ }
    if (r.ok && b && b.ok) {
      bad = false;
      msg = b.next_strategy ? `Saved. ${D.str(room.name)} switches to ${nameOf(room, b.next_strategy)} on its next pass.`
        : b.strategy === c.id ? `Saved. ${D.str(c.name || c.id)} is the running strategy and nothing else is pending.` : "Saved.";
    } else if (r.status === 405 || (r.status === 404 && b && b.detail === "Not Found")) msg = "This server cannot change strategies yet. It is running older code. Nothing was changed.";
    else msg = "The server refused: " + (b && typeof b.detail === "string" ? b.detail : `HTTP ${r.status}`) + ". Nothing was changed.";
  } catch (e) { msg = "No answer from the server. Nothing was changed."; }
  mine.busy = false; mine.confirm = false; mine.msg = msg; mine.bad = bad; mine.moved = false;
  bad ? sfx.deny() : sfx.confirm();
  render(); if (st === mine) $("strat").scrollTop = 0;
}
// Keys while the picker is open. Returns true when the key was used.
export function key(k) {
  if (!st) return false;
  const n = choices(state.rooms[st.ri] || {}).length;
  if (st.confirm) {
    if (k === "enter" || k === "y") submit();
    else if (k === "backspace" || k === "n") { st.confirm = false; render(); }
    return true;
  }
  if (k === "arrowdown" || k === "s") { if (n) { st.sel = (st.sel + 1) % n; st.moved = true; sfx.pick(); } }
  else if (k === "arrowup" || k === "w") { if (n) { st.sel = (st.sel + n - 1) % n; st.moved = true; sfx.pick(); } }
  else if (k >= "1" && k <= "9" && +k <= n) { st.sel = +k - 1; st.moved = true; pick(); return true; }
  else if (k === "enter" || k === " ") { pick(); return true; }
  else if (k === "pagedown") $("strat").scrollTop += 320;
  else if (k === "pageup") $("strat").scrollTop -= 320;
  else if (k === "e") { closeAll(); return true; }
  render(); return true;
}
