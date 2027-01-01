// The flat parts of the page, kept short. One line about the fund is always on screen. Everything else opens
// with E and shows its answer first: the long tables and lists wait behind the D key.
// Every piece of server text goes in through textContent, never as HTML.
import * as D from "./boards.js";
import { sfx } from "./audio.js";
import * as Net from "./net.js";

const $ = id => document.getElementById(id);
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
const has = (o, k) => o != null && Object.prototype.hasOwnProperty.call(o, k);
let state = null, screenId = null, st = null, info = null, help = false, more = false, begun = false, voices = [];
const drawn = {};                               // what each panel last drew, so an unchanged panel is left alone

export const isOpen = () => !!(screenId || st || info || help);
export const stratOpen = () => !!st;
// `said` is what the risk officer and the idea lab have said while this page was open, newest first
export function setState(s, said) { state = s; voices = said || []; render(); }
const openBox = () => st ? $("strat") : screenId ? $("screen") : info ? $("info") : null;
function open(set) { screenId = st = info = null; help = more = false; set(); sfx.open(); render(); const b = openBox(); if (b) b.scrollTop = 0; }
export function openScreen(id) { open(() => { screenId = id; }); }
export function openInfo(kind, ri) { open(() => { info = { kind, ri }; }); }
export function openStrategy(ri) {
  const room = state && state.rooms[ri]; if (!room) return;
  const active = room.strategy && room.strategy.id;
  open(() => { st = { ri, sel: Math.max(0, choices(room).findIndex(c => c.id === active)), confirm: false, msg: "", bad: false, busy: false }; });
}
export function toggleHelp() { if (help) closeAll(); else open(() => { help = true; }); }
export function closeAll() { if (isOpen()) sfx.close(); screenId = st = info = null; help = false; render(); }
export function wheel(dy) { const box = openBox(); if (box) box.scrollTop += dy; }
$("scClose").onclick = closeAll; $("stClose").onclick = closeAll; $("inClose").onclick = closeAll;

function render() { if (begun) $("start").hidden = !help; if (!state) return; renderScreen(); renderStrategy(); renderInfo(); }
function toggleMore() { more = !more; sfx.pick(); render(); }
function moreLine(what) {                        // the one control every panel shares
  const k = el("div", "keysline"), b = el("button", "", more ? "D  less" : "D  more"); b.type = "button"; b.onclick = toggleMore;
  k.append(b); if (!more && what) k.append("  " + what); return k;
}

// ---- small helpers shared by the panels ----
const count = v => D.num(v) ? v.toLocaleString("en-US") : "n/a";
const bp = v => D.num(v) ? (v > 0 ? "+" : "") + v.toFixed(1) + " bp" : "n/a";
const r2 = v => D.num(v) ? v.toFixed(2) : "n/a";
const sign = v => D.num(v) && v !== 0 ? (v < 0 ? "down" : "up") : "";
const hex = (c, or = "#8a63d2") => /^#[0-9a-f]{6}$/i.test(c || "") ? c : or;
const clock = t => D.num(t) ? new Date(t * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "";
const heading = text => el("h3", "", text);
function table(rows) {                           // [label, value, class for the value]
  const tb = el("table");
  for (const [k, v, cls] of rows) { const tr = el("tr"), td = el("td"); td.append(el("span", cls || "", v)); tr.append(el("td", "", k), td); tb.append(tr); }
  return tb;
}
function tiles(pairs) { const d = el("div", "card3"); for (const [label, v, cls] of pairs) { const t = el("div"); t.append(el("b", cls || "", v), label); d.append(t); } return d; }
function numsLine(pairs) { const d = el("span", "nums"); pairs.forEach(([label, v, cls], i) => { if (i) d.append(" · "); d.append(label + " ", el("b", cls || "", v)); }); return d; }
function voiceLabel(f) {                         // "Risk officer · Tech", "Quant · Idea lab", "Skeptic · Idea lab, the checks"
  const title = D.str(f.title), who = D.str(f.who), room = D.str(f.room), parts = [title || who];
  if (title && who && !title.toLowerCase().includes(who.toLowerCase())) parts.unshift(who);
  if (room && !title.toLowerCase().includes(room.toLowerCase())) parts.push(room);
  return parts.join(" · ");
}
function saidNodes(lines, none) {
  if (!lines.length) return [el("div", "missing", none + " The server's feed only holds about a minute of talk, so this list starts when the page was opened.")];
  return lines.map(f => { const d = el("div", "said"); d.style.setProperty("--c", hex(f.color)); d.append(el("b", "", voiceLabel(f) + " "), el("small", "", clock(f.t) + " "), el("div", "", D.str(f.text))); return d; });
}
// One new line from the risk officer or the idea lab, shown for ten seconds: neither has a desk to walk up to.
export function voice(f) {
  const box = $("voices"), d = el("div", "voice"); d.style.setProperty("--c", hex(f.color));
  d.append(el("b", "", voiceLabel(f)), D.str(f.text));
  box.append(d); while (box.children.length > 2) box.firstChild.remove();
  setTimeout(() => d.remove(), 10000);
}

// ---- what is always on screen: the fund, and for a moment the room you walked into ----
export function hud(s) {
  const f = s.fund || {}, pnl = $("pnl");
  $("aum").textContent = D.usd(f.aum); pnl.textContent = D.usd(f.pnl, true); pnl.className = D.num(f.pnl) ? (f.pnl < 0 ? "down" : "up") : "";
  if (!demo) $("modeLine").textContent = s.claude ? "Claude is on. " : "Claude is off. ";
}
// On a website with no server the page plays a recording, and says so wherever it would otherwise pass for today's
// floor. The links that need the server go: the 2D view is hidden and the report opens the copy saved with the recording.
let demo = false;
export function mode(m, session) {
  demo = m === "demo"; if (!demo) return;
  const at = D.num(session.recordedAt) ? new Date(session.recordedAt * 1000) : null, day = at ? at.toLocaleDateString([], { day: "numeric", month: "short", year: "numeric" }) : "";
  const tag = $("recTag"); tag.hidden = false; tag.textContent = day ? `Recorded ${day}` : "Recorded";
  tag.title = `A recording of the real floor${at ? ", made " + at.toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : ""}. It plays for ${Math.round(session.seconds / 60)} minutes, then starts over.`;
  $("modeLine").textContent = `This is a recording of the floor${day ? " from " + day : ""}, not live. `;
  for (const e of document.querySelectorAll(".needs-server")) e.remove();
  for (const a of document.querySelectorAll('a[href="/report"]')) { if (session.report) { a.href = "demo/report.html"; a.title = "The fund's daily report as it was when this was recorded, in a new tab"; } else a.remove(); }
}
if (window.matchMedia && matchMedia("(hover: none) and (pointer: coarse)").matches) $("needKeys").hidden = false;
let whereTimer = 0, hintTimer = 0;
export function where(room, book, entered) {
  const w = $("where");
  if (!room) { w.replaceChildren(); return; }
  const pnl = book && book.pnl;
  w.style.setProperty("--c", hex(room.color, "#ffffff"));
  w.replaceChildren(el("b", "", D.str(room.name)), `${D.str(room.phase)} · `, el("span", D.num(pnl) ? (pnl < 0 ? "down" : "up") : "", D.usd(pnl, true)));
  if (entered) { w.classList.add("show"); clearTimeout(whereTimer); whereTimer = setTimeout(() => w.classList.remove("show"), 4000); }
}
export function prompt(who, keys, red, hot) {
  $("cross").className = hot ? "hot" : "";
  const p = $("prompt"); p.hidden = !who; if (!who) return;
  const w = $("pWho"); if (w.textContent !== who) w.textContent = who; w.className = red ? "red" : "";
  const k = $("pKeys"); if (k.textContent !== keys) k.textContent = keys;
}
export function banner(text, soft) { const b = $("banner"); b.hidden = !text; if (text && b.textContent !== text) b.textContent = text; b.className = soft ? "soft" : ""; }
export function hint(text, ms = 6000) {           // said once, then it gets out of the way
  const h = $("hint"); clearTimeout(hintTimer); h.hidden = !text; if (!text) return;
  h.textContent = text; if (ms) hintTimer = setTimeout(() => { h.hidden = true; }, ms);
}
export function perf(text) { const p = $("perf"); p.hidden = !text; if (text) p.textContent = text; }
export function sound(on, say) { if (say) hint(on ? "Sound on" : "Sound off", 1500); }
export function started(ok) { begun = ok; $("start").hidden = ok; if (ok) $("go").textContent = "Back to the floor"; }
export function status(text, bad) { const s = $("status"); s.textContent = text; s.className = bad ? "bad" : ""; }

// ---- one person's screen, with their scorecard under it ----
function findPerson(id) { for (const r of state.rooms) for (const p of r.people || []) if (p && p.id === id) return p; return null; }
function renderScreen() {
  const box = $("screen"), p = screenId && findPerson(screenId);
  box.hidden = !p; if (!p) { screenId = null; drawn.sc = null; return; }
  const key = JSON.stringify([p, more, state.strikes]); if (key === drawn.sc) return; drawn.sc = key;
  const sc = p.screen || {}, lines = Array.isArray(sc.lines) ? sc.lines : [], rows = Array.isArray(sc.rows) ? sc.rows : [];
  const L = more ? lines : lines.slice(0, 4), R = more ? rows : rows.slice(0, 5), cut = lines.length - L.length + rows.length - R.length;
  $("scTitle").textContent = D.str(sc.title || p.name) + (sc.ticker ? " · " + sc.ticker : "");
  $("scMeta").replaceChildren(`${D.str(p.activity)} · `, el("b", p.score < 0 ? "down" : "up", p.score_text || "n/a"), p.red ? " · underperforming" : "",
    p.shame ? ` · strike ${p.shame} of ${state.strikes}` : "", more && p.hires ? ` · hire no. ${p.hires + 1} at this desk` : "");
  const ch = $("scChart"), c = ch.getContext("2d"); c.clearRect(0, 0, ch.width, ch.height);
  ch.hidden = !D.spark(c, sc.chart, 10, 10, ch.width - 20, ch.height - 20, 2.5);
  $("scLines").replaceChildren(...L.map(l => el("li", "", D.str(l))));
  $("scRows").replaceChildren(...R.map(r => { const tr = el("tr"); tr.append(el("td", "", D.str(r && r[0])), el("td", "", D.str(r && r[1]))); return tr; }));
  if (!lines.length && !rows.length && ch.hidden) $("scLines").replaceChildren(el("li", "missing", "The server sent nothing for this screen."));
  $("scCard").replaceChildren(...cardNodes(p), moreLine(cut > 0 ? `${cut} more line${cut === 1 ? "" : "s"} of this screen, the full scorecard` : "the full scorecard"));
}
// The server sends no hit rate until five calls have been judged right or wrong. That is "too early", never 0%.
function hitText(c) {
  if (D.num(c.hit_pct)) return c.hit_pct.toFixed(1) + "%";
  const judged = D.num(c.right) && D.num(c.wrong) ? c.right + c.wrong : null;
  if (judged != null && judged >= 5) return "n/a";
  return judged == null ? "too early" : `too early: ${judged} of the 5 judged calls it needs`;
}
function cardNodes(p) {
  const c = p.card && typeof p.card === "object" ? p.card : null;
  if (!c) return [heading("Scorecard"), el("div", "missing", has(p, "card") ? "The server sent an empty scorecard for this person." : "The server sent no scorecard for this person. It may be running older code.")];
  const out = [heading("Scorecard" + (more && c.since ? ` · calls since ${D.str(c.since)}` : ""))];
  out.push(tiles([["right", count(c.right), c.right > 0 ? "up" : ""], ["wrong", count(c.wrong), c.wrong > 0 ? "down" : ""], ["waiting", count(c.pending)], ...(more ? [["passed", count(c.passes)]] : [])]));
  out.push(el("div", "", "Hit rate " + hitText(c)));
  if (!more) return out;
  out.push(table([["Total move in the direction of their calls", bp(c.bp), sign(c.bp)], ["The same against the room's other stocks", bp(c.edge_bp), sign(c.edge_bp)],
    ["Streak", !D.num(c.streak) ? "n/a" : c.streak > 0 ? `${c.streak} right in a row` : c.streak < 0 ? `${-c.streak} wrong in a row` : "none"]]));
  const last = (Array.isArray(c.last) ? c.last : []).filter(x => x && typeof x === "object");
  if (last.length) {
    out.push(heading("Last scored calls, newest first"));
    out.push(table(last.map(x => [`${D.str(x.as_of) || "?"} · ${D.str(x.ticker) || "?"} ${D.str(x.stance)}`.trim() + (x.scored_on ? ` · scored on ${D.str(x.scored_on)}` : ""),
      `${D.str(x.result) || "n/a"} · ${bp(x.bp)}`, x.result === "right" ? "up" : x.result === "wrong" ? "down" : ""])));
  } else out.push(el("div", "missing", (c.right > 0 || c.wrong > 0 || c.passes > 0 ? "The server sent no list of this person's scored calls." : "No call has been scored yet.") + (c.pending > 0 ? ` ${count(c.pending)} waiting for a later close.` : "")));
  return out;
}

// ---- the risk officer's panel for one room, and the idea lab's panel ----
function riskNodes(room, said) {
  if (!room) return [el("div", "missing", "The server sent no such room.")];
  const out = [], r = room.risk && typeof room.risk === "object" ? room.risk : null, book = state.fund && state.fund.rooms && state.fund.rooms[room.id];
  if (!r) out.push(el("div", "missing", has(room, "risk") ? "The risk officer has not reviewed this room yet. It reviews the targets on the room's first pass."
    : "The server sent no risk officer for this room. It may be running older code."));
  else {
    const [head, , means] = D.riskHead(r), now = el("div", "now"), flags = (Array.isArray(r.flags) ? r.flags : []).filter(Boolean);
    now.append(el("b", "big " + (r.refused === true ? "down" : head === "NO CUT" ? "up" : "warn"), head), el("div", "", means)); out.push(now);
    out.push(el("div", "lead", r.say ? D.str(r.say) : "The risk officer sent no sentence with this review."));
    if (flags.length) { out.push(heading(flags.length === 1 ? "Flag to read" : "Flags to read")); const ul = el("ul"); flags.forEach(f => ul.append(el("li", "", D.str(f)))); out.push(ul); }
    if (more) {
      out.push(heading("The numbers"), table([["Every target was multiplied by", r2(r.scale)], ["Forecast swing a year, as the strategy asked", D.fracPct(r.forecast_vol)],
        ["Forecast swing a year, after the risk officer", D.fracPct(r.forecast_vol_after)], ["Room value against its peak", D.fracPct(r.drawdown)], ["Decision close it reviewed", D.str(r.as_of) || "n/a"]]));
      const acts = (Array.isArray(r.actions) ? r.actions : []).filter(a => a && typeof a === "object");
      out.push(heading("What it did"));
      if (acts.length) { const ul = el("ul"); acts.forEach(a => ul.append(el("li", "", `${D.str(a.rule) || "rule"}: targets multiplied by ${r2(a.scale)}. ${D.str(a.detail)}`))); out.push(ul); }
      else out.push(el("div", "", r.refused === true ? "It refused the targets, so the room traded nothing." : "Nothing. No rule was triggered."));
    }
  }
  if (more) {
    if (book && book.costs && typeof book.costs === "object") {
      out.push(heading("What this room has paid so far"));
      out.push(table([["Trading costs", D.usd(book.costs.trading)], ["Short borrow", D.usd(book.costs.borrow)], ...(has(book, "peak") ? [["Room's highest value at a decision close", D.usd(book.peak)]] : [])]));
    }
    out.push(heading("What the risk officer said in this room"), ...saidNodes(said, "Nothing since this page was opened. It only speaks when it cuts the room or refuses its targets."));
  }
  out.push(moreLine("the numbers, what it did, costs, what it said"));
  return out;
}
const every = s => s >= 120 ? `${Math.round(s / 60)} minutes` : `${Math.round(s)} seconds`;
function ideaBox(name, badges, lines) {
  const d = el("div", "idea"), top = el("div"); top.append(el("span", "nm", name));
  for (const [text, cls] of badges) top.append(el("span", "badge " + cls, text));
  d.append(top, ...lines.filter(Boolean)); return d;
}
function labNodes(lab, said) {
  if (!lab || typeof lab !== "object") return [el("div", "missing", has(state, "lab") ? "The server sent an empty idea lab." : "The server sent no idea lab. It may be running older code.")];
  const out = [], now = el("div", "now");
  const recent = (Array.isArray(lab.recent) ? lab.recent : []).filter(x => x && typeof x === "object"), kept = (Array.isArray(lab.survivors) ? lab.survivors : []).filter(x => x && typeof x === "object");
  const sleeves = (Array.isArray(lab.incubator) ? lab.incubator : []).filter(x => x && typeof x === "object"), openSleeves = sleeves.filter(x => x.status === "open").length;
  now.append(el("b", "big", D.plural(lab.trials, "idea") + " tested"),
    el("div", "", `${Array.isArray(lab.survivors) ? D.plural(kept.length, "survivor") : "survivors: n/a"} · ${Array.isArray(lab.incubator) ? D.plural(openSleeves, "paper sleeve") + " open" : "sleeves: n/a"} · ${D.str(lab.status) || "status n/a"} · ${count(lab.trials_today)} of ${count(lab.daily_limit)} today`));
  out.push(now);
  if (lab.status === "off") out.push(el("div", "pending", "The idea lab is switched off on this server, so no new ideas are being tested."));
  if (lab.error) out.push(el("div", "msg bad", "The last test did not finish: " + D.str(lab.error)));
  if (more && D.num(lab.luck_bar)) out.push(el("div", "lead", `To count as more than luck, the next idea's Sharpe ratio must beat holding the same stocks equally by ${r2(lab.luck_bar)}.` + (D.num(lab.every_s) ? ` One idea every ${every(lab.every_s)}.` : "")));

  out.push(heading(more ? "Latest ideas, newest first" : "Latest ideas"));
  if (!recent.length) out.push(el("div", "missing", "No idea has been tested yet, or the server sent none."));
  for (const x of more ? recent : recent.slice(0, 3)) {
    const v = D.str(x.verdict);
    out.push(ideaBox(D.str(x.name || x.id) || "Unnamed idea", [[v || "no verdict", v === "survived" ? "" : v === "killed" ? "bad" : "dim"], ...(more && x.killed_by ? [["failed: " + D.str(x.killed_by), "dim"]] : [])], [
      more ? el("div", "by", [x.by ? "by " + D.str(x.by) : "", clock(x.tested_at)].filter(Boolean).join(" · ")) : null, more ? el("div", "", D.str(x.summary)) : null,
      el("div", "why", x.reason ? D.str(x.reason) : "The server sent no reason."),
      more ? numsLine([["Sharpe where it was fitted", r2(x.fit_sharpe)], ["holding the same stocks equally there", r2(x.equal_fit_sharpe)], ["Sharpe on the check years", r2(x.check_sharpe)], ["equal hold there", r2(x.equal_check_sharpe)]]) : null]));
  }
  if (more) {
    out.push(heading("Survivors"));
    if (!kept.length) out.push(el("div", "", Array.isArray(lab.survivors) ? "No idea has survived the checks so far." : "The server sent no list of survivors."));
    for (const x of kept) {
      const flags = [typeof x.beat_benchmark === "boolean" ? (x.beat_benchmark ? "Beat the benchmark" : "Lost to the benchmark") : "", typeof x.beat_equal === "boolean" ? (x.beat_equal ? "beat holding the same stocks equally" : "lost to holding the same stocks equally") : ""].filter(Boolean).join(", ");
      out.push(ideaBox(D.str(x.name || x.id) || "Unnamed idea", [["survived", ""], ...(x.sleeve ? [["sleeve " + D.str(x.sleeve), x.sleeve === "open" ? "lab" : "dim"]] : [["no sleeve", "dim"]])], [
        el("div", "by", [x.by ? "by " + D.str(x.by) : "", `${D.str(x.start) || "?"} to ${D.str(x.end) || "?"}`].filter(Boolean).join(" · ")), el("div", "", D.str(x.summary)),
        numsLine([["Return", D.pct(x.return_pct), sign(x.return_pct)], ["benchmark", D.pct(x.benchmark_pct), sign(x.benchmark_pct)], ["same stocks held equally", D.pct(x.equal_pct), sign(x.equal_pct)],
          ["worst drop", D.pct(x.max_drawdown_pct), sign(x.max_drawdown_pct)], ["Sharpe", r2(x.sharpe)]]), flags ? el("div", "why", flags + ".") : null]));
    }
    out.push(heading("Paper sleeves"));
    out.push(el("div", "note", lab.note ? D.str(lab.note) : "The server sent no note about the sleeves. A sleeve is paper money and is not part of the fund."));
    if (!sleeves.length) out.push(el("div", "", Array.isArray(lab.incubator) ? "No sleeve has been opened so far." : "The server sent no list of sleeves."));
    for (const x of sleeves) {
      const fair = D.num(x.fair_pct), line = fair ? x.fair_pct : x.equal_pct;
      out.push(ideaBox(D.str(x.name || x.id) || "Unnamed sleeve", [[D.str(x.status) || "n/a", x.status === "open" ? "lab" : "dim"], ...(x.behind === true ? [["behind", "bad"]] : x.behind === false ? [["not behind", ""]] : [])], [
        el("div", "by", [x.opened ? "opened " + D.str(x.opened) : "not started yet", x.marked ? "marked " + D.str(x.marked) : "", x.closed_on ? "closed " + D.str(x.closed_on) : ""].filter(Boolean).join(" · ")),
        numsLine([["Started with", D.usd(x.start)], ["now", D.usd(x.value)], ["return", D.pct(x.return_pct, 2), sign(x.return_pct)],
          [fair ? "same stocks held equally, same money in the market" : "same stocks held equally", D.pct(line, 2), sign(line)]]),
        numsLine([["Strikes", `${count(x.strikes)} of ${count(x.max_strikes)}`, x.strikes > 0 ? "down" : ""], ["market days so far", count(x.days)],
          ["days to the next check", x.days_to_next_check == null ? "none" : count(x.days_to_next_check)]]),
        ...(Array.isArray(x.checks) ? x.checks : []).filter(k => k && typeof k === "object").map(k => el("div", "why", `Check ${D.str(k.from) || "?"} to ${D.str(k.to) || "?"}: sleeve ${D.pct(k.sleeve_pct, 2)}, equal hold ${D.pct(k.equal_pct, 2)}${k.strike === true ? ". Strike." : k.strike === false ? ". No strike." : "."}`))]));
    }
    out.push(heading("What the lab said"), ...saidNodes(said, "Nothing since this page was opened. It speaks each time an idea goes off for testing and when the verdict comes back."));
  }
  out.push(moreLine("every idea with its numbers, survivors, paper sleeves, what the lab said"));
  return out;
}
function renderInfo() {
  const box = $("info"); box.hidden = !info; if (!info) { drawn.info = null; return; }
  const room = state.rooms[info.ri], book = room && state.fund && state.fund.rooms && state.fund.rooms[room.id], lab = info.kind === "lab";
  const said = lab ? voices.filter(f => f.who !== "Risk") : voices.filter(f => f.who === "Risk" && room && f.room === room.name);
  const key = JSON.stringify(lab ? [info, more, state.lab, said] : [info, more, room && [room.name, room.risk], book && [book.costs, book.peak], said]);
  if (key === drawn.info) return; drawn.info = key;
  $("inTitle").textContent = lab ? "Idea lab" : `Risk officer · ${D.str(room && room.name)}`;
  $("inBody").replaceChildren(...(lab ? labNodes(state.lab, said) : riskNodes(room, said)));
}

// ---- the strategy picker ----
const fresh = room => has(room, "next_strategy_from") ? { next_strategy_from: null } : {};      // a new pick gets a new date, not the pending one's
const choices = room => (Array.isArray(room.strategies) ? room.strategies : []).filter(c => c && c.id != null);
const nameOf = (room, id) => { const c = choices(room).find(x => x.id === id); return c && c.name ? c.name : D.str(id); };
// How the running strategy did, in one line, and whether it beat the two things it is measured against.
function leadNodes(room, bt) {
  if (!bt) return [el("div", "lead missing", room.backtest_status === "running" ? "The server is still computing this backtest." : room.backtest_status === "failed" ? "The server could not compute this backtest." : "The server has not sent a backtest for this strategy.")];
  const bn = D.str(bt.benchmark_name) || "benchmark", lead = el("div", "lead");
  lead.append(numsLine([[`Backtest ${D.str(bt.start) || "?"} to ${D.str(bt.end) || "?"}:`, D.pct(bt.return_pct), sign(bt.return_pct)],
    ...(has(bt, "no_risk_return_pct") ? [["without the risk officer", D.pct(bt.no_risk_return_pct), sign(bt.no_risk_return_pct)]] : []),
    [bn, D.pct(bt.benchmark_pct)], ...(has(bt, "equal_pct") ? [["same stocks held equally", D.pct(bt.equal_pct)]] : [])]));
  const v = el("div", "verdict");
  if (typeof bt.beat_benchmark === "boolean") v.append(el("span", bt.beat_benchmark ? "up" : "down", `${bt.beat_benchmark ? "Beat" : "Lost to"} ${bn}`));
  if (typeof bt.beat_equal === "boolean") v.append(v.childNodes.length ? " · " : "", el("span", bt.beat_equal ? "up" : "down", `${bt.beat_equal ? "beat" : "lost to"} holding the same stocks`));
  return v.childNodes.length ? [lead, v] : [lead];
}
function renderStrategy() {
  const box = $("strat"); box.hidden = !st; if (!st) { drawn.st = null; return; }
  const room = state.rooms[st.ri]; if (!room) { st = null; box.hidden = true; return; }
  const list = choices(room), cur = room.strategy && typeof room.strategy === "object" ? room.strategy : null, bt = room.backtest && typeof room.backtest === "object" ? room.backtest : null;
  st.sel = Math.max(0, Math.min(list.length - 1, st.sel));
  const key = JSON.stringify([more, room.name, cur, list, room.next_strategy, room.next_strategy_from, bt, room.backtest_status, st, state.backtests && state.backtests.assumptions, room.risk && room.risk.say, room.record]);
  if (key === drawn.st) return; drawn.st = key;
  $("stTitle").textContent = `Strategy · ${D.str(room.name)}`;
  const body = $("stBody"), out = [], now = el("div", "now");
  if (cur) { now.append("Running  ", el("b", "", D.str(cur.name || cur.id))); if (more) now.append(el("div", "", D.str(cur.summary))); }
  else now.append(el("span", "missing", "The server has not sent a strategy for this room." + (room.style ? ` Room style, as sent: ${room.style}.` : "")));
  out.push(now, ...leadNodes(room, bt));
  if (room.next_strategy) out.push(el("div", "pending", `Switching to ${nameOf(room, room.next_strategy)} ${D.switchWhen(room)}.`));
  if (st.msg) out.push(el("div", "msg" + (st.bad ? " bad" : ""), st.msg));

  out.push(heading(demo ? "What this room can run" : "Switch to"));
  if (!list.length) out.push(el("div", "missing", "The server did not send a list of strategies, so there is nothing to choose yet."));
  list.forEach((c, i) => {
    const b = el("button", "opt" + (i === st.sel ? " sel" : "")); b.type = "button";
    b.append(el("span", "nm", `${i + 1}  ${D.str(c.name || c.id)}`));
    if (c.lab === true) b.append(el("span", "badge lab", "lab idea"));
    if (cur && c.id === cur.id) b.append(el("span", "badge", "running"));
    if (c.id === room.next_strategy) b.append(el("span", "badge next", "next"));
    if (has(c, "return_pct") || has(c, "benchmark_pct") || has(c, "max_drawdown_pct"))
      b.append(numsLine(more ? [["backtest", D.pct(c.return_pct), sign(c.return_pct)], [(bt && bt.benchmark_name) || "benchmark", D.pct(c.benchmark_pct)], ["worst drop", D.pct(c.max_drawdown_pct)]] : [["backtest", D.pct(c.return_pct), sign(c.return_pct)]]));
    if (more) b.append(el("span", "sum", D.str(c.summary)));
    b.onclick = () => { st.sel = i; pick(); };
    out.push(b);
  });
  if (list.length && !demo) { const k = el("div", "keysline"); k.append(el("b", "", "↑ ↓"), " or a number  ·  ", el("b", "", "Enter"), " select  ·  ", el("b", "", "Esc"), " close"); out.push(k); }

  if (more) {
    out.push(heading("Rules of the running strategy"));
    const rules = cur && Array.isArray(cur.rules) ? cur.rules : [];
    if (rules.length) { const ol = el("ol"); rules.forEach(r => ol.append(el("li", "", D.str(r)))); out.push(ol); }
    else out.push(el("div", "missing", "The server sent no rules."));
    if (room.risk && room.risk.say) out.push(el("div", "", "Risk officer: " + D.str(room.risk.say)));
    if (bt) {
      out.push(heading(`Backtest of the running strategy, ${D.str(bt.start) || "?"} to ${D.str(bt.end) || "?"}`));
      const cv = el("canvas"); cv.id = "stChart"; cv.width = 1640; cv.height = 520; D.drawCurves(cv.getContext("2d"), bt, 0, 0, 1640, 520, 5); out.push(cv);
      const bn = D.str(bt.benchmark_name) || "Benchmark", en = D.str(bt.equal_name) || "Equal weight", eq = has(bt, "equal_pct") || has(bt, "equal_curve");
      const lg = el("div", "legend");
      for (const [color, label] of [["#ffd866", D.str(cur && cur.name) || "Strategy"], ["#9aa0b5", bn], ...(eq ? [["#8a7fd6", en]] : [])]) { const s = el("span"), i = el("i"); i.style.background = color; s.append(i, label); lg.append(s); }
      lg.append("All start at 100."); out.push(lg);
      const tb = el("table"), row = (...cells) => { const tr = el("tr"); cells.forEach((c, i) => { const td = el("td", "", c); if (i) td.style.textAlign = "right"; td.style.color = i ? "#fff" : ""; tr.append(td); }); tb.append(tr); };
      const two = (label, v) => { const tr = el("tr"), td = el("td", "", v); td.colSpan = eq ? 3 : 2; tr.append(el("td", "", label), td); tb.append(tr); };
      const cols = (label, a, b, e, f) => row(label, f(a), f(b), ...(eq ? [f(e)] : []));
      const solo = (label, v) => row(label, v, "", ...(eq ? [""] : []));          // a number only the strategy has
      row("", "Strategy", bn, ...(eq ? [en] : []));
      cols("Return over the period", bt.return_pct, bt.benchmark_pct, bt.equal_pct, D.pct);
      if (has(bt, "no_risk_return_pct")) solo("The same run without the risk officer", D.pct(bt.no_risk_return_pct));
      if (has(bt, "cagr_pct")) cols("Return per year", bt.cagr_pct, bt.benchmark_cagr_pct, null, D.pct);
      cols("Worst drop", bt.max_drawdown_pct, bt.benchmark_max_drawdown_pct, bt.equal_max_drawdown_pct, D.pct);
      if (has(bt, "no_risk_max_drawdown_pct")) solo("Worst drop without the risk officer", D.pct(bt.no_risk_max_drawdown_pct));
      cols("Sharpe", bt.sharpe, bt.benchmark_sharpe, bt.equal_sharpe, r2);
      if (has(bt, "no_risk_sharpe")) solo("Sharpe without the risk officer", r2(bt.no_risk_sharpe));
      two("Paper trades", D.num(bt.trades) ? bt.trades.toLocaleString("en-US") : "n/a");
      two("Cost per trade", D.num(bt.costs_bps) ? `${bt.costs_bps} bp of its value` : "n/a");
      if (has(bt, "borrow_pct")) two("Cost of a short, per year", D.num(bt.borrow_pct) ? bt.borrow_pct + "%" : "n/a");
      if (has(bt, "costs_paid_pct")) two("All costs paid, of starting money", D.num(bt.costs_paid_pct) ? bt.costs_paid_pct + "%" : "n/a");
      if (has(bt, "turnover_per_year")) two("Room value traded per year", D.num(bt.turnover_per_year) ? bt.turnover_per_year + " times" : "n/a");
      if (has(bt, "lagged_return_pct")) two("Return if every trade were a day late", D.pct(bt.lagged_return_pct));
      if (has(bt, "fully_backtested")) two("Fully backtested", bt.fully_backtested === true ? "yes" : bt.fully_backtested === false ? "no, see the note" : "n/a");
      if (bt.chosen_on && typeof bt.chosen_on === "object") two("Settings were chosen on", `${D.str(bt.chosen_on.start) || "?"} to ${D.str(bt.chosen_on.end) || "?"}`);
      out.push(tb, el("div", "note", bt.note ? D.str(bt.note) : "The server sent no note with this backtest."));
    }
    if (has(room, "record")) {                    // the room's live calls, kept apart for each strategy that made them
      const rec = room.record && typeof room.record === "object" ? Object.entries(room.record).filter(([, v]) => v && typeof v === "object") : [];
      out.push(heading("This room's live calls so far, by strategy"));
      if (!rec.length) out.push(el("div", "", "None yet. The room has not finished a pass."));
      else out.push(table(rec.map(([id, v]) => [nameOf(room, id), `${count(v.right)} right · ${count(v.wrong)} wrong · ${count(v.pending)} waiting · hit rate ${hitText(v)}`])));
    }
    const assume = state.backtests && Array.isArray(state.backtests.assumptions) ? state.backtests.assumptions : [];
    if (assume.length) { out.push(heading("Assumptions behind every backtest")); const ul = el("ul"); assume.forEach(a => ul.append(el("li", "", D.str(a)))); out.push(ul); }
  }
  out.push(moreLine("rules, the chart, every number, the caveats"));

  if (st.confirm) {
    const c = list[st.sel], bar = el("div", "confirm"), yes = el("button", "", st.busy ? "Sending…" : "Enter  confirm"), no = el("button", "no", "Backspace  back");
    yes.type = no.type = "button"; yes.onclick = submit; no.onclick = () => { st.confirm = false; render(); };
    bar.append(cur && c.id === cur.id ? `Cancel the pending switch and keep ${D.str(c.name || c.id)}?` : `Switch ${D.str(room.name)} to ${D.str(c.name || c.id)}? It starts ${D.switchWhen(fresh(room))}.`, yes, no);
    out.push(bar);
  }
  body.replaceChildren(...out);
  const sel = body.querySelector(st.confirm ? ".confirm" : ".opt.sel"); if (sel && st.moved) { sel.scrollIntoView({ block: "nearest" }); st.moved = false; }
}
function pick() {
  const room = state.rooms[st.ri], c = choices(room)[st.sel]; if (!c) return;
  if (demo) { st.msg = "A recording cannot switch strategies. Press D to compare their backtests."; st.bad = false; sfx.deny(); }
  else if (room.strategy && c.id === room.strategy.id && !room.next_strategy) { st.msg = `${D.str(c.name || c.id)} is already running in this room.`; st.bad = false; sfx.deny(); }
  else { st.confirm = true; st.msg = ""; st.moved = true; sfx.pick(); }
  render();
}
async function submit() {
  if (!st || st.busy) return;
  const mine = st, room = state.rooms[st.ri], c = choices(room)[st.sel]; if (!c) return;
  mine.busy = true; render();
  let msg, bad = true;
  try {
    const r = await Net.pickStrategy(room.id, c.id);
    let b = null; try { b = await r.json(); } catch (e) { /* not JSON */ }
    if (r.ok && b && b.ok) {
      bad = false;
      msg = b.next_strategy ? `Saved. ${D.str(room.name)} switches to ${nameOf(room, b.next_strategy)} ${D.switchWhen(fresh(room))}.`
        : b.strategy === c.id ? `Saved. ${D.str(c.name || c.id)} is the running strategy and nothing else is pending.` : "Saved.";
    } else if (r.status === 405 || (r.status === 404 && b && b.detail === "Not Found")) msg = "This server cannot change strategies yet. It is running older code. Nothing was changed.";
    else msg = "The server refused: " + (b && typeof b.detail === "string" ? b.detail : `HTTP ${r.status}`) + ". Nothing was changed.";
  } catch (e) { msg = "No answer from the server. Nothing was changed."; }
  mine.busy = false; mine.confirm = false; mine.msg = msg; mine.bad = bad; mine.moved = false;
  bad ? sfx.deny() : sfx.confirm();
  render(); if (st === mine) $("strat").scrollTop = 0;
}

// Keys while a panel or the keys card is open. Returns true when the key was used.
export function key(k) {
  if (help) { if (k === "h" || k === "e" || k === "enter" || k === " ") closeAll(); return true; }
  const box = openBox(); if (!box) return false;
  if (st && st.confirm) {
    if (k === "enter" || k === "y") submit();
    else if (k === "backspace" || k === "n") { st.confirm = false; render(); }
    return true;
  }
  if (k === "d") toggleMore();
  else if (k === "e") closeAll();
  else if (k === "pagedown") box.scrollTop += 320;
  else if (k === "pageup") box.scrollTop -= 320;
  else if (!st) {
    if (k === "arrowdown" || k === "s" || k === " ") box.scrollTop += 70; else if (k === "arrowup" || k === "w") box.scrollTop -= 70;
  } else {
    const n = choices(state.rooms[st.ri] || {}).length;
    if (k === "arrowdown" || k === "s") { if (n) { st.sel = (st.sel + 1) % n; st.moved = true; sfx.pick(); render(); } }
    else if (k === "arrowup" || k === "w") { if (n) { st.sel = (st.sel + n - 1) % n; st.moved = true; sfx.pick(); render(); } }
    else if (k >= "1" && k <= "9" && +k <= n) { st.sel = +k - 1; st.moved = true; pick(); }
    else if (k === "enter" || k === " ") pick();
  }
  return true;
}
