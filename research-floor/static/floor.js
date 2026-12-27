// Draws the office and keeps it in step with /api/state. No numbers are made up here:
// everything shown comes from the server, which gets it from research.py.
const W = 1200, H = 720, RW = 400, RH = 360, PX = 3;
const cv = document.getElementById("floor"), ctx = cv.getContext("2d");
const SHIRT = { trend: "#4f8dff", value: "#3fbf7f", risk: "#f0983a", lead: "#e8e4d8" };
const SKIN = ["#f2c9a0", "#d9a273", "#a8734a", "#7a4f2e", "#f5d7b8"];
const HAIR = ["#2b1d14", "#11131a", "#6b3f1d", "#c9952e", "#8a8f9e", "#7a2e1d"];
const STANCE = { LONG: "#4cd08a", SHORT: "#ff6b6b", WATCH: "#d9b44a" };
const DESKS = [[80, 170], [200, 170], [320, 170], [200, 275]];           // trend, value, risk, lead
const BOARD = [[150, 96], [184, 100], [218, 100], [252, 96]];
const COFFEE = [[318, 104], [344, 112], [300, 116], [332, 98]];
let state = null, selected = "top", people = {}, last = performance.now(), openCard = null;

function hash(s) { let h = 7; for (const c of s) h = (h * 31 + c.charCodeAt(0)) >>> 0; return h; }
function spot(place, k) { const a = place === "board" ? BOARD : place === "coffee" ? COFFEE : DESKS; const [x, y] = a[k]; return [x, place === "desk" ? y - 4 : y]; }

function route(p, place, k) {
  const [tx, ty] = spot(place, k);
  if (place !== "desk" && p.place !== "desk") return [[tx, ty]];
  const deskX = DESKS[k][0], aisle = deskX < 200 ? 140 : deskX > 200 ? 260 : 140;
  return [[aisle, p.y], [aisle, ty], [tx, ty]];
}

function sync() {
  state.rooms.forEach((room, ri) => room.people.forEach((s, k) => {
    let p = people[s.id];
    if (!p) { const [x, y] = spot(s.place, k); p = people[s.id] = { x, y, place: s.place, path: [], step: 0, h: hash(s.id + s.name) }; }
    if (s.place !== p.place) { p.path = route(p, s.place, k); p.place = s.place; }
    Object.assign(p, { name: s.name, title: s.title, role: s.role, activity: s.activity, bubble: s.bubble, bubbleAt: s.bubble_at, room: ri });
  }));
}

function move(dt) {
  for (const p of Object.values(people)) {
    p.walking = p.path.length > 0;
    let left = 75 * dt;
    while (left > 0 && p.path.length) {
      const [tx, ty] = p.path[0], dx = tx - p.x, dy = ty - p.y, d = Math.hypot(dx, dy);
      if (d <= left) { p.x = tx; p.y = ty; p.path.shift(); left -= d; }
      else { p.x += dx / d * left; p.y += dy / d * left; if (Math.abs(dx) > 1) p.face = dx > 0 ? 1 : -1; left = 0; }
    }
    if (p.walking) p.step += dt * 9;
  }
}

const R = (x, y, w, h, c) => { ctx.fillStyle = c; ctx.fillRect(Math.round(x), Math.round(y), w, h); };

function drawPerson(p, ox, oy, now) {
  const typing = !p.walking && p.place === "desk" && !/waiting/.test(p.activity || "");
  const bob = p.walking ? (Math.floor(p.step) % 2) * -PX : 0;
  const x = ox + p.x - 3 * PX, y = oy + p.y - 14 * PX + bob;
  const skin = SKIN[p.h % SKIN.length], hair = HAIR[(p.h >> 4) % HAIR.length], shirt = SHIRT[p.role];
  ctx.fillStyle = "rgba(0,0,0,.28)"; ctx.fillRect(Math.round(ox + p.x - 3.5 * PX), Math.round(oy + p.y - PX), 7 * PX, PX * 1.4);
  const s = p.walking ? Math.floor(p.step) % 2 : 0;
  R(x + PX, y + 11 * PX, 2 * PX, (3 - s) * PX, "#2a2f45"); R(x + 3 * PX, y + 11 * PX, 2 * PX, (2 + s) * PX, "#2a2f45");
  R(x, y + 6 * PX, 6 * PX, 5 * PX, shirt);
  const arm = typing ? (Math.floor(now / 160 + p.h) % 2) * PX : 0;
  R(x - PX, y + 6 * PX, PX, 4 * PX - arm, shirt); R(x + 6 * PX, y + 6 * PX, PX, 3 * PX + arm, shirt);
  R(x - PX, y + 10 * PX - arm, PX, PX, skin); R(x + 6 * PX, y + 9 * PX + arm, PX, PX, skin);
  R(x, y + PX, 6 * PX, 5 * PX, skin);
  R(x, y, 6 * PX, 2 * PX, hair); R(x - (p.h % 3 === 0 ? PX : 0), y + PX, PX + (p.h % 3 === 0 ? PX : 0), 3 * PX, hair);
  if ((p.h >> 8) % 2) R(x + 5 * PX, y + PX, PX * 1.4, 4 * PX, hair);
  const blink = Math.floor(now / 200 + p.h) % 23 === 0;
  if (!blink) { R(x + 1.5 * PX, y + 3 * PX, PX, PX, "#1a1c26"); R(x + 4 * PX, y + 3 * PX, PX, PX, "#1a1c26"); }
  if (p.role === "lead") R(x + 2.5 * PX, y + 6 * PX, PX, 3 * PX, "#c0392b");
  ctx.font = "9px ui-monospace, Menlo, monospace"; ctx.textAlign = "center"; ctx.fillStyle = "rgba(10,11,16,.75)";
  const tw = ctx.measureText(p.name).width + 6; ctx.fillRect(Math.round(ox + p.x - tw / 2), oy + p.y + 4, tw, 11);
  ctx.fillStyle = "#e8eaf2"; ctx.fillText(p.name, ox + p.x, oy + p.y + 13);
}

function drawDesk(ox, oy, k, busy, now, color) {
  const [dx, dy] = DESKS[k], x = ox + dx - 30, y = oy + dy - 14;
  R(x, y, 60, 20, "#8a5a36"); R(x, y, 60, 4, "#a8744a"); R(x, y + 20, 60, 8, "#5e3b22");
  R(x + 4, y + 28, 5, 8, "#3d2616"); R(x + 51, y + 28, 5, 8, "#3d2616");
  R(x + 20, y - 12, 22, 15, "#22263a"); R(x + 22, y - 10, 18, 11, busy ? "#0f2a22" : "#161927"); R(x + 28, y + 3, 6, 3, "#22263a");
  if (busy) for (let i = 0; i < 4; i++) R(x + 23, y - 9 + i * 3, 4 + ((hash("" + k + i + Math.floor(now / 500)) % 12)), 1, i % 2 ? color : "#4cd08a");
  R(x + 46, y + 6, 7, 6, "#e8e4d8"); R(x + 6, y + 7, 10, 7, "#d9dce6");
}

function wrap(text, max) {
  const out = []; let line = "";
  for (const w of text.split(" ")) { const t = line ? line + " " + w : w; if (ctx.measureText(t).width > max && line) { out.push(line); line = w; } else line = t; }
  if (line) out.push(line); return out;
}

function drawBubble(p, ox, oy, color) {
  ctx.font = "11px ui-monospace, Menlo, monospace"; ctx.textAlign = "left";
  const lines = wrap(p.bubble, 190), w = Math.max(...lines.map(l => ctx.measureText(l).width)) + 14, h = lines.length * 14 + 10;
  let x = ox + p.x - w / 2, y = oy + p.y - 50 - h;
  x = Math.max(ox + 6, Math.min(ox + RW - w - 6, x)); y = Math.max(oy + 4, y);
  R(x - 2, y - 2, w + 4, h + 4, "#10121a"); R(x, y, w, h, "#fdfcf5"); R(x, y, 4, h, color);
  const tx = Math.max(x + 8, Math.min(x + w - 14, ox + p.x - 3));
  R(tx - 2, y + h, 10, 5, "#10121a"); R(tx, y + h, 6, 4, "#fdfcf5");
  ctx.fillStyle = "#1a1c26"; lines.forEach((l, i) => ctx.fillText(l, x + 9, y + 15 + i * 14));
}

function drawRoom(room, ri, now) {
  const ox = (ri % 3) * RW, oy = Math.floor(ri / 3) * RH, c = room.color;
  for (let ty = 0; ty < 10; ty++) for (let tx = 0; tx < 10; tx++) R(ox + tx * 40, oy + 70 + ty * 29, 40, 29, (tx + ty) % 2 ? "#2b2f42" : "#303550");
  ctx.globalAlpha = .08; R(ox, oy + 70, RW, RH - 70, c); ctx.globalAlpha = 1;
  R(ox, oy, RW, 70, "#1b1e2d"); ctx.globalAlpha = .22; R(ox, oy, RW, 70, c); ctx.globalAlpha = 1; R(ox, oy + 66, RW, 4, "#0e1018");
  R(ox + 12, oy + 14, 92, 24, c); ctx.fillStyle = "#10121a"; ctx.font = "bold 12px ui-monospace, Menlo, monospace"; ctx.textAlign = "center";
  ctx.fillText(room.name.toUpperCase(), ox + 58, oy + 30);
  ctx.font = "9px ui-monospace, Menlo, monospace"; ctx.fillStyle = "#c9cde0"; ctx.fillText(room.phase, ox + 58, oy + 52);
  // whiteboard: the stock on the table, its last 40 closes and the latest call
  R(ox + 118, oy + 8, 164, 54, "#8a8f9e"); R(ox + 121, oy + 11, 158, 48, "#f4f2e8");
  const best = Object.values(room.theses).filter(x => x.stance !== "WATCH").sort((a, b) => Math.abs(b.score) - Math.abs(a.score))[0];
  const t = room.current || (best && best.ticker), th = t && room.theses[t], sp = t && room.sparks[t];
  if (!room.current && best) { ctx.font = "8px ui-monospace, Menlo, monospace"; ctx.textAlign = "left"; ctx.fillStyle = "#6d738a"; ctx.fillText("STRONGEST CALL", ox + 128, oy + 56); }
  ctx.textAlign = "left"; ctx.fillStyle = "#1a1c26"; ctx.font = "bold 15px ui-monospace, Menlo, monospace";
  ctx.fillText(t || "—", ox + 128, oy + (room.current ? 30 : 27));
  if (th) { R(ox + 128, oy + (room.current ? 38 : 32), 46, 14, STANCE[th.stance]); ctx.font = "bold 10px ui-monospace, Menlo, monospace"; ctx.fillStyle = "#10121a"; ctx.textAlign = "center"; ctx.fillText(th.stance, ox + 151, oy + (room.current ? 49 : 43)); }
  if (sp) {
    const lo = Math.min(...sp), hi = Math.max(...sp); ctx.beginPath();
    sp.forEach((v, i) => { const x = ox + 184 + i * (88 / (sp.length - 1)), y = oy + 53 - (v - lo) / (hi - lo || 1) * 36; i ? ctx.lineTo(x, y) : ctx.moveTo(x, y); });
    ctx.strokeStyle = sp[sp.length - 1] >= sp[0] ? "#1f9d62" : "#d64545"; ctx.lineWidth = 2; ctx.stroke();
  }
  // coffee corner and a plant
  R(ox + 352, oy + 40, 30, 46, "#3a3f58"); R(ox + 356, oy + 46, 22, 14, "#161927"); R(ox + 362, oy + 66, 10, 12, "#e8e4d8"); R(ox + 360, oy + 50, 4, 4, "#ff6b6b");
  R(ox + 14, oy + 74, 14, 14, "#8a5a36"); R(ox + 10, oy + 52, 22, 24, "#2f8f5b"); R(ox + 16, oy + 44, 10, 12, "#3fbf7f");
  // ticker strip: one chip per stock, coloured by the room's latest call
  room.tickers.forEach((tk, i) => {
    const x = ox + 14 + i * 63, y = oy + RH - 28, s = room.theses[tk];
    R(x, y, 57, 18, tk === t ? "#ffd866" : "#10121a"); R(x + 2, y + 2, 53, 14, s ? STANCE[s.stance] : "#3a4060");
    ctx.font = "bold 10px ui-monospace, Menlo, monospace"; ctx.textAlign = "center"; ctx.fillStyle = s ? "#10121a" : "#9aa0b5"; ctx.fillText(tk, x + 28, y + 13);
  });
  // furniture and people, back to front
  const items = room.people.map((s, k) => ({ y: DESKS[k][1] + 14, draw: () => drawDesk(ox, oy, k, people[s.id] && !people[s.id].walking && people[s.id].place === "desk" && room.phase === "researching", now, c) }));
  room.people.forEach(s => { const p = people[s.id]; if (p) items.push({ y: p.y, draw: () => drawPerson(p, ox, oy, now) }); });
  items.sort((a, b) => a.y - b.y).forEach(i => i.draw());
  ctx.strokeStyle = selected === room.id ? "#ffd866" : "#0e1018"; ctx.lineWidth = selected === room.id ? 4 : 3; ctx.strokeRect(ox + 1.5, oy + 1.5, RW - 3, RH - 3);
  const talk = room.people.map(s => people[s.id]).filter(p => p && p.bubble && state.now - p.bubbleAt < 7).sort((a, b) => b.bubbleAt - a.bubbleAt)[0];
  return talk ? () => drawBubble(talk, ox, oy, SHIRT[talk.role]) : null;
}

function frame(now) {
  const dt = Math.min(.1, (now - last) / 1000); last = now;
  const r = cv.getBoundingClientRect(), dpr = window.devicePixelRatio || 1;
  if (cv.width !== Math.round(r.width * dpr)) { cv.width = Math.round(r.width * dpr); cv.height = Math.round(r.width * dpr * H / W); }
  ctx.setTransform(cv.width / W, 0, 0, cv.height / H, 0, 0); ctx.imageSmoothingEnabled = false;
  R(0, 0, W, H, "#0b0c12");
  if (state) { move(dt); state.now += dt; state.rooms.map((room, i) => drawRoom(room, i, now)).forEach(b => b && b()); }
  requestAnimationFrame(frame);
}

// ---- side panel ----
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
function card(th) {
  const c = el("div", "card " + th.stance + (openCard === th.ticker ? " open" : "")), top = el("div", "top");
  top.append(el("span", "tk", th.ticker), el("span", "pill " + th.stance, th.stance));
  const d = el("span", "dots"); d.append("●".repeat(th.conviction)); d.append(el("s", "", "●".repeat(5 - th.conviction))); top.append(d);
  top.append(el("span", "px", "$" + th.price.toLocaleString(undefined, { minimumFractionDigits: 2 })));
  const more = el("div", "more");
  const list = (cls, title, items) => { if (!items.length) return; more.append(el("h4", cls, title)); const ul = el("ul"); items.forEach(i => ul.append(el("li", "", i))); more.append(ul); };
  list("f", "For", th.for); list("a", "Against", th.against);
  more.append(el("h4", "w", th.stance === "WATCH" ? "What would change it" : "Wrong if"), el("p", "", th.wrong_if));
  more.append(el("div", "asof", `Risk ${th.risk} · score ${th.score > 0 ? "+" : ""}${th.score} · prices as of ${th.as_of}`));
  c.append(top, el("div", "head", th.headline), more);
  c.onclick = () => { openCard = openCard === th.ticker ? null : th.ticker; renderPanel(); };
  return c;
}
function renderPanel() {
  const tabs = document.getElementById("tabs"), cards = document.getElementById("cards"); tabs.replaceChildren(); cards.replaceChildren();
  [{ id: "top", name: "Top ideas", color: "#ffd866" }, ...state.rooms].forEach(r => {
    const b = el("button", selected === r.id ? "on" : "", r.name); b.style.setProperty("--c", r.color); b.onclick = () => { selected = r.id; renderPanel(); }; tabs.append(b);
  });
  let list;
  if (selected === "top") list = state.rooms.flatMap(r => Object.values(r.theses)).filter(t => t.stance !== "WATCH").sort((a, b) => Math.abs(b.score) - Math.abs(a.score));
  else { const r = state.rooms.find(r => r.id === selected); list = r.tickers.map(t => r.theses[t]).filter(Boolean); }
  if (!list.length) cards.append(el("div", "empty", state.loading ? "Waiting for market data…" : "No thesis posted yet. The first ones land in under a minute."));
  list.forEach(t => cards.append(card(t)));
}
function renderFeed() {
  const f = document.getElementById("feed"); f.replaceChildren();
  [...state.feed].reverse().forEach(m => {
    const d = el("div", "msg"); d.style.setProperty("--c", m.color);
    const who = el("div", "who"); who.append(el("b", "", m.who), ` · ${m.title}, ${m.room} · ${ago(state.now - m.t)}`);
    d.append(who, el("div", "", m.text)); f.append(d);
  });
  if (!state.feed.length) f.append(el("div", "empty", "Quiet so far."));
}
const ago = s => s < 60 ? Math.max(0, Math.round(s)) + "s ago" : Math.round(s / 60) + "m ago";

let sig = "";
async function poll() {
  try {
    const s = await (await fetch("/api/state")).json(); state = s; sync();
    document.getElementById("loading").hidden = !s.loading;
    const m = document.getElementById("market"); m.replaceChildren();
    if (s.market) { m.append("S&P 500 ETF ", el("b", "", "$" + s.market.spy.toFixed(2)), " ", el("span", s.market.day >= 0 ? "up" : "down", (s.market.day >= 0 ? "+" : "") + (s.market.day * 100).toFixed(2) + "%"), ` · close of ${s.market.as_of}`); }
    else m.textContent = s.error ? "data error: " + s.error : "loading market data…";
    const n = JSON.stringify([s.rooms.map(r => Object.values(r.theses).map(t => t.ticker + t.stance + t.price)), s.loading]);
    if (n !== sig) { sig = n; renderPanel(); }
    renderFeed();
  } catch (e) { /* server restarting: keep the last picture */ }
  setTimeout(poll, 1000);
}

function roomAt(ev) { const r = cv.getBoundingClientRect(), x = (ev.clientX - r.left) / r.width * W, y = (ev.clientY - r.top) / r.height * H; return { x, y, ri: Math.floor(y / RH) * 3 + Math.floor(x / RW) }; }
cv.onclick = ev => { if (!state) return; const { ri } = roomAt(ev), room = state.rooms[ri]; if (room) { selected = selected === room.id ? "top" : room.id; renderPanel(); } };
cv.onmousemove = ev => {
  const tip = document.getElementById("tip"); if (!state) return;
  const { x, y, ri } = roomAt(ev), ox = (ri % 3) * RW, oy = Math.floor(ri / 3) * RH;
  const p = Object.values(people).find(p => p.room === ri && Math.abs(ox + p.x - x) < 14 && y > oy + p.y - 46 && y < oy + p.y + 16);
  if (!p) { tip.hidden = true; return; }
  tip.replaceChildren(el("b", "", p.name), ` · ${p.title} · ${p.activity}`);
  const fr = cv.parentElement.getBoundingClientRect(); tip.style.left = Math.min(ev.clientX - fr.left + 14, fr.width - 300) + "px"; tip.style.top = ev.clientY - fr.top + 14 + "px"; tip.hidden = false;
};
cv.onmouseleave = () => { document.getElementById("tip").hidden = true; };
poll(); requestAnimationFrame(frame);
