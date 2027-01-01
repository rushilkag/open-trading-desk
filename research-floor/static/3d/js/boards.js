// Everything that is drawn onto a 2D canvas and then shown in the room: monitors, whiteboards, the pit
// display, the strategy board, the wall ticker, name tags and speech bubbles.
// Server text only ever reaches the page through fillText here, so it is always plain text.
// No number is made up: a value the server did not send is drawn as "n/a" or left out and said so.
import { RW, WALL, FRONT, LIGHTS, PIT_RECT } from "./layout.js";

export const FONT = (s, b) => `${b ? "bold " : ""}${s}px ui-monospace, "SF Mono", Menlo, Consolas, monospace`;
export const STANCE = { LONG: "#4cd08a", SHORT: "#ff6b6b", WATCH: "#d9b44a" };
export const UP = "#4cd08a", DOWN = "#ff6b6b";
const INK = "#1a1c26", DIM = "#6d738a";

export const num = v => typeof v === "number" && Number.isFinite(v);
export const usd = (x, sign, digits = 2) => !num(x) ? "n/a" : (x < 0 ? "-" : sign ? "+" : "") + "$" + Math.abs(x).toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
export const pct = (x, digits = 1) => !num(x) ? "n/a" : (x > 0 ? "+" : "") + x.toFixed(digits) + "%";
export const str = v => v == null ? "" : String(v);

export function clip(c, text, max) {
  text = str(text);
  if (c.measureText(text).width <= max) return text;
  while (text.length > 1 && c.measureText(text + "…").width > max) text = text.slice(0, -1);
  return text + "…";
}
export function wrap(c, text, max, maxLines = 99) {
  const out = []; let line = "";
  for (const w of str(text).split(/\s+/).filter(Boolean)) {
    const t = line ? line + " " + w : w;
    if (c.measureText(t).width > max && line) { out.push(line); line = w; } else line = t;
  }
  if (line) out.push(line);
  if (out.length > maxLines) { out.length = maxLines; out[maxLines - 1] = clip(c, out[maxLines - 1] + " …", max); }
  return out.map(l => clip(c, l, max));
}
// A line through the values. Returns false, and draws nothing, when there are fewer than two real numbers.
export function spark(c, vals, x, y, w, h, lw, color, lo, hi) {
  const v = (Array.isArray(vals) ? vals : []).filter(num);
  if (v.length < 2) return false;
  if (lo == null) lo = Math.min(...v);
  if (hi == null) hi = Math.max(...v);
  c.beginPath();
  v.forEach((val, i) => { const px = x + i * (w / (v.length - 1)), py = y + h - (val - lo) / (hi - lo || 1) * h; i ? c.lineTo(px, py) : c.moveTo(px, py); });
  c.strokeStyle = color || (v[v.length - 1] >= v[0] ? "#1f9d62" : "#d64545"); c.lineWidth = lw; c.lineJoin = "round"; c.lineCap = "round"; c.stroke();
  return true;
}
const fill = (c, x, y, w, h, color) => { c.fillStyle = color; c.fillRect(x, y, w, h); };
const text = (c, t, x, y, color, font, align) => { if (font) c.font = font; c.fillStyle = color; c.textAlign = align || "left"; c.fillText(str(t), x, y); };
// the same, cut to `max` pixels wide. The font is set first, so the cut is measured in the font that is drawn.
const ctext = (c, t, max, x, y, color, font, align) => { if (font) c.font = font; text(c, clip(c, t, max), x, y, color, null, align); };

// ---- a desk monitor: what the person's screen shows right now ----
export function drawMonitor(c, W, H, p) {
  const sc = (p && p.screen) || {}, rows = Array.isArray(sc.rows) ? sc.rows : [], lines = Array.isArray(sc.lines) ? sc.lines : [];
  fill(c, 0, 0, W, H, "#08100d"); fill(c, 0, 0, W, 34, "#17362a");
  c.textBaseline = "alphabetic";
  ctext(c, sc.title || (p && p.name) || "", W - 20, 10, 24, "#d6ffe6", FONT(19, 1));
  let y = 46;
  const hasChart = spark(c, sc.chart, 12, 50, W - 24, 84, 3);
  if (hasChart) {
    c.strokeStyle = "#17362a"; c.lineWidth = 2; c.strokeRect(6, 42, W - 12, 100);
    if (sc.ticker) { c.font = FONT(30, 1); const tw = c.measureText(sc.ticker).width; fill(c, 8, 44, tw + 14, 36, "rgba(8,16,13,.85)"); text(c, sc.ticker, 14, 72, "#ffffff"); }
    y = 150;
  } else if (sc.ticker) { text(c, sc.ticker, 12, 74, "#ffffff", FONT(30, 1)); y = 86; }
  c.font = FONT(17);
  if (rows.length) {
    for (const r of rows) {
      if (y + 22 > H) break;
      const a = str(r && r[0]), b = str(r && r[1]);
      c.font = FONT(17); const bw = Math.min(c.measureText(b).width, W * .6);
      ctext(c, b, W * .6, W - 10, y + 17, "#ffffff", null, "right");
      ctext(c, a, W - bw - 30, 10, y + 17, "#8fe0b4", null, "left");
      fill(c, 10, y + 22, W - 20, 1, "#17362a"); y += 24;
    }
  } else {
    for (const l of lines) for (const part of wrap(c, l, W - 24, 3)) { if (y + 22 > H) break; text(c, part, 12, y + 17, "#b9f5d0"); y += 22; }
    if (!lines.length && !hasChart) text(c, "No screen data.", 12, y + 17, DIM);
  }
}

// ---- a trader's second monitor: the room's six price lines, coloured by the room's call ----
export function drawTapeGrid(c, W, H, room) {
  fill(c, 0, 0, W, H, "#0b0c12"); fill(c, 0, 0, W, 30, "#1d2133"); c.textBaseline = "alphabetic";
  ctext(c, `${str(room.name)} tape · last 40 closes`, W - 16, 8, 21, "#c9cde0", FONT(16, 1));
  const tk = Array.isArray(room.tickers) ? room.tickers.slice(0, 6) : [], cw = W / 3, ch = (H - 30) / 2;
  tk.forEach((t, i) => {
    const x = (i % 3) * cw, y = 30 + Math.floor(i / 3) * ch, th = room.theses && room.theses[t], sp = room.sparks && room.sparks[t];
    c.strokeStyle = "#262a3a"; c.lineWidth = 1; c.strokeRect(x + .5, y + .5, cw - 1, ch - 1);
    text(c, t, x + 8, y + 22, th ? STANCE[th.stance] || "#fff" : "#9aa0b5", FONT(18, 1));
    if (!spark(c, sp, x + 8, y + 32, cw - 16, ch - 44, 2.5, th ? STANCE[th.stance] : "#6d738a")) text(c, "no prices", x + 8, y + 54, DIM, FONT(13));
  });
  if (!tk.length) text(c, "No tickers from the server.", 10, 60, DIM, FONT(15));
}

// ---- the whiteboard: the name on the table (or the strongest call), the closes it was judged on, the call ----
export function boardPick(room) {
  const theses = room.theses || {};
  const best = Object.values(theses).filter(x => x && x.stance !== "WATCH").sort((a, b) => Math.abs(b.score || 0) - Math.abs(a.score || 0))[0];
  const t = room.current || (best && best.ticker) || null;
  return { t, th: t ? theses[t] : null, sp: t && room.sparks ? room.sparks[t] : null, live: !!room.current };
}
export function drawWhiteboard(c, W, H, room) {
  const { t, th, sp, live } = boardPick(room);
  fill(c, 0, 0, W, H, "#f4f2e8"); c.textBaseline = "alphabetic";
  text(c, live ? "ON THE TABLE" : t ? "STRONGEST CALL" : "NO CALLS YET", 36, 52, DIM, FONT(26, 1));
  text(c, t || "—", 32, 164, INK, FONT(118, 1));
  if (th && th.stance) {
    c.font = FONT(44, 1); const w = c.measureText(th.stance).width + 36;
    fill(c, 36, 190, w, 60, STANCE[th.stance] || "#c9cde0"); text(c, th.stance, 54, 235, "#10121a");
    if (num(th.conviction)) text(c, `conviction ${th.conviction}/5`, 36 + w + 18, 232, INK, FONT(28, 1));
  } else if (t) text(c, "no call yet", 36, 232, DIM, FONT(28));
  if (th && th.name) ctext(c, th.name, 400, 36, 286, DIM, FONT(24));
  const cx = 470, cw = W - cx - 40;
  if (spark(c, sp, cx, 40, cw, 190, 7)) {
    text(c, `${sp.filter(num).length} closes` + (th && th.as_of ? ` to ${th.as_of}` : ""), cx + cw, 262, DIM, FONT(22), "right");
    const v = sp.filter(num); text(c, v[v.length - 1].toFixed(2), cx, 262, INK, FONT(24, 1));
  } else text(c, t ? "No price line for this name yet." : "Research has not started.", cx, 140, DIM, FONT(26));
  c.font = FONT(25);
  let y = 318;
  if (th && th.headline) for (const l of wrap(c, th.headline, W - 72, 1)) { text(c, l, 36, y, "#23408f", FONT(25, 1)); y += 34; }
  if (th && th.wrong_if) for (const l of wrap(c, "Wrong if: " + th.wrong_if, W - 72, 1)) { text(c, l, 36, y, "#a4322c", FONT(25)); y += 34; }
}

// ---- the room sign on the back wall: name, what the room is doing, room P&L ----
export function drawSign(c, W, H, room, book) {
  fill(c, 0, 0, W, H, "#0e1018"); fill(c, 6, 6, W - 12, 112, room.color || "#6d738a"); fill(c, 6, 6, W - 12, 16, "rgba(255,255,255,.25)");
  c.textBaseline = "alphabetic"; c.font = FONT(84, 1);
  ctext(c, str(room.name).toUpperCase(), W - 40, W / 2, 96, "#10121a", null, "center");
  ctext(c, room.phase || "", W * .6, 18, 166, "#c9cde0", FONT(30));
  const pnl = book && book.pnl;
  text(c, num(pnl) ? usd(pnl, true, 0) : "P&L n/a", W - 18, 170, num(pnl) ? (pnl < 0 ? DOWN : UP) : DIM, FONT(44, 1), "right");
}

// ---- the display hanging over the pit: each stock with the room's call and target, and the latest fills ----
export function drawPit(c, W, H, room, fills) {
  fill(c, 0, 0, W, H, "#0b0c12"); c.textBaseline = "alphabetic";
  text(c, "TRADING PIT", 14, 34, "#ffd866", FONT(28, 1));
  ctext(c, `${str(room.name)} · ${room.phase || ""}`, W - 250, W - 14, 34, "#c9cde0", FONT(24), "right");
  const tk = Array.isArray(room.tickers) ? room.tickers.slice(0, 6) : [], cw = (W - 28 - 10 * (Math.max(1, tk.length) - 1)) / Math.max(1, tk.length);
  tk.forEach((t, i) => {
    const x = 14 + i * (cw + 10), th = room.theses && room.theses[t], w = room.targets && room.targets[t];
    fill(c, x, 46, cw, 74, t === room.current ? "#ffd866" : "#10121a"); fill(c, x + 4, 50, cw - 8, 66, th ? STANCE[th.stance] || "#3a4060" : "#3a4060");
    text(c, t, x + cw / 2, 82, th ? "#10121a" : "#9aa0b5", FONT(30, 1), "center");
    text(c, num(w) ? (w * 100 > 0 ? "+" : "") + (w * 100).toFixed(1) + "%" : th ? str(th.stance).toLowerCase() : "no call", x + cw / 2, 108, th ? "#10121a" : "#9aa0b5", FONT(19, 1), "center");
  });
  if (!tk.length) text(c, "No tickers from the server.", 14, 90, DIM, FONT(22));
  const mine = fills.slice(-2).reverse();
  if (!mine.length) text(c, "No paper fills from this room yet.", 14, 156, DIM, FONT(22));
  mine.forEach((f, i) => ctext(c, `${f.who || "desk"} ${str(f.side)} ${num(f.qty) ? Math.abs(f.qty).toLocaleString("en-US") : "?"} ${str(f.ticker)} @ ${num(f.price) ? f.price.toFixed(2) : "n/a"}`, W - 28, 14, 154 + i * 30, f.qty > 0 ? UP : "#ff8a8a", FONT(23)));
}

// ---- the strategy board ----
export const curveVals = cv => (Array.isArray(cv) ? cv : []).map(p => Array.isArray(p) ? p[1] : null).filter(num);
export function drawCurves(c, bt, x, y, w, h, lw) {
  const a = curveVals(bt.curve), b = curveVals(bt.benchmark_curve), e = curveVals(bt.equal_curve), all = [...a, ...b, ...e, 100];
  fill(c, x, y, w, h, "#08100d"); c.strokeStyle = "#17362a"; c.lineWidth = 2; c.strokeRect(x, y, w, h);
  const fs = Math.max(12, Math.round(h / 15));
  if (a.length < 2 && b.length < 2) { text(c, "The server sent no curve to draw.", x + w / 2, y + h / 2, DIM, FONT(fs), "center"); return; }
  // one line can end ten times higher than another, so a wide range is drawn on a log scale and says so
  const min = Math.min(...all), max = Math.max(...all), log = min > 0 && max / min > 4, f = v => log ? Math.log(v) : v;
  const lo = f(min), hi = f(max), pad = 10, iy = y + pad, ih = h - 2 * pad, right = fs * 3.4, iw = w - 2 * pad - right;
  const py = v => iy + ih - (f(v) - lo) / (hi - lo || 1) * ih, base = py(100);
  c.setLineDash([8, 8]); c.strokeStyle = "#3a5a4a"; c.lineWidth = 2; c.beginPath(); c.moveTo(x + 4, base); c.lineTo(x + w - 4, base); c.stroke(); c.setLineDash([]);
  text(c, "100", x + 8, base - 6, "#5f8f78", FONT(fs));
  if (log) text(c, "log scale", x + 8, y + fs + 6, "#5f8f78", FONT(fs));
  const ends = [];
  for (const [vals, color, k] of [[e, "#8a7fd6", .8], [b, "#9aa0b5", 1], [a, "#ffd866", 1.25]]) {
    if (spark(c, vals.map(f), x + pad, iy, iw, ih, lw * k, color, lo, hi)) ends.push([py(vals[vals.length - 1]), vals[vals.length - 1], color]);
  }
  let last = -99;                                        // where each line ended, as the server sent it (100 = start)
  for (const [ey, v, color] of ends.sort((p, q) => p[0] - q[0])) {
    const ty = Math.max(y + fs, Math.max(last + fs, ey + fs * .35)); last = ty;
    text(c, v.toFixed(0), x + w - 8, Math.min(y + h - 4, ty), color, FONT(fs, 1), "right");
  }
}
export function drawStrategy(c, W, H, room) {
  const st = room.strategy, bt = room.backtest, list = Array.isArray(room.strategies) ? room.strategies : [];
  fill(c, 0, 0, W, H, "#0c1512"); fill(c, 0, 0, W, 64, room.color || "#2c3148"); c.textBaseline = "alphabetic";
  ctext(c, `STRATEGY BOARD · ${str(room.name).toUpperCase()}`, W * .6, 24, 45, "#10121a", FONT(36, 1));
  text(c, "PAPER ONLY", W - 24, 45, "#10121a", FONT(30, 1), "right");
  // left: the strategy and its rules
  const lx = 28, lw = 700; let y = 126;
  if (st && typeof st === "object") {
    ctext(c, st.name || st.id || "Unnamed strategy", lw, lx, y, "#ffffff", FONT(50, 1)); y += 40;
    c.font = FONT(23); for (const l of wrap(c, st.summary, lw, 3)) { text(c, l, lx, y, "#b9f5d0"); y += 29; }
    y += 12; text(c, "RULES", lx, y, "#6fae8b", FONT(20, 1)); y += 30;
    const rules = Array.isArray(st.rules) ? st.rules : [];
    if (!rules.length) { text(c, "The server sent no rules for this strategy.", lx, y, DIM, FONT(21)); y += 28; }
    c.font = FONT(21);
    for (let i = 0; i < rules.length; i++) {
      const ls = wrap(c, rules[i], lw - 34, 3);
      if (y + (ls.length - 1) * 26 > H - 74) { text(c, `+ ${rules.length - i} more: press E`, lx, y, "#ffd866", FONT(20)); y += 26; break; }
      text(c, `${i + 1}.`, lx, y, "#ffd866", FONT(21, 1)); c.font = FONT(21);
      for (const l of ls) { text(c, l, lx + 34, y, "#e8f7ee"); y += 26; }
      y += 5;
    }
  } else {
    text(c, "No strategy data", lx, y, "#ffffff", FONT(50, 1)); y += 44;
    c.font = FONT(25);
    for (const l of wrap(c, "The server has not sent a strategy for this room. Nothing is shown here until it does.", lw, 4)) { text(c, l, lx, y, "#b9f5d0"); y += 32; }
    if (room.style) { y += 12; text(c, `Room style, as sent by the server: ${room.style}`, lx, y, "#e8f7ee", FONT(24)); }
  }
  // right: the backtest of the active strategy against the benchmark
  const rx = 770, rw = W - rx - 28;
  text(c, "BACKTEST", rx, 104, "#6fae8b", FONT(22, 1));
  if (bt && typeof bt === "object") {
    text(c, `${str(bt.start) || "?"} to ${str(bt.end) || "?"}`, rx + rw, 104, "#c9cde0", FONT(22), "right");
    drawCurves(c, bt, rx, 116, rw, 250, 5);
    const bn = str(bt.benchmark_name) || "Benchmark", hasEq = curveVals(bt.equal_curve).length > 1, en = str(bt.equal_name) || "Equal weight";
    fill(c, rx, 384, 26, 6, "#ffd866"); text(c, "Strategy", rx + 34, 394, "#ffd866", FONT(21, 1));
    fill(c, rx + 160, 384, 26, 6, "#9aa0b5"); ctext(c, bn, 130, rx + 194, 394, "#c9cde0", FONT(21, 1));
    if (hasEq) { fill(c, rx + 340, 384, 26, 6, "#8a7fd6"); ctext(c, en, rw - 380, rx + 374, 394, "#b3abf0", FONT(21, 1)); }
    // a server with a risk officer also sends the same run without it: the two returns sit side by side
    const noRisk = Object.prototype.hasOwnProperty.call(bt, "no_risk_return_pct");
    const cells = [["Return", pct(bt.return_pct), bt.return_pct], ...(noRisk ? [["No risk officer", pct(bt.no_risk_return_pct), bt.no_risk_return_pct]] : []),
      [bn, pct(bt.benchmark_pct), bt.benchmark_pct], [en, pct(bt.equal_pct), bt.equal_pct], ["Worst drop", pct(bt.max_drawdown_pct), bt.max_drawdown_pct],
      ["Per year", pct(bt.cagr_pct), bt.cagr_pct], ["Sharpe", num(bt.sharpe) ? bt.sharpe.toFixed(2) : "n/a", bt.sharpe], ["Trades", num(bt.trades) ? bt.trades.toLocaleString("en-US") : "n/a", null],
      ...(noRisk ? [] : [["Cost per trade", num(bt.costs_bps) ? bt.costs_bps + " bp" : "n/a", null]])];
    cells.forEach(([k, v, sign], i) => {
      const x = rx + (i % 4) * (rw / 4), yy = 434 + Math.floor(i / 4) * 56;
      ctext(c, k, rw / 4 - 10, x, yy, "#6fae8b", FONT(18)); text(c, v, x, yy + 28, num(sign) ? (sign < 0 ? DOWN : UP) : "#ffffff", FONT(28, 1));
    });
    // the verdict, straight from the server's own flags, so a strategy that lost says so on the wall
    const verdict = [typeof bt.beat_benchmark === "boolean" ? [bt.beat_benchmark, `${bt.beat_benchmark ? "Beat" : "Lost to"} ${bn}`] : null,
      typeof bt.beat_equal === "boolean" ? [bt.beat_equal, `${bt.beat_equal ? "beat" : "lost to"} holding the same stocks`] : null].filter(Boolean);
    let vx = rx; c.font = FONT(20, 1);
    verdict.forEach(([won, words], i) => { const t = (i ? "· " : "") + words; text(c, t, vx, 551, won ? UP : DOWN, FONT(20, 1)); vx += c.measureText(t + " ").width; });
    if (!verdict.length) ctext(c, bt.note ? "Note: " + bt.note : "The server sent no note with this backtest.", rw, rx, 551, "#c9b46a", FONT(18));
    if (bt.note) text(c, "Press E for the full note and the assumptions", rx, 574, "#c9b46a", FONT(17, 1));
  } else {
    const status = { running: ["Backtest running", "The server is still computing it. It appears here when it is ready."], failed: ["Backtest failed", "The server could not compute results for this strategy."] }[room.backtest_status]
      || ["No backtest yet", "The server has not sent results for this strategy."];
    fill(c, rx, 116, rw, 250, "#08100d"); c.strokeStyle = "#17362a"; c.lineWidth = 2; c.strokeRect(rx, 116, rw, 250);
    text(c, status[0], rx + rw / 2, 232, "#ffffff", FONT(38, 1), "center");
    ctext(c, status[1], rw - 20, rx + rw / 2, 270, DIM, FONT(19), "center");
  }
  // footer: a pending switch, and how to change
  fill(c, 0, H - 58, W, 58, "#17362a");
  const next = room.next_strategy, nx = next && (list.find(s => s && s.id === next) || {}).name;
  if (next) ctext(c, `Next: ${nx || next}, ${switchWhen(room, true)}`, W * .66, 24, H - 20, "#ffd866", FONT(24, 1));
  else text(c, list.length ? `${list.length} strategies to choose from` : "The server has not sent a list of strategies", 24, H - 20, "#b9f5d0", FONT(24));
  text(c, "Press E: details and change", W - 24, H - 20, "#ffffff", FONT(26, 1), "right");
}
// When a picked strategy starts, in the server's own terms. A server that dates the pick (next_strategy_from)
// starts it with the first decision on that close or a later one; an older server starts it on the next pass.
export function switchWhen(room, short) {
  if (!room || !Object.prototype.hasOwnProperty.call(room, "next_strategy_from")) return short ? "on a later pass" : "on one of this room's later passes";
  const from = str(room.next_strategy_from);
  if (short) return "after the next market day's prices";
  return `after the next market day's prices arrive, not on the next pass${from ? ` (its first decision is on the ${from} close or a later one)` : ""}`;
}

// ---- the risk officer's board, one per room ----
export const fracPct = (v, digits = 1) => !num(v) ? "n/a" : (v * 100).toFixed(digits) + "%";
export function riskHead(risk) {                 // the one thing to read from across the room: [words, colour, what it means]
  if (risk.refused === true) return ["REFUSED", DOWN, "The targets could not be used. The room traded nothing."];
  if (num(risk.scale) && risk.scale < 1) return [`CUT TO ${(risk.scale * 100).toFixed(0)}%`, "#ffb04d", "of what the strategy asked for"];
  if (risk.cut === true) return ["CUT", "#ffb04d", "The server did not say by how much."];
  if (num(risk.scale)) return ["NO CUT", UP, "The strategy's targets went through as asked."];
  return ["n/a", DIM, "The server sent no scale for this review."];
}
function boardFrame(c, W, H, color, title, right, foot) {
  fill(c, 0, 0, W, H, "#0c1512"); fill(c, 0, 0, W, 60, color); c.textBaseline = "alphabetic";
  ctext(c, title, W - 60 - (right ? right.length * 17 : 0), 22, 42, "#10121a", FONT(32, 1));
  if (right) text(c, right, W - 22, 42, "#10121a", FONT(26, 1), "right");
  fill(c, 0, H - 52, W, 52, "#17362a"); text(c, foot, W - 22, H - 17, "#ffffff", FONT(24, 1), "right");
}
function boardEmpty(c, W, head, why) {
  text(c, head, 26, 130, "#ffffff", FONT(40, 1)); c.font = FONT(24); let y = 176;
  for (const l of wrap(c, why, W - 52, 5)) { text(c, l, 26, y, "#b9f5d0"); y += 32; }
}
export function drawRisk(c, W, H, room) {
  const has = Object.prototype.hasOwnProperty.call(room, "risk"), r = room.risk && typeof room.risk === "object" ? room.risk : null;
  boardFrame(c, W, H, room.color || "#2c3148", `RISK OFFICER · ${str(room.name).toUpperCase()}`, "", "Press E: details");
  if (!r) return boardEmpty(c, W, has ? "No review yet" : "No risk officer data", has ? "The risk officer reviews this room's targets on its first pass. Nothing has been reviewed yet."
    : "The server did not send a risk officer for this room. It may be running older code.");
  const [head, color, means] = riskHead(r); let y = 138;
  text(c, head, 26, y, color, FONT(66, 1)); y += 36; ctext(c, means, W - 52, 26, y, "#c9cde0", FONT(22)); y += 44;
  c.font = FONT(24); for (const l of wrap(c, r.say || "The risk officer sent no sentence with this review.", W - 52, 4)) { text(c, l, 26, y, "#ffffff"); y += 31; }
  y += 14;
  const rows = [["Forecast swing a year, as asked", fracPct(r.forecast_vol)], ["after the risk officer", fracPct(r.forecast_vol_after)],
    ["Room against its peak", num(r.drawdown) ? (r.drawdown * 100).toFixed(1) + "%" : "n/a"], ["Decision close reviewed", str(r.as_of) || "n/a"]];
  for (const [k, v] of rows) { if (y > H - 76) break; text(c, k, 26, y, "#6fae8b", FONT(21)); text(c, v, W - 26, y, "#ffffff", FONT(24, 1), "right"); y += 34; }
  const flags = (Array.isArray(r.flags) ? r.flags : []).filter(Boolean);
  if (flags.length && y < H - 96) {
    y += 8; c.font = FONT(21, 1);
    const ls = wrap(c, `${flags.length === 1 ? "Flag" : flags.length + " flags"}: ${flags[0]}`, W - 52, Math.max(1, Math.floor((H - 62 - y) / 27)));
    for (const l of ls) { text(c, l, 26, y, "#ffd866"); y += 27; }
  }
}

// ---- the idea lab's board. The lab belongs to the whole fund, so every room shows the same one ----
export const LAB = "#8a63d2";
export const plural = (n, one, many) => `${num(n) ? n.toLocaleString("en-US") : "n/a"} ${n === 1 ? one : many || one + "s"}`;
export function drawLab(c, W, H, lab, present) {
  const l = lab && typeof lab === "object" ? lab : null, status = l ? str(l.status) : "";
  boardFrame(c, W, H, LAB, "IDEA LAB", status.toUpperCase(), "Press E: every idea and sleeve");
  if (!l) return boardEmpty(c, W, "No idea lab data", present ? "The server sent an empty idea lab." : "The server did not send an idea lab. It may be running older code.");
  let y = 98;
  ctext(c, `${plural(l.trials, "idea")} tested so far · ${num(l.trials_today) ? l.trials_today : "n/a"} of ${num(l.daily_limit) ? l.daily_limit : "n/a"} today`, W - 52, 26, y, "#b9f5d0", FONT(23)); y += 16;
  if (status === "off") { y += 24; c.font = FONT(23); for (const s of wrap(c, "The idea lab is switched off on this server, so no new ideas are being tested.", W - 52, 2)) { text(c, s, 26, y, "#ffd866"); y += 30; } }
  if (l.error) { y += 24; c.font = FONT(21); for (const s of wrap(c, "Last test did not finish: " + l.error, W - 52, 2)) { text(c, s, 26, y, DOWN); y += 27; } }
  const idea = Array.isArray(l.recent) && l.recent[0] && typeof l.recent[0] === "object" ? l.recent[0] : null;
  y += 34; text(c, "LATEST IDEA", 26, y, "#6fae8b", FONT(20, 1));
  if (!idea) { y += 40; c.font = FONT(24); for (const s of wrap(c, "No idea has been tested yet, or the server sent none.", W - 52, 2)) { text(c, s, 26, y, "#ffffff"); y += 31; } }
  else {
    const v = str(idea.verdict), won = v === "survived", vt = v ? v.toUpperCase() : "NO VERDICT"; c.font = FONT(26, 1);
    const vw = c.measureText(vt).width + 24; fill(c, W - 26 - vw, y - 26, vw, 36, won ? UP : v === "killed" ? DOWN : DIM); text(c, vt, W - 38, y, "#10121a", FONT(26, 1), "right");
    y += 44; ctext(c, idea.name || idea.id || "Unnamed idea", W - 52, 26, y, "#ffffff", FONT(34, 1));
    y += 30; ctext(c, idea.by ? "by " + idea.by : "", W - 52, 26, y, "#b3abf0", FONT(20)); y += 32;
    c.font = FONT(21); for (const s of wrap(c, idea.summary, W - 52, 3)) { text(c, s, 26, y, "#e8f7ee"); y += 27; }
    y += 12; text(c, "WHY", 26, y, "#6fae8b", FONT(20, 1)); y += 30;
    c.font = FONT(21); for (const s of wrap(c, idea.reason || "The server sent no reason.", W - 52, Math.max(1, Math.floor((H - 100 - y) / 27) + 1))) { text(c, s, 26, y, "#e6d9a8"); y += 27; }
  }
  const open = (Array.isArray(l.incubator) ? l.incubator : []).filter(s => s && s.status === "open").length;
  ctext(c, `${plural(Array.isArray(l.survivors) ? l.survivors.length : null, "survivor")} · ${plural(Array.isArray(l.incubator) ? open : null, "paper sleeve")} open`, W - 52, 26, H - 66, "#b9f5d0", FONT(22, 1));
}

// ---- the wall ticker. Returns the natural width of one loop in canvas pixels. ----
export function tickerItems(tape) {
  return (Array.isArray(tape) ? tape : []).filter(x => x && num(x.last)).map(x => ({ name: x.t === "SPY" ? "S&P 500 ETF" : str(x.t), last: x.last.toFixed(2),
    move: num(x.day) ? (x.day < 0 ? "▼" : "▲") + Math.abs(x.day * 100).toFixed(2) + "%" : "", down: x.day < 0 }));
}
export function drawTicker(cv, tape, maxW) {
  const c = cv.getContext("2d"), items = tickerItems(tape), h = 48, gap = 44, font = FONT(30, 1);
  c.font = font;
  const measure = it => c.measureText(it.name + " ").width + c.measureText(it.last + " ").width + c.measureText(it.move).width + gap;
  const natural = items.length ? items.reduce((a, it) => a + measure(it), 0) : c.measureText("loading market data…").width + 400;
  const w = Math.max(64, Math.min(maxW, Math.ceil(natural))), k = w / natural;
  cv.width = w; cv.height = h;
  c.fillStyle = "#07080c"; c.fillRect(0, 0, w, h); c.fillStyle = "#1a1408"; c.fillRect(0, 0, w, 3); c.fillRect(0, h - 3, w, 3);
  c.setTransform(k, 0, 0, 1, 0, 0); c.font = font; c.textBaseline = "alphabetic"; c.textAlign = "left";
  let x = gap / 2;
  if (!items.length) { c.fillStyle = "#ffb347"; c.fillText("loading market data…", x, 35); }
  for (const it of items) {
    c.fillStyle = "#ffb347"; c.fillText(it.name, x, 35); x += c.measureText(it.name + " ").width;
    c.fillStyle = "#ffe2b0"; c.fillText(it.last, x, 35); x += c.measureText(it.last + " ").width;
    c.fillStyle = it.down ? DOWN : UP; c.fillText(it.move, x, 35); x += c.measureText(it.move).width + gap;
  }
  c.setTransform(1, 0, 0, 1, 0, 0);
  return natural;
}

// ---- name tags, speech bubbles and floating words ----
export function drawName(c, W, H, name, shame, strikes) {
  c.clearRect(0, 0, W, H); c.textBaseline = "alphabetic";
  const pips = shame ? " " + "■".repeat(shame) + "□".repeat(Math.max(0, strikes - shame)) : "";
  c.font = FONT(34, 1);
  const label = clip(c, str(name), W - 30 - c.measureText(pips).width), tw = c.measureText(label + pips).width + 26, x = (W - tw) / 2;
  fill(c, x, 8, tw, 48, shame ? "rgba(120,18,18,.95)" : "rgba(10,11,16,.82)");
  text(c, label, x + 13, 44, shame ? "#ffd0d0" : "#e8eaf2");
  if (pips) text(c, pips, x + 13 + c.measureText(label).width, 44, "#ff6b6b");
}
// Draws the bubble against the bottom of the canvas with its tail at the bottom centre.
export function drawBubble(c, W, H, words, color) {
  c.clearRect(0, 0, W, H); c.font = FONT(24); c.textBaseline = "alphabetic";
  const lh = 30, lines = wrap(c, words, W - 52, Math.floor((H - 44) / lh)), w = Math.max(90, Math.max(...lines.map(l => c.measureText(l).width)) + 44), h = lines.length * lh + 22;
  const x = (W - w) / 2, y = H - 18 - h;
  fill(c, x - 4, y - 4, w + 8, h + 8, "#10121a"); fill(c, x, y, w, h, "#fdfcf5"); fill(c, x, y, 8, h, color);
  fill(c, W / 2 - 10, y + h, 20, 14, "#10121a"); fill(c, W / 2 - 6, y + h - 2, 12, 12, "#fdfcf5");
  lines.forEach((l, i) => text(c, l, x + 22, y + 34 + i * lh, INK));
}
export function drawWord(c, W, H, words, color, size) {
  c.clearRect(0, 0, W, H); c.font = FONT(size, 1); c.textAlign = "center"; c.textBaseline = "middle"; c.lineJoin = "round";
  c.strokeStyle = "#0b0c12"; c.lineWidth = Math.max(6, size / 5); c.strokeText(str(words), W / 2, H / 2);
  c.fillStyle = color; c.fillText(str(words), W / 2, H / 2); c.textBaseline = "alphabetic";
}

// ---- small fixed props ----
export function drawExit(c, W, H) { fill(c, 0, 0, W, H, "#123524"); c.textBaseline = "middle"; text(c, "EXIT", W / 2, H / 2 + 2, "#4cd08a", FONT(H * .62, 1), "center"); c.textBaseline = "alphabetic"; }
export function drawClock(c, W, d) {
  const r = W / 2, hm = (d.getHours() % 12 + d.getMinutes() / 60) / 12 * Math.PI * 2, mm = d.getMinutes() / 60 * Math.PI * 2;
  fill(c, 0, 0, W, W, "#0e1018"); fill(c, 6, 6, W - 12, W - 12, "#f4f2e8");
  for (let i = 0; i < 12; i++) { const a = i / 12 * Math.PI * 2; fill(c, r + Math.sin(a) * (r - 14) - 2, r - Math.cos(a) * (r - 14) - 2, 4, 4, "#6d738a"); }
  c.strokeStyle = INK; c.lineCap = "butt"; c.lineWidth = 5; c.beginPath(); c.moveTo(r, r); c.lineTo(r + Math.sin(hm) * r * .42, r - Math.cos(hm) * r * .42); c.stroke();
  c.lineWidth = 3; c.beginPath(); c.moveTo(r, r); c.lineTo(r + Math.sin(mm) * r * .66, r - Math.cos(mm) * r * .66); c.stroke();
}
function rng(seed) { let s = seed >>> 0 || 1; return () => (s = (s * 1664525 + 1013904223) >>> 0) / 4294967296; }
// A window: an evening skyline in the same blocky style. Decoration only, it shows no data.
export function drawSkyline(c, W, H, seed) {
  const r = rng(seed), g = c.createLinearGradient(0, 0, 0, H);
  g.addColorStop(0, "#161b3a"); g.addColorStop(.55, "#3a2f5a"); g.addColorStop(1, "#c96f4a"); c.fillStyle = g; c.fillRect(0, 0, W, H);
  for (let i = 0; i < 40; i++) fill(c, Math.floor(r() * W), Math.floor(r() * H * .45), 2, 2, "rgba(255,255,255,.7)");
  for (const [shade, lo, hi, lit] of [["#1c1f38", .35, .7, .18], ["#10121f", .2, .5, .3]]) {
    let x = 0;
    while (x < W) {
      const w = 28 + Math.floor(r() * 5) * 8, h = Math.floor((lo + r() * (hi - lo)) * H);
      fill(c, x, H - h, w, h, shade);
      for (let wy = H - h + 8; wy < H - 6; wy += 12) for (let wx = x + 5; wx < x + w - 6; wx += 9) if (r() < lit) fill(c, wx, wy, 4, 6, r() < .8 ? "#ffd866" : "#9cc7ff");
      x += w + (r() < .3 ? 6 : 0);
    }
  }
}

// ---- the floor, drawn the way floor.js draws it: tiles, rugs, the pit and pools of light ----
export function drawFloor(c, rooms, k) {
  const H = FRONT + 4;
  c.setTransform(k, 0, 0, k, 0, -WALL * k); c.imageSmoothingEnabled = false;
  const R = (x, y, w, h, color) => { c.fillStyle = color; c.fillRect(x, y, w, h); }, A = (a, fn) => { c.globalAlpha = a; fn(); c.globalAlpha = 1; };
  const rug = (x, y, w, h, col) => { R(x, y, w, h, "#232739"); A(.2, () => R(x, y, w, h, col)); A(.35, () => { R(x + 4, y + 4, w - 8, 2, col); R(x + 4, y + h - 6, w - 8, 2, col); R(x + 4, y + 4, 2, h - 8, col); R(x + w - 6, y + 4, 2, h - 8, col); }); };
  rooms.forEach((room, ri) => {
    const ox = ri * RW, col = room.color || "#6d738a";
    for (let ty = 0; ty < 23; ty++) for (let tx = 0; tx < 10; tx++) R(ox + tx * 40, WALL + ty * 29, 40, 29, (tx + ty) % 2 ? "#2b2f42" : "#303550");
    A(.08, () => R(ox, WALL, RW, H - WALL, col));
    rug(ox + 54, 146, 292, 110, col); rug(ox + 54, 286, 292, 110, col); rug(ox + 132, 420, 136, 106, col);
    const [a, b, cc, d] = PIT_RECT;
    R(ox + a, b, cc - a, d - b, "#0e1018"); R(ox + a + 4, b + 4, cc - a - 8, d - b - 8, "#3a2f4f"); A(.28, () => R(ox + a + 4, b + 4, cc - a - 8, d - b - 8, col));
    A(.3, () => { R(ox + a + 10, b + 10, cc - a - 20, 2, col); R(ox + a + 10, d - 12, cc - a - 20, 2, col); R(ox + a + 10, b + 10, 2, d - b - 20, col); R(ox + cc - 12, b + 10, 2, d - b - 20, col); });
    c.font = FONT(10, 1); c.textAlign = "center"; c.fillStyle = "rgba(255,255,255,.32)"; c.fillText("TRADING PIT", ox + 200, b + 26);
    for (const [gx, gy] of LIGHTS) {                      // a warm pool under each ceiling light
      const g = c.createRadialGradient(ox + gx, gy, 0, ox + gx, gy, 110);
      g.addColorStop(0, "rgba(255,240,205,.16)"); g.addColorStop(1, "rgba(255,240,205,0)"); c.fillStyle = g; c.fillRect(ox + gx - 110, gy - 110, 220, 220);
    }
    for (const [x0, x1] of [[ox, ox + 30], [ox + RW, ox + RW - 30]]) {     // darker toward the side walls
      const g = c.createLinearGradient(x0, 0, x1, 0); g.addColorStop(0, "rgba(6,7,12,.45)"); g.addColorStop(1, "rgba(6,7,12,0)"); c.fillStyle = g; c.fillRect(Math.min(x0, x1), WALL, 30, H - WALL);
    }
  });
  for (const [y0, y1] of [[WALL, WALL + 26], [H, H - 26]]) {
    const g = c.createLinearGradient(0, y0, 0, y1); g.addColorStop(0, "rgba(6,7,12,.45)"); g.addColorStop(1, "rgba(6,7,12,0)"); c.fillStyle = g; c.fillRect(0, Math.min(y0, y1), rooms.length * RW, 26);
  }
  c.setTransform(1, 0, 0, 1, 0, 0);
}
