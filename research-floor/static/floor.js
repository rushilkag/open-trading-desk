// Draws the floor, moves the owner and keeps everything in step with /api/state.
// No number is made up here: prices, scores and fills all come from the server.
const W = 1200, H = 720, RW = 400, PX = 3;
const cv = document.getElementById("floor"), ctx = cv.getContext("2d");
const SHIRT = { tape: "#4f8dff", book: "#3fbf7f", long: "#f0983a", short: "#e05252", md: "#e8e4d8", you: "#ffd866" };
const SKIN = ["#f2c9a0", "#d9a273", "#a8734a", "#7a4f2e", "#f5d7b8"];
const HAIR = ["#2b1d14", "#11131a", "#6b3f1d", "#c9952e", "#8a8f9e", "#7a2e1d"];
const STANCE = { LONG: "#4cd08a", SHORT: "#ff6b6b", WATCH: "#d9b44a" };
// room-local spots, indexed tape, book, long, short, md
const DESKS = [[110, 200], [290, 200], [110, 340], [290, 340], [200, 470]];
const BOARD = [[140, 100], [170, 104], [200, 106], [230, 104], [260, 100]];
const COFFEE = [[322, 104], [346, 116], [300, 120], [334, 96], [312, 136]];
const PIT = [[130, 646], [270, 646], [165, 612], [235, 612], [200, 650]];
const SPOTS = { desk: DESKS, board: BOARD, coffee: COFFEE, pit: PIT };
const owner = { x: 200, y: 620, step: 0, walking: false, swing: 0, h: 9 };
const keys = new Set();
let state = null, people = {}, last = performance.now(), screenId = null, near = null;

function hash(s) { let h = 7; for (const c of s) h = (h * 31 + c.charCodeAt(0)) >>> 0; return h; }
function spot(place, k) { const [x, y] = (SPOTS[place] || DESKS)[k]; return [x, place === "desk" ? y - 4 : y]; }
function route(p, place, k) {            // down the side aisle, never across a desk
  const [tx, ty] = spot(place, k), aisle = DESKS[k][0] > 200 ? 360 : 40;
  return [[aisle, p.y], [aisle, ty], [tx, ty]];
}

function sync() {
  state.rooms.forEach((room, ri) => room.people.forEach((s, k) => {
    let p = people[s.id];
    if (!p) { const [x, y] = spot(s.place, k); p = people[s.id] = { x, y, place: s.place, path: [], step: 0, h: hash(s.id + s.name), flinchLocal: 0 }; }
    if (s.place !== p.place) { p.path = route(p, s.place, k); p.place = s.place; }
    Object.assign(p, { id: s.id, name: s.name, title: s.title, role: s.role, activity: s.activity, bubble: s.bubble, bubbleAt: s.bubble_at,
      shame: s.shame, red: s.red, scoreText: s.score_text, flinchUntil: s.flinch_until, screen: s.screen, room: ri, k });
  }));
}

function moveStaff(dt) {
  for (const p of Object.values(people)) {
    p.walking = p.path.length > 0;
    let left = 80 * dt;
    while (left > 0 && p.path.length) {
      const [tx, ty] = p.path[0], dx = tx - p.x, dy = ty - p.y, d = Math.hypot(dx, dy);
      if (d <= left) { p.x = tx; p.y = ty; p.path.shift(); left -= d; }
      else { p.x += dx / d * left; p.y += dy / d * left; left = 0; }
    }
    if (p.walking) p.step += dt * 9;
  }
}

function blocked(x, y) {                 // canvas edges, the back wall, the ticker strip and every desk
  if (x < 12 || x > W - 12 || y < 86 || y > H - 34) return true;
  for (let ri = 0; ri < 3; ri++) for (const [dx, dy] of DESKS)
    if (Math.abs(x - (ri * RW + dx)) < 38 && y > dy - 14 && y < dy + 28) return true;
  return false;
}
function moveOwner(dt) {
  owner.swing = Math.max(0, owner.swing - dt);
  if (screenId) { owner.walking = false; return; }
  let dx = (keys.has("d") || keys.has("arrowright") ? 1 : 0) - (keys.has("a") || keys.has("arrowleft") ? 1 : 0);
  let dy = (keys.has("s") || keys.has("arrowdown") ? 1 : 0) - (keys.has("w") || keys.has("arrowup") ? 1 : 0);
  owner.walking = !!(dx || dy);
  if (!owner.walking) return;
  const n = Math.hypot(dx, dy), v = 170 * dt;
  if (!blocked(owner.x + dx / n * v, owner.y)) owner.x += dx / n * v;
  if (!blocked(owner.x, owner.y + dy / n * v)) owner.y += dy / n * v;
  owner.step += dt * 10;
}
function findNear() {
  let best = null, bd = 78;
  for (const p of Object.values(people)) { const d = Math.hypot(p.room * RW + p.x - owner.x, p.y - owner.y); if (d < bd) { bd = d; best = p; } }
  near = best;
}

const R = (x, y, w, h, c) => { ctx.fillStyle = c; ctx.fillRect(Math.round(x), Math.round(y), w, h); };
const FONT = (s, b) => `${b ? "bold " : ""}${s}px ui-monospace, Menlo, monospace`;

function drawPerson(p, wx, wy, now, o) {
  const flinch = o.flinch, typing = o.typing;
  if (flinch) wx += Math.sin(now / 28) * 3;
  const bob = p.walking ? (Math.floor(p.step) % 2) * -PX : 0;
  const x = wx - 3 * PX, y = wy - 14 * PX + bob + (flinch ? PX : 0);
  const skin = SKIN[p.h % SKIN.length], hair = HAIR[(p.h >> 4) % HAIR.length], shirt = o.shirt;
  ctx.fillStyle = "rgba(0,0,0,.28)"; ctx.fillRect(Math.round(wx - 3.5 * PX), Math.round(wy - PX), 7 * PX, PX * 1.4);
  const s = p.walking ? Math.floor(p.step) % 2 : 0;
  R(x + PX, y + 11 * PX, 2 * PX, (3 - s) * PX, "#2a2f45"); R(x + 3 * PX, y + 11 * PX, 2 * PX, (2 + s) * PX, "#2a2f45");
  R(x, y + 6 * PX, 6 * PX, 5 * PX, shirt);
  const arm = typing ? (Math.floor(now / 160 + p.h) % 2) * PX : 0;
  R(x - PX, y + 6 * PX, PX, 4 * PX - arm, shirt); R(x - PX, y + 10 * PX - arm, PX, PX, skin);
  if (o.swing) { R(x + 6 * PX, y + 4 * PX, 3 * PX, PX, shirt); R(x + 9 * PX, y + 4 * PX, PX, PX, skin); }
  else { R(x + 6 * PX, y + 6 * PX, PX, 3 * PX + arm, shirt); R(x + 6 * PX, y + 9 * PX + arm, PX, PX, skin); }
  R(x, y + PX, 6 * PX, 5 * PX, skin);
  R(x, y, 6 * PX, 2 * PX, hair); R(x - (p.h % 3 === 0 ? PX : 0), y + PX, PX + (p.h % 3 === 0 ? PX : 0), 3 * PX, hair);
  if ((p.h >> 8) % 2) R(x + 5 * PX, y + PX, PX * 1.4, 4 * PX, hair);
  if (flinch) { R(x + PX, y + 3 * PX, PX * 1.5, PX * .6, "#1a1c26"); R(x + 3.5 * PX, y + 3 * PX, PX * 1.5, PX * .6, "#1a1c26"); R(x + 2 * PX, y + 4.6 * PX, 2 * PX, PX * .7, "#7a2e1d"); }
  else if (Math.floor(now / 200 + p.h) % 23) { R(x + 1.5 * PX, y + 3 * PX, PX, PX, "#1a1c26"); R(x + 4 * PX, y + 3 * PX, PX, PX, "#1a1c26"); }
  if (o.tie) R(x + 2.5 * PX, y + 6 * PX, PX, 3 * PX, "#c0392b");
  if (flinch) { ctx.font = FONT(13, 1); ctx.textAlign = "center"; ctx.fillStyle = "#ffd866"; ctx.fillText("✸", wx + 16, y + 2); ctx.fillText("✸", wx - 15, y + 10); }
  if (o.red && Math.floor(now / 450) % 2) R(wx - 3, y - 11, 6, 6, "#ff4d4d");
}
function drawLabel(wx, wy, text, bg, fg) {
  ctx.font = FONT(9); ctx.textAlign = "center";
  const tw = ctx.measureText(text).width + 6;
  R(wx - tw / 2, wy + 4, tw, 11, bg || "rgba(10,11,16,.75)"); ctx.fillStyle = fg || "#e8eaf2"; ctx.fillText(text, wx, wy + 13);
}

function drawDesk(wx, wy, busy, now, color) {
  const x = wx - 30, y = wy - 14;
  R(x, y, 60, 20, "#8a5a36"); R(x, y, 60, 4, "#a8744a"); R(x, y + 20, 60, 8, "#5e3b22");
  R(x + 4, y + 28, 5, 8, "#3d2616"); R(x + 51, y + 28, 5, 8, "#3d2616");
  R(x + 20, y - 12, 22, 15, "#22263a"); R(x + 22, y - 10, 18, 11, busy ? "#0f2a22" : "#161927"); R(x + 28, y + 3, 6, 3, "#22263a");
  if (busy) for (let i = 0; i < 4; i++) R(x + 23, y - 9 + i * 3, 4 + (hash("" + wx + i + Math.floor(now / 500)) % 12), 1, i % 2 ? color : "#4cd08a");
  R(x + 46, y + 6, 7, 6, "#e8e4d8"); R(x + 6, y + 7, 10, 7, "#d9dce6");
}

function wrap(text, max) {
  const out = []; let line = "";
  for (const w of text.split(" ")) { const t = line ? line + " " + w : w; if (ctx.measureText(t).width > max && line) { out.push(line); line = w; } else line = t; }
  if (line) out.push(line); return out;
}
function drawBubble(p, color) {
  const ox = p.room * RW; ctx.font = FONT(11); ctx.textAlign = "left";
  const lines = wrap(p.bubble, 200), w = Math.max(...lines.map(l => ctx.measureText(l).width)) + 14, h = lines.length * 14 + 10;
  let x = ox + p.x - w / 2, y = p.y - 52 - h;
  x = Math.max(ox + 6, Math.min(ox + RW - w - 6, x)); y = Math.max(4, y);
  R(x - 2, y - 2, w + 4, h + 4, "#10121a"); R(x, y, w, h, "#fdfcf5"); R(x, y, 4, h, color);
  const tx = Math.max(x + 8, Math.min(x + w - 14, ox + p.x - 3));
  R(tx - 2, y + h, 10, 5, "#10121a"); R(tx, y + h, 6, 4, "#fdfcf5");
  ctx.fillStyle = "#1a1c26"; lines.forEach((l, i) => ctx.fillText(l, x + 9, y + 15 + i * 14));
}

function drawRoom(room, ri) {
  const ox = ri * RW, c = room.color, book = state.fund.rooms[room.id];
  for (let ty = 0; ty < 23; ty++) for (let tx = 0; tx < 10; tx++) R(ox + tx * 40, 70 + ty * 29, 40, 29, (tx + ty) % 2 ? "#2b2f42" : "#303550");
  ctx.globalAlpha = .08; R(ox, 70, RW, H - 70, c); ctx.globalAlpha = 1;
  R(ox, 0, RW, 70, "#1b1e2d"); ctx.globalAlpha = .22; R(ox, 0, RW, 70, c); ctx.globalAlpha = 1; R(ox, 66, RW, 4, "#0e1018");
  R(ox + 12, 12, 92, 22, c); ctx.fillStyle = "#10121a"; ctx.font = FONT(12, 1); ctx.textAlign = "center"; ctx.fillText(room.name.toUpperCase(), ox + 58, 27);
  ctx.font = FONT(9); ctx.fillStyle = "#c9cde0"; ctx.fillText(room.phase, ox + 58, 46);
  ctx.font = FONT(9, 1); ctx.fillStyle = book.pnl < 0 ? "#ff6b6b" : "#4cd08a"; ctx.fillText((book.pnl < 0 ? "-$" : "+$") + Math.abs(book.pnl).toLocaleString(undefined, { maximumFractionDigits: 0 }), ox + 58, 59);
  // whiteboard: the name on the table (or the strongest call), the 40 closes it was judged on, and the call
  R(ox + 118, 8, 164, 54, "#8a8f9e"); R(ox + 121, 11, 158, 48, "#f4f2e8");
  const best = Object.values(room.theses).filter(x => x.stance !== "WATCH").sort((a, b) => Math.abs(b.score) - Math.abs(a.score))[0];
  const t = room.current || (best && best.ticker), th = t && room.theses[t], sp = t && room.sparks[t], live = !!room.current;
  if (!live && best) { ctx.font = FONT(8); ctx.textAlign = "left"; ctx.fillStyle = "#6d738a"; ctx.fillText("STRONGEST CALL", ox + 128, 56); }
  ctx.textAlign = "left"; ctx.fillStyle = "#1a1c26"; ctx.font = FONT(15, 1); ctx.fillText(t || "—", ox + 128, live ? 30 : 27);
  if (th) { R(ox + 128, live ? 38 : 32, 46, 14, STANCE[th.stance]); ctx.font = FONT(10, 1); ctx.fillStyle = "#10121a"; ctx.textAlign = "center"; ctx.fillText(th.stance, ox + 151, live ? 49 : 43); }
  if (sp) spark(ctx, sp, ox + 184, 17, 88, 36, 2);
  // coffee corner, plant, the pit rug
  R(ox + 352, 40, 30, 46, "#3a3f58"); R(ox + 356, 46, 22, 14, "#161927"); R(ox + 362, 66, 10, 12, "#e8e4d8"); R(ox + 360, 50, 4, 4, "#ff6b6b");
  R(ox + 14, 74, 14, 14, "#8a5a36"); R(ox + 10, 52, 22, 24, "#2f8f5b"); R(ox + 16, 44, 10, 12, "#3fbf7f");
  R(ox + 96, 574, 208, 100, "#1c2033"); R(ox + 100, 578, 200, 92, "#3a2f4f"); ctx.globalAlpha = .25; R(ox + 100, 578, 200, 92, c); ctx.globalAlpha = 1;
  ctx.font = FONT(10, 1); ctx.textAlign = "center"; ctx.fillStyle = "rgba(255,255,255,.35)"; ctx.fillText("TRADING PIT", ox + 200, 594);
  // ticker strip: one chip per stock, coloured by the room's latest call
  room.tickers.forEach((tk, i) => {
    const x = ox + 14 + i * 63, y = H - 28, s = room.theses[tk];
    R(x, y, 57, 18, tk === room.current ? "#ffd866" : "#10121a"); R(x + 2, y + 2, 53, 14, s ? STANCE[s.stance] : "#3a4060");
    ctx.font = FONT(10, 1); ctx.textAlign = "center"; ctx.fillStyle = s ? "#10121a" : "#9aa0b5"; ctx.fillText(tk, x + 28, y + 13);
  });
  ctx.strokeStyle = "#0e1018"; ctx.lineWidth = 3; ctx.strokeRect(ox + 1.5, 1.5, RW - 3, H - 3);
}

function spark(c, sp, x, y, w, h, lw) {
  const lo = Math.min(...sp), hi = Math.max(...sp); c.beginPath();
  sp.forEach((v, i) => { const px = x + i * (w / (sp.length - 1)), py = y + h - (v - lo) / (hi - lo || 1) * h; i ? c.lineTo(px, py) : c.moveTo(px, py); });
  c.strokeStyle = sp[sp.length - 1] >= sp[0] ? "#1f9d62" : "#d64545"; c.lineWidth = lw; c.stroke();
}

function frame(now) {
  const dt = Math.min(.1, (now - last) / 1000); last = now;
  const r = cv.getBoundingClientRect(), dpr = window.devicePixelRatio || 1;
  if (cv.width !== Math.round(r.width * dpr)) { cv.width = Math.round(r.width * dpr); cv.height = Math.round(r.width * dpr * H / W); }
  ctx.setTransform(cv.width / W, 0, 0, cv.height / H, 0, 0); ctx.imageSmoothingEnabled = false;
  R(0, 0, W, H, "#0b0c12");
  if (state) {
    state.now += dt; moveStaff(dt); moveOwner(dt); findNear();
    state.rooms.forEach(drawRoom);
    const items = [], labels = [];
    state.rooms.forEach((room, ri) => room.people.forEach((s, k) => {
      const p = people[s.id]; if (!p) return;
      const seated = !p.walking && p.place === "desk", busy = seated && !/waiting|coffee/.test(p.activity || "");
      items.push({ y: DESKS[k][1] + 14, draw: () => drawDesk(ri * RW + DESKS[k][0], DESKS[k][1], busy, now, room.color) });
      const flinch = state.now < p.flinchUntil || now < p.flinchLocal;
      items.push({ y: p.y, draw: () => drawPerson(p, ri * RW + p.x, p.y, now, { shirt: SHIRT[p.role], tie: p.role === "md", typing: busy, flinch, red: p.red }) });
      labels.push(() => drawLabel(ri * RW + p.x, p.y + (seated ? 36 : 0), p.shame ? `${p.name} shamed ${p.shame}` : p.name, p.shame ? "rgba(110,18,18,.95)" : null, p.shame ? "#ffd0d0" : null));
    }));
    items.push({ y: owner.y, draw: () => drawPerson(owner, owner.x, owner.y, now, { shirt: SHIRT.you, swing: owner.swing > 0 }) });
    items.sort((a, b) => a.y - b.y).forEach(i => i.draw());
    labels.forEach(l => l()); drawLabel(owner.x, owner.y, "YOU", "#ffd866", "#10121a");
    state.rooms.forEach(room => {
      const talk = room.people.map(s => people[s.id]).filter(p => p && p.bubble && state.now - p.bubbleAt < 7).sort((a, b) => b.bubbleAt - a.bubbleAt)[0];
      if (talk) drawBubble(talk, SHIRT[talk.role]);
    });
    if (near && !screenId) {
      const wx = near.room * RW + near.x; ctx.font = FONT(10, 1); ctx.textAlign = "center";
      const label = "E screen · F hit", tw = ctx.measureText(label).width + 10, bx = Math.max(4, Math.min(W - tw - 4, wx - tw / 2));
      const by = near.y - 62; R(bx - 2, by - 2, tw + 4, 19, "#10121a"); R(bx, by, tw, 15, "#ffd866"); ctx.fillStyle = "#10121a"; ctx.fillText(label, bx + tw / 2, by + 11);
    }
  }
  requestAnimationFrame(frame);
}

// ---- hitting and screens ----
async function hit(p) {
  if (!p) return;
  owner.swing = .25; p.flinchLocal = performance.now() + 1400;
  try {
    const r = await (await fetch("/api/hit", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id: p.id }) })).json();
    if (r.ok) { p.bubble = r.line; p.bubbleAt = state.now; p.shame = r.shame; }
  } catch (e) { /* server away: the flinch still plays */ }
}
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
function renderScreen() {
  const box = document.getElementById("screen"), p = screenId && people[screenId];
  box.hidden = !p; if (!p) return;
  const sc = p.screen;
  document.getElementById("scTitle").textContent = sc.title + (sc.ticker ? " · " + sc.ticker : "");
  const meta = document.getElementById("scMeta"); meta.replaceChildren(`${p.activity} · score `, el("b", p.red ? "down" : "up", p.scoreText || "n/a"), p.shame ? ` · shamed ${p.shame}` : "");
  const ch = document.getElementById("scChart"); ch.hidden = !sc.chart;
  if (sc.chart) { const c = ch.getContext("2d"); c.clearRect(0, 0, ch.width, ch.height); spark(c, sc.chart, 10, 10, ch.width - 20, ch.height - 20, 2.5); }
  const ul = document.getElementById("scLines"); ul.replaceChildren(...sc.lines.map(l => el("li", "", l)));
  const tb = document.getElementById("scRows"); tb.replaceChildren(...sc.rows.map(([a, b]) => { const tr = el("tr"); tr.append(el("td", "", a), el("td", "", b)); return tr; }));
}
const closeScreen = () => { screenId = null; renderScreen(); };
document.getElementById("scClose").onclick = closeScreen;

window.addEventListener("keydown", ev => {
  const k = ev.key.toLowerCase();
  if (["arrowup", "arrowdown", "arrowleft", "arrowright", " "].includes(k)) ev.preventDefault();
  if (k === "escape") return closeScreen();
  if (ev.repeat && (k === "e" || k === "f")) return;
  if (k === "e") { screenId = screenId ? null : near && near.id; keys.clear(); return renderScreen(); }
  if (screenId) return;
  if (k === "f") return hit(near);
  keys.add(k);
});
window.addEventListener("keyup", ev => keys.delete(ev.key.toLowerCase()));
window.addEventListener("blur", () => keys.clear());

// ---- side panels ----
const usd = (x, sign) => (x < 0 ? "-" : sign ? "+" : "") + "$" + Math.abs(x).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
function renderBook() {
  const box = document.getElementById("book"), f = state.fund; box.replaceChildren();
  state.rooms.forEach(room => {
    const b = f.rooms[room.id], d = el("div", "rb"), top = el("div", "top"); d.style.setProperty("--c", room.color);
    top.append(el("span", "nm", room.name), el("span", "st", room.style), el("span", "nav", usd(b.nav)), el("span", "pl " + (b.pnl < 0 ? "down" : "up"), usd(b.pnl, true)));
    d.append(top);
    if (b.positions.length) {
      const tb = el("table");
      b.positions.forEach(p => { const tr = el("tr"); tr.append(el("td", "t", p.ticker), el("td", "r", (p.qty > 0 ? "+" : "") + p.qty.toLocaleString()), el("td", "r", "avg " + p.avg.toFixed(2)), el("td", "r", "mark " + p.mark.toFixed(2)), el("td", "r " + (p.pnl < 0 ? "down" : "up"), usd(p.pnl, true))); tb.append(tr); });
      d.append(tb);
    } else d.append(el("div", "none", room.pass && room.phase !== "researching" && room.phase !== "debating" ? "Flat: no long or short calls." : "Flat until the first trading pass."));
    box.append(d);
  });
  if (f.fills.length) {
    const fl = el("div", "fills"); fl.append(el("h3", "", "Latest paper fills"));
    [...f.fills].reverse().slice(0, 8).forEach(x => fl.append(el("div", "", `${x.who || "desk"} ${x.side} ${Math.abs(x.qty).toLocaleString()} ${x.ticker} @ ${x.price.toFixed(2)}`)));
    box.append(fl);
  }
}
const ago = s => s < 60 ? Math.max(0, Math.round(s)) + "s ago" : Math.round(s / 60) + "m ago";
function renderFeed() {
  const f = document.getElementById("feed"); f.replaceChildren();
  [...state.feed].reverse().forEach(m => {
    const d = el("div", "msg"); d.style.setProperty("--c", m.color);
    const who = el("div", "who"); who.append(el("b", "", m.who), ` · ${m.title}, ${m.room} · ${ago(state.now - m.t)}`);
    d.append(who, el("div", "", m.text)); f.append(d);
  });
  if (!state.feed.length) f.append(el("div", "empty", "Quiet so far."));
}

async function poll() {
  try {
    const s = await (await fetch("/api/state")).json(); state = s; sync();
    document.getElementById("loading").hidden = !s.loading;
    const hud = document.getElementById("hud"), f = s.fund;
    hud.replaceChildren("AUM ", el("b", "", usd(f.aum)), " · P&L ", el("span", f.pnl < 0 ? "down" : "up", usd(f.pnl, true)), el("span", "tag" + (s.claude ? " on" : ""), s.claude ? "Claude on" : "rules desk"));
    const m = document.getElementById("market"); m.replaceChildren();
    if (s.market) m.append("S&P 500 ETF ", el("b", "", "$" + s.market.spy.toFixed(2)), " ", el("span", s.market.day >= 0 ? "up" : "down", (s.market.day >= 0 ? "+" : "") + (s.market.day * 100).toFixed(2) + "%"), ` · marks ${s.market.as_of}, calls made on ${s.market.decided_on}`);
    else m.textContent = s.error ? "data error: " + s.error : "loading market data…";
    renderBook(); renderFeed(); renderScreen();
  } catch (e) { /* server restarting: keep the last picture */ }
  setTimeout(poll, 1000);
}

function at(ev) {
  const r = cv.getBoundingClientRect(), x = (ev.clientX - r.left) / r.width * W, y = (ev.clientY - r.top) / r.height * H;
  return Object.values(people).find(p => Math.abs(p.room * RW + p.x - x) < 14 && y > p.y - 46 && y < p.y + 16);
}
cv.onclick = ev => { if (state && !screenId) hit(at(ev)); };
cv.onmousemove = ev => {
  const tip = document.getElementById("tip"), p = state && at(ev);
  if (!p) { tip.hidden = true; return; }
  tip.replaceChildren(el("b", "", p.name), ` · ${p.title} · ${p.activity} · ${p.scoreText || ""}`);
  const fr = cv.parentElement.getBoundingClientRect(); tip.style.left = Math.max(0, Math.min(ev.clientX - fr.left + 14, fr.width - 380)) + "px"; tip.style.top = ev.clientY - fr.top + 14 + "px"; tip.hidden = false;
};
cv.onmouseleave = () => { document.getElementById("tip").hidden = true; };
poll(); requestAnimationFrame(frame);
