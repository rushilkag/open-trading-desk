// Draws the floor, moves the owner and keeps everything in step with /api/state.
// No number is made up here: prices, scores and fills all come from the server.
const W = 1200, H = 720, RW = 400, PX = 3, WALL = 70;
const cv = document.getElementById("floor"), ctx = cv.getContext("2d");
const bg = document.createElement("canvas"), bctx = bg.getContext("2d");      // the furniture that never moves, drawn once
const SHIRT = { tape: "#4f8dff", book: "#3fbf7f", long: "#f0983a", short: "#e05252", md: "#e8e4d8", you: "#ffd866" };
const SKIN = ["#f2c9a0", "#d9a273", "#a8734a", "#7a4f2e", "#f5d7b8"];
const HAIR = ["#2b1d14", "#11131a", "#6b3f1d", "#c9952e", "#8a8f9e", "#7a2e1d"];
const STANCE = { LONG: "#4cd08a", SHORT: "#ff6b6b", WATCH: "#d9b44a" };
// room-local spots, indexed tape, book, long, short, md
const DESKS = [[110, 200], [290, 200], [110, 340], [290, 340], [200, 470]];
const DESK_HW = [30, 30, 36, 36, 44];
const BOARD = [[140, 100], [170, 104], [200, 106], [230, 104], [260, 100]];
const COFFEE = [[332, 108], [352, 118], [316, 124], [344, 100], [328, 138]];
const PIT = [[130, 646], [270, 646], [165, 612], [235, 612], [200, 650]];
const DOOR = [308, 90];
const SPOTS = { desk: DESKS, board: BOARD, coffee: COFFEE, pit: PIT, exit: Array(5).fill(DOOR) };
const owner = { x: 200, y: 620, step: 0, walking: false, swing: 0, h: 9 };
const keys = new Set(), fx = [];
let state = null, people = {}, last = performance.now(), screenId = null, near = null, rail = "book";
let T = ctx, bgDirty = true, shakeUntil = 0, lastFill = null, sig = {};

function hash(s) { let h = 7; for (const c of s) h = (h * 31 + c.charCodeAt(0)) >>> 0; return h; }
function spot(place, k) { const [x, y] = (SPOTS[place] || DESKS)[k]; return [x, place === "desk" ? y - 4 : y]; }
function route(p, place, k) {            // down the side aisle, never across a desk
  const [tx, ty] = spot(place, k), aisle = DESKS[k][0] > 200 ? 360 : 40;
  return [[aisle, p.y], [aisle, ty], [tx, ty]];
}

// ---- sound: tiny synth blips, no files. M mutes. ----
let ac = null, muted = localStorage.getItem("ff_mute") === "1";
function tone(f0, f1, dur, type, vol, when) {
  if (muted || !ac) return;
  const t = ac.currentTime + (when || 0), o = ac.createOscillator(), g = ac.createGain();
  o.type = type || "square"; o.frequency.setValueAtTime(f0, t); o.frequency.exponentialRampToValueAtTime(f1, t + dur);
  g.gain.setValueAtTime(vol || .05, t); g.gain.exponentialRampToValueAtTime(.0001, t + dur);
  o.connect(g).connect(ac.destination); o.start(t); o.stop(t + dur + .02);
}
const sfx = {
  hit: () => tone(190, 48, .13, "square", .09),
  shame: () => { tone(330, 220, .12, "triangle", .08, .1); tone(220, 147, .2, "triangle", .08, .24); },
  fired: () => { tone(392, 392, .1, "square", .06, .1); tone(311, 311, .1, "square", .06, .24); tone(196, 98, .45, "sawtooth", .06, .38); },
  ok: () => tone(520, 660, .08, "square", .04, .1),
  fill: when => tone(988, 1480, .07, "square", .03, when),
  open: () => tone(660, 990, .05, "sine", .05),
};
function unlock() { if (!ac) { try { ac = new (window.AudioContext || window.webkitAudioContext)(); } catch (e) { /* no audio */ } } }

// ---- effects ----
function floater(x, y, text, color, o = {}) { fx.push({ kind: "text", x, y, text, color, t0: performance.now() + (o.delay || 0), life: o.life || 1700, size: o.size || 12, rise: o.rise || 44 }); }
function burst(x, y) { for (let i = 0; i < 12; i++) fx.push({ kind: "spark", x, y, a: i / 12 * Math.PI * 2 + Math.random() * .4, v: 50 + Math.random() * 70, t0: performance.now(), life: 380 }); }
function drawFx(now) {
  for (let i = fx.length - 1; i >= 0; i--) {
    const f = fx[i], t = (now - f.t0) / f.life;
    if (t < 0) continue;
    if (t > 1) { fx.splice(i, 1); continue; }
    if (f.kind === "spark") R(f.x + Math.cos(f.a) * f.v * t, f.y + Math.sin(f.a) * f.v * t, 3, 3, t < .45 ? "#ffffff" : "#ffd866");
    else {
      ctx.globalAlpha = 1 - t * t; ctx.font = FONT(f.size, 1); ctx.textAlign = "center";
      const half = ctx.measureText(f.text).width / 2 + 4, x = Math.max(half, Math.min(W - half, f.x)), y = Math.max(f.size + 4, f.y - f.rise * t);
      ctx.fillStyle = "#0b0c12"; for (const [dx, dy] of [[-2, 0], [2, 0], [0, -2], [0, 2]]) ctx.fillText(f.text, x + dx, y + dy);
      ctx.fillStyle = f.color; ctx.fillText(f.text, x, y); ctx.globalAlpha = 1;
    }
  }
}

function sync() {
  state.rooms.forEach((room, ri) => room.people.forEach((s, k) => {
    let p = people[s.id];
    if (!p) { const [x, y] = spot(s.place, k); p = people[s.id] = { x, y, place: s.place, path: [], step: 0, h: hash(s.id + s.name), flinchLocal: 0, name: s.name }; }
    if (s.name !== p.name) {               // the old one was fired: a new hire walks in from the door
      [p.x, p.y] = DOOR; p.h = hash(s.id + s.name); p.place = "exit"; p.path = []; p.out = false;
      floater(ri * RW + DOOR[0], DOOR[1] + 44, "NEW HIRE", "#4cd08a", { size: 13, rise: 16, life: 2400 });
    }
    if (s.place !== p.place) { p.path = route(p, s.place, k); p.place = s.place; }
    Object.assign(p, { id: s.id, name: s.name, title: s.title, role: s.role, activity: s.activity, bubble: s.bubble, bubbleAt: s.bubble_at,
      shame: s.shame, hires: s.hires, red: s.red, score: s.score, scoreText: s.score_text, flinchUntil: s.flinch_until, screen: s.screen, room: ri, k });
  }));
}

function moveStaff(dt) {
  for (const p of Object.values(people)) {
    p.walking = p.path.length > 0;
    let left = (p.place === "exit" ? 175 : p.place === "pit" ? 165 : 92) * dt;
    while (left > 0 && p.path.length) {
      const [tx, ty] = p.path[0], dx = tx - p.x, dy = ty - p.y, d = Math.hypot(dx, dy);
      if (d <= left) { p.x = tx; p.y = ty; p.path.shift(); left -= d; }
      else { p.x += dx / d * left; p.y += dy / d * left; left = 0; }
    }
    if (p.walking) p.step += dt * 9;
    p.gone = p.place === "exit" && !p.path.length;         // through the door
  }
}

function blocked(x, y) {                 // canvas edges, the back wall, the ticker strip and every desk
  if (x < 12 || x > W - 12 || y < 86 || y > H - 34) return true;
  for (let ri = 0; ri < 3; ri++) for (let k = 0; k < 5; k++)
    if (Math.abs(x - (ri * RW + DESKS[k][0])) < DESK_HW[k] + 8 && y > DESKS[k][1] - 14 && y < DESKS[k][1] + 28) return true;
  return false;
}
function moveOwner(dt) {
  owner.swing = Math.max(0, owner.swing - dt);
  if (screenId) { owner.walking = false; return; }
  const dx = (keys.has("d") || keys.has("arrowright") ? 1 : 0) - (keys.has("a") || keys.has("arrowleft") ? 1 : 0);
  const dy = (keys.has("s") || keys.has("arrowdown") ? 1 : 0) - (keys.has("w") || keys.has("arrowup") ? 1 : 0);
  owner.walking = !!(dx || dy);
  if (!owner.walking) return;
  const n = Math.hypot(dx, dy), v = 175 * dt;
  if (!blocked(owner.x + dx / n * v, owner.y)) owner.x += dx / n * v;
  if (!blocked(owner.x, owner.y + dy / n * v)) owner.y += dy / n * v;
  owner.step += dt * 10;
}
function findNear() {
  let best = null, bd = 78;
  for (const p of Object.values(people)) { if (p.gone || p.out) continue; const d = Math.hypot(p.room * RW + p.x - owner.x, p.y - owner.y); if (d < bd) { bd = d; best = p; } }
  near = best;
}

const R = (x, y, w, h, c) => { T.fillStyle = c; T.fillRect(Math.round(x), Math.round(y), w, h); };
const A = (a, fn) => { T.globalAlpha = a; fn(); T.globalAlpha = 1; };
const FONT = (s, b) => `${b ? "bold " : ""}${s}px ui-monospace, Menlo, monospace`;

// ---- the static layer: floor, rugs, light, walls, doors, plants, the pit ----
function glow(x, y, rx, ry, a) {
  const g = T.createRadialGradient(0, 0, 0, 0, 0, rx);
  g.addColorStop(0, `rgba(255,240,205,${a})`); g.addColorStop(1, "rgba(255,240,205,0)");
  T.save(); T.translate(x, y); T.scale(1, ry / rx); T.fillStyle = g; T.fillRect(-rx, -rx, rx * 2, rx * 2); T.restore();
}
function rug(x, y, w, h, c) { R(x, y, w, h, "#232739"); A(.2, () => R(x, y, w, h, c)); A(.35, () => { R(x + 4, y + 4, w - 8, 2, c); R(x + 4, y + h - 6, w - 8, 2, c); R(x + 4, y + 4, 2, h - 8, c); R(x + w - 6, y + 4, 2, h - 8, c); }); }
function plant(x, y) { R(x - 7, y - 12, 14, 12, "#8a5a36"); R(x - 7, y - 12, 14, 3, "#a8744a"); R(x - 11, y - 34, 22, 24, "#2f8f5b"); R(x - 5, y - 42, 10, 12, "#3fbf7f"); R(x - 14, y - 26, 6, 8, "#3fbf7f"); R(x + 8, y - 30, 6, 8, "#267a4c"); }
function staticRoom(room, ri) {
  const ox = ri * RW, c = room.color;
  for (let ty = 0; ty < 23; ty++) for (let tx = 0; tx < 10; tx++) R(ox + tx * 40, WALL + ty * 29, 40, 29, (tx + ty) % 2 ? "#2b2f42" : "#303550");
  A(.08, () => R(ox, WALL, RW, H - WALL, c));
  rug(ox + 54, 150, 292, 106, c); rug(ox + 54, 290, 292, 106, c); rug(ox + 132, 424, 136, 102, c);
  // back wall
  R(ox, 0, RW, WALL, "#1b1e2d"); A(.24, () => R(ox, 0, RW, WALL, c));
  for (let x = 40; x < RW; x += 40) R(ox + x, 0, 1, 62, "rgba(0,0,0,.16)");
  R(ox, 62, RW, 4, "#141724"); R(ox, 66, RW, 4, "#0e1018");
  R(ox + 10, 10, 96, 26, "#0e1018"); R(ox + 12, 12, 92, 22, c); A(.25, () => R(ox + 12, 12, 92, 4, "#ffffff"));
  T.fillStyle = "#10121a"; T.font = FONT(12, 1); T.textAlign = "center"; T.fillText(room.name.toUpperCase(), ox + 58, 28);
  R(ox + 116, 6, 168, 58, "#0e1018"); R(ox + 118, 8, 164, 54, "#8a8f9e"); R(ox + 121, 11, 158, 48, "#f4f2e8");
  R(ox + 150, 61, 100, 3, "#6d738a"); R(ox + 160, 60, 9, 2, "#d64545"); R(ox + 173, 60, 9, 2, "#1f9d62"); R(ox + 186, 60, 9, 2, "#3b6cff");
  // the door people leave by
  R(ox + 292, 20, 32, 46, "#0e1018"); R(ox + 294, 22, 28, 44, "#5a4632"); R(ox + 297, 25, 22, 17, "#6b5540"); R(ox + 297, 45, 22, 18, "#6b5540"); R(ox + 316, 43, 3, 3, "#ffd866");
  R(ox + 297, 9, 22, 9, "#0e1018"); R(ox + 298, 10, 20, 7, "#123524"); T.fillStyle = "#4cd08a"; T.font = FONT(6, 1); T.fillText("EXIT", ox + 308, 16);
  // clock face, coffee counter, plants
  T.beginPath(); T.arc(ox + 338, 32, 9, 0, 7); T.fillStyle = "#0e1018"; T.fill(); T.beginPath(); T.arc(ox + 338, 32, 7, 0, 7); T.fillStyle = "#f4f2e8"; T.fill();
  R(ox + 346, 84, 42, 8, "#5e3b22"); R(ox + 346, 84, 42, 2, "#8a5a36"); R(ox + 352, 40, 30, 46, "#3a3f58"); R(ox + 352, 40, 30, 3, "#4d5375");
  R(ox + 356, 46, 22, 14, "#161927"); R(ox + 362, 66, 10, 12, "#e8e4d8"); R(ox + 360, 50, 4, 4, "#ff6b6b"); R(ox + 368, 50, 4, 4, "#4cd08a");
  plant(ox + 21, 90); plant(ox + 22, 566); plant(ox + 378, 566);
  // trading pit
  R(ox + 94, 572, 212, 104, "#0e1018"); R(ox + 98, 576, 204, 96, "#3a2f4f"); A(.28, () => R(ox + 98, 576, 204, 96, c)); A(.3, () => { R(ox + 104, 582, 192, 2, c); R(ox + 104, 664, 192, 2, c); R(ox + 104, 582, 2, 84, c); R(ox + 294, 582, 2, 84, c); });
  for (const [px, py] of [[94, 572], [300, 572], [94, 670], [300, 670]]) { R(ox + px, py, 6, 6, "#c9a94e"); R(ox + px, py, 6, 2, "#ffe9a6"); }
  T.font = FONT(10, 1); T.fillStyle = "rgba(255,255,255,.32)"; T.fillText("TRADING PIT", ox + 200, 598);
  // light: a warm pool over each desk and the pit, darker toward the walls
  for (const [gx, gy] of [[110, 218], [290, 218], [110, 358], [290, 358], [200, 486], [200, 626]]) glow(ox + gx, gy, 120, 74, .13);
  let g = T.createLinearGradient(ox, 0, ox + 34, 0); g.addColorStop(0, "rgba(6,7,12,.5)"); g.addColorStop(1, "rgba(6,7,12,0)"); T.fillStyle = g; T.fillRect(ox, WALL, 34, H - WALL);
  g = T.createLinearGradient(ox + RW, 0, ox + RW - 34, 0); g.addColorStop(0, "rgba(6,7,12,.5)"); g.addColorStop(1, "rgba(6,7,12,0)"); T.fillStyle = g; T.fillRect(ox + RW - 34, WALL, 34, H - WALL);
  g = T.createLinearGradient(0, WALL, 0, WALL + 26); g.addColorStop(0, "rgba(6,7,12,.45)"); g.addColorStop(1, "rgba(6,7,12,0)"); T.fillStyle = g; T.fillRect(ox, WALL, RW, 26);
  R(ox, H - 36, RW, 36, "rgba(8,9,14,.6)");
  // glass partition between rooms
  A(.16, () => { R(ox, WALL, 3, H - WALL, "#9cc7ff"); R(ox + RW - 3, WALL, 3, H - WALL, "#9cc7ff"); });
  for (let y = WALL; y < H; y += 130) { R(ox, y, 4, 8, "#0e1018"); R(ox + RW - 4, y, 4, 8, "#0e1018"); }
  T.strokeStyle = "#0e1018"; T.lineWidth = 3; T.strokeRect(ox + 1.5, 1.5, RW - 3, H - 3);
}
function renderStatic() {
  bg.width = cv.width; bg.height = cv.height; T = bctx;
  T.setTransform(cv.width / W, 0, 0, cv.height / H, 0, 0); T.imageSmoothingEnabled = false;
  R(0, 0, W, H, "#0b0c12"); state.rooms.forEach(staticRoom);
  T = ctx; bgDirty = false;
}

// ---- things that change every frame ----
function drawPerson(p, wx, wy, now, o) {
  const flinch = o.flinch, typing = o.typing;
  if (flinch) wx += Math.sin(now / 28) * 3;
  const bob = p.walking ? (Math.floor(p.step) % 2) * -PX : 0;
  const x = wx - 3 * PX, y = wy - 14 * PX + bob + (flinch ? PX : 0);
  const skin = SKIN[p.h % SKIN.length], hair = HAIR[(p.h >> 4) % HAIR.length], shirt = o.shirt;
  ctx.fillStyle = "rgba(0,0,0,.3)"; ctx.fillRect(Math.round(wx - 3.5 * PX), Math.round(wy - PX), 7 * PX, PX * 1.4);
  const s = p.walking ? Math.floor(p.step) % 2 : 0;
  R(x + PX, y + 11 * PX, 2 * PX, (3 - s) * PX, "#2a2f45"); R(x + 3 * PX, y + 11 * PX, 2 * PX, (2 + s) * PX, "#2a2f45");
  R(x, y + 6 * PX, 6 * PX, 5 * PX, shirt); A(.18, () => R(x, y + 10 * PX, 6 * PX, PX, "#000000"));
  const arm = typing ? (Math.floor(now / 160 + p.h) % 2) * PX : 0;
  R(x - PX, y + 6 * PX, PX, 4 * PX - arm, shirt); R(x - PX, y + 10 * PX - arm, PX, PX, skin);
  if (o.swing) { R(x + 6 * PX, y + 4 * PX, 3 * PX, PX, shirt); R(x + 9 * PX, y + 3 * PX, PX * 1.4, PX * 1.6, skin); }
  else { R(x + 6 * PX, y + 6 * PX, PX, 3 * PX + arm, shirt); R(x + 6 * PX, y + 9 * PX + arm, PX, PX, skin); }
  R(x, y + PX, 6 * PX, 5 * PX, skin);
  R(x, y, 6 * PX, 2 * PX, hair); R(x - (p.h % 3 === 0 ? PX : 0), y + PX, PX + (p.h % 3 === 0 ? PX : 0), 3 * PX, hair);
  if ((p.h >> 8) % 2) R(x + 5 * PX, y + PX, PX * 1.4, 4 * PX, hair);
  if (flinch) { R(x + PX, y + 3 * PX, PX * 1.5, PX * .6, "#1a1c26"); R(x + 3.5 * PX, y + 3 * PX, PX * 1.5, PX * .6, "#1a1c26"); R(x + 2 * PX, y + 4.6 * PX, 2 * PX, PX * .7, "#7a2e1d"); }
  else if (Math.floor(now / 200 + p.h) % 23) { R(x + 1.5 * PX, y + 3 * PX, PX, PX, "#1a1c26"); R(x + 4 * PX, y + 3 * PX, PX, PX, "#1a1c26"); }
  if (o.tie) R(x + 2.5 * PX, y + 6 * PX, PX, 3 * PX, "#c0392b");
  if (o.crown) { R(x + PX * .5, y - PX * 1.3, 5 * PX, PX * 1.3, "#ffd866"); for (const cx of [.5, 2.5, 4.5]) R(x + cx * PX, y - PX * 2.4, PX, PX * 1.2, "#ffd866"); R(x + 2.7 * PX, y - PX * .9, PX * .6, PX * .6, "#e05252"); }
  if (o.red && Math.floor(now / 450) % 2) { R(wx - 4, y - 14, 8, 8, "#0b0c12"); R(wx - 3, y - 13, 6, 6, "#ff4d4d"); }
}
function drawLabel(wx, wy, text, bgc, fg) {
  ctx.font = FONT(9); ctx.textAlign = "center";
  const tw = ctx.measureText(text).width + 6;
  R(wx - tw / 2, wy + 4, tw, 11, bgc || "rgba(10,11,16,.78)"); ctx.fillStyle = fg || "#e8eaf2"; ctx.fillText(text, wx, wy + 13);
}
function drawChair(wx, wy) {            // seen from the front: a padded back, two armrests
  R(wx - 9, wy - 40, 18, 4, "#565c80"); R(wx - 10, wy - 37, 20, 22, "#454a6b"); R(wx - 7, wy - 34, 14, 16, "#565c80");
  R(wx - 13, wy - 22, 4, 10, "#2f3350"); R(wx + 9, wy - 22, 4, 10, "#2f3350");
}
function monitor(mx, y, busy, now, color, seed) {
  R(mx, y - 13, 24, 16, "#161927"); R(mx + 2, y - 11, 20, 12, busy ? "#0f2a22" : "#11131c"); R(mx + 9, y + 3, 6, 3, "#161927");
  if (busy) { A(.1, () => R(mx - 3, y - 16, 30, 22, "#7dffc0")); for (let i = 0; i < 4; i++) R(mx + 3, y - 10 + i * 3, 4 + (hash(seed + i + Math.floor(now / 450)) % 13), 1, i % 2 ? color : "#4cd08a"); }
}
function drawDesk(wx, wy, k, busy, now, color) {
  const hw = DESK_HW[k], x = wx - hw, y = wy - 14, wood = k === 4 ? ["#5d3b28", "#7a4e33", "#3a2417"] : ["#8a5a36", "#a8744a", "#5e3b22"];
  A(.28, () => R(x + 3, y + 34, hw * 2 - 2, 5, "#000000"));
  R(x, y, hw * 2, 20, wood[0]); R(x, y, hw * 2, 4, wood[1]); R(x, y + 20, hw * 2, 8, wood[2]);
  R(x + 4, y + 28, 5, 8, "#2f1d12"); R(x + hw * 2 - 9, y + 28, 5, 8, "#2f1d12");
  if (k === 2 || k === 3) { monitor(wx - 26, y, busy, now, color, "a" + wx + wy); monitor(wx + 2, y, busy, now, color, "b" + wx + wy); R(wx - 12, y + 9, 24, 4, "#3a3f58"); R(x + 4, y + 8, 8, 6, "#c0392b"); }
  else if (k === 4) { monitor(wx - 12, y, busy, now, color, "m" + wx); R(wx - 14, y + 11, 28, 6, "#c9a94e"); R(wx - 12, y + 13, 24, 2, "#7a6222"); R(x + 8, y - 8, 3, 12, "#c9a94e"); R(x + 3, y - 12, 13, 5, "#ffd866"); A(.12, () => R(x - 4, y - 8, 28, 22, "#ffe9a6")); R(x + hw * 2 - 16, y + 7, 9, 7, "#e8e4d8"); }
  else { monitor(wx - 12, y, busy, now, color, "r" + wx + wy); R(x + 6, y + 7, 10, 7, "#d9dce6"); R(x + 7, y + 9, 6, 1, "#9aa0b5"); R(x + hw * 2 - 14, y + 6, 7, 6, "#e8e4d8"); }
}
function wrap(text, max) {
  const out = []; let line = "";
  for (const w of text.split(" ")) { const t = line ? line + " " + w : w; if (ctx.measureText(t).width > max && line) { out.push(line); line = w; } else line = t; }
  if (line) out.push(line); return out;
}
function drawBubble(p, color) {
  const ox = p.room * RW; ctx.font = FONT(11); ctx.textAlign = "left";
  const lines = wrap(p.bubble, 200), w = Math.max(...lines.map(l => ctx.measureText(l).width)) + 14, h = lines.length * 14 + 10;
  const under = p.y - 54 - h < WALL + 2;                   // at the board: talk below, so the whiteboard stays readable
  let x = ox + p.x - w / 2, y = under ? p.y + 24 : p.y - 54 - h;
  x = Math.max(ox + 6, Math.min(ox + RW - w - 6, x));
  R(x - 2, y - 2, w + 4, h + 4, "#10121a"); R(x, y, w, h, "#fdfcf5"); R(x, y, 4, h, color);
  const tx = Math.max(x + 8, Math.min(x + w - 14, ox + p.x - 3));
  if (under) { R(tx - 2, y - 6, 10, 5, "#10121a"); R(tx, y - 5, 6, 5, "#fdfcf5"); }
  else { R(tx - 2, y + h, 10, 5, "#10121a"); R(tx, y + h, 6, 4, "#fdfcf5"); }
  ctx.fillStyle = "#1a1c26"; lines.forEach((l, i) => ctx.fillText(l, x + 9, y + 15 + i * 14));
}
function spark(c, sp, x, y, w, h, lw, color) {
  const lo = Math.min(...sp), hi = Math.max(...sp); c.beginPath();
  sp.forEach((v, i) => { const px = x + i * (w / Math.max(1, sp.length - 1)), py = y + h - (v - lo) / (hi - lo || 1) * h; i ? c.lineTo(px, py) : c.moveTo(px, py); });
  c.strokeStyle = color || (sp[sp.length - 1] >= sp[0] ? "#1f9d62" : "#d64545"); c.lineWidth = lw; c.lineJoin = "round"; c.stroke();
}
function drawRoomLive(room, ri, now) {
  const ox = ri * RW, book = state.fund.rooms[room.id];
  ctx.textAlign = "center"; ctx.font = FONT(9); ctx.fillStyle = "#c9cde0"; ctx.fillText(room.phase, ox + 58, 48);
  ctx.font = FONT(10, 1); ctx.fillStyle = book.pnl < 0 ? "#ff6b6b" : "#4cd08a"; ctx.fillText((book.pnl < 0 ? "-$" : "+$") + Math.abs(book.pnl).toLocaleString(undefined, { maximumFractionDigits: 0 }), ox + 58, 60);
  // whiteboard: the name on the table (or the strongest call), the 40 closes it was judged on, and the call
  const best = Object.values(room.theses).filter(x => x.stance !== "WATCH").sort((a, b) => Math.abs(b.score) - Math.abs(a.score))[0];
  const t = room.current || (best && best.ticker), th = t && room.theses[t], sp = t && room.sparks[t], live = !!room.current;
  if (!live && best) { ctx.font = FONT(8); ctx.textAlign = "left"; ctx.fillStyle = "#6d738a"; ctx.fillText("STRONGEST CALL", ox + 128, 56); }
  ctx.textAlign = "left"; ctx.fillStyle = "#1a1c26"; ctx.font = FONT(15, 1); ctx.fillText(t || "—", ox + 128, live ? 30 : 27);
  if (th) { R(ox + 128, live ? 38 : 32, 46, 14, STANCE[th.stance]); ctx.font = FONT(10, 1); ctx.fillStyle = "#10121a"; ctx.textAlign = "center"; ctx.fillText(th.stance, ox + 151, live ? 49 : 43); }
  if (sp) spark(ctx, sp, ox + 184, 17, 88, 36, 2);
  // clock hands (your local time) and coffee steam
  const d = new Date(), hm = (d.getHours() % 12 + d.getMinutes() / 60) / 12 * Math.PI * 2, mm = d.getMinutes() / 60 * Math.PI * 2;
  ctx.strokeStyle = "#1a1c26"; ctx.lineWidth = 1.5; ctx.beginPath(); ctx.moveTo(ox + 338, 32); ctx.lineTo(ox + 338 + Math.sin(hm) * 3.5, 32 - Math.cos(hm) * 3.5); ctx.moveTo(ox + 338, 32); ctx.lineTo(ox + 338 + Math.sin(mm) * 5.5, 32 - Math.cos(mm) * 5.5); ctx.stroke();
  for (let i = 0; i < 3; i++) { const u = ((now / 110 + i * 7 + ri * 3) % 20) / 20; A(.5 * (1 - u), () => R(ox + 365 + Math.sin(now / 300 + i * 2) * 2, 62 - u * 16, 2, 2, "#ffffff")); }
  // the pit lights up while the room is trading
  if (room.phase === "trading") A(.35 + .35 * Math.sin(now / 140), () => { R(ox + 98, 576, 204, 3, "#ffd866"); R(ox + 98, 669, 204, 3, "#ffd866"); R(ox + 98, 576, 3, 96, "#ffd866"); R(ox + 299, 576, 3, 96, "#ffd866"); });
  // ticker strip: one chip per stock, coloured by the room's latest call
  room.tickers.forEach((tk, i) => {
    const x = ox + 14 + i * 63, y = H - 28, s = room.theses[tk];
    R(x, y, 57, 18, tk === room.current ? "#ffd866" : "#10121a"); R(x + 2, y + 2, 53, 14, s ? STANCE[s.stance] : "#3a4060");
    ctx.font = FONT(10, 1); ctx.textAlign = "center"; ctx.fillStyle = s ? "#10121a" : "#9aa0b5"; ctx.fillText(tk, x + 28, y + 13);
  });
}

function frame(now) {
  const dt = Math.min(.1, (now - last) / 1000); last = now;
  const r = cv.getBoundingClientRect(), dpr = window.devicePixelRatio || 1, cw = Math.max(2, Math.round((r.width - 6) * dpr));
  if (cv.width !== cw) { cv.width = cw; cv.height = Math.round(cw * H / W); bgDirty = true; }
  ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.imageSmoothingEnabled = false;
  if (!state) { ctx.fillStyle = "#0b0c12"; ctx.fillRect(0, 0, cv.width, cv.height); return requestAnimationFrame(frame); }
  if (bgDirty) renderStatic();
  const k = cv.width / W, sx = now < shakeUntil ? (Math.random() - .5) * 8 : 0, sy = now < shakeUntil ? (Math.random() - .5) * 8 : 0;
  ctx.fillStyle = "#0b0c12"; ctx.fillRect(0, 0, cv.width, cv.height); ctx.drawImage(bg, Math.round(sx * k), Math.round(sy * k));
  ctx.setTransform(k, 0, 0, k, sx * k, sy * k);
  state.now += dt; moveStaff(dt); moveOwner(dt); findNear();
  state.rooms.forEach((room, ri) => drawRoomLive(room, ri, now));
  const items = [], labels = [];
  state.rooms.forEach((room, ri) => room.people.forEach((s, kk) => {
    const p = people[s.id]; if (!p) return;
    const wx = ri * RW + DESKS[kk][0], wy = DESKS[kk][1], seated = !p.walking && p.place === "desk", busy = seated && !/waiting|coffee/.test(p.activity || "");
    items.push({ y: wy - 6, draw: () => drawChair(wx, wy) });
    items.push({ y: wy + 14, draw: () => drawDesk(wx, wy, kk, busy, now, room.color) });
    if (p.gone) return;
    const flinch = state.now < p.flinchUntil || now < p.flinchLocal;
    items.push({ y: p.y, draw: () => drawPerson(p, ri * RW + p.x, p.y, now, { shirt: SHIRT[p.role], tie: p.role === "md", typing: busy, flinch, red: p.red }) });
    labels.push(() => drawLabel(ri * RW + p.x, p.y + (seated ? 36 : 0), p.shame ? `${p.name} shamed ${p.shame}` : p.name, p.shame ? "rgba(120,18,18,.95)" : null, p.shame ? "#ffd0d0" : null));
  }));
  items.push({ y: owner.y, draw: () => drawPerson(owner, owner.x, owner.y, now, { shirt: SHIRT.you, swing: owner.swing > 0, crown: true }) });
  items.sort((a, b) => a.y - b.y).forEach(i => i.draw());
  labels.forEach(l => l()); drawLabel(owner.x, owner.y, "YOU", "#ffd866", "#10121a");
  state.rooms.forEach(room => {
    const talk = room.people.map(s => people[s.id]).filter(p => p && !p.gone && p.bubble && state.now - p.bubbleAt < 7).sort((a, b) => b.bubbleAt - a.bubbleAt)[0];
    if (talk) drawBubble(talk, SHIRT[talk.role]);
  });
  if (near && !screenId) {
    const wx = near.room * RW + near.x, top = near.y - 47, bot = near.y + 3, c = "#ffd866";
    for (const [x0, x1] of [[wx - 16, wx - 16], [wx + 10, wx + 14]]) { R(x0, top, 6, 2, c); R(x1, top, 2, 6, c); R(x0, bot - 2, 6, 2, c); R(x1, bot - 6, 2, 6, c); }
    ctx.font = FONT(10, 1); ctx.textAlign = "center";
    const label = "E screen · F hit", tw = ctx.measureText(label).width + 10, bx = Math.max(4, Math.min(W - tw - 4, owner.x - tw / 2)), by = owner.y > H - 76 ? owner.y - 66 : owner.y + 20;
    R(bx - 1, by - 1, tw + 2, 17, c); R(bx, by, tw, 15, "#10121a"); ctx.fillStyle = c; ctx.fillText(label, bx + tw / 2, by + 11);
  }
  drawFx(now);
  requestAnimationFrame(frame);
}

// ---- hitting and screens ----
async function hit(p) {
  if (!p || p.gone) return;
  const wx = p.room * RW + p.x;
  owner.swing = .25; p.flinchLocal = performance.now() + 1400; shakeUntil = performance.now() + 170; burst(wx, p.y - 26); sfx.hit();
  try {
    const r = await (await fetch("/api/hit", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id: p.id }) })).json();
    if (!r.ok) return;
    if (r.line) { p.bubble = r.line; p.bubbleAt = state.now; }
    p.shame = r.shame;
    if (r.fired) { p.out = true; floater(wx, p.y - 8, "FIRED", "#ff4d4d", { size: 26, rise: 12, life: 2600 }); sfx.fired(); }
    else if (r.shamed) { floater(wx + (owner.x > wx ? -56 : 56), p.y - 20, `STRIKE ${r.shame}/${state.strikes}`, "#ff8a8a", { size: 14, rise: 22 }); sfx.shame(); }   // on the side you are not standing
    else if (r.line) { floater(wx + (owner.x > wx ? -26 : 26), p.y - 28, "?!", "#ffd866", { size: 16, rise: 20 }); sfx.ok(); }
  } catch (e) { /* server away: the flinch still plays */ }
}
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
function renderScreen() {
  const box = document.getElementById("screen"), p = screenId && people[screenId];
  box.hidden = !p; if (!p) return;
  const sc = p.screen;
  document.getElementById("scTitle").textContent = sc.title + (sc.ticker ? " · " + sc.ticker : "");
  document.getElementById("scMeta").replaceChildren(`${p.activity} · score `, el("b", p.score < 0 ? "down" : "up", p.scoreText || "n/a"), p.red ? " · underperforming" : "",
    p.shame ? ` · strike ${p.shame} of ${state.strikes}` : "", p.hires ? ` · hire no. ${p.hires + 1} at this desk` : "");
  const ch = document.getElementById("scChart"); ch.hidden = !sc.chart;
  if (sc.chart) { const c = ch.getContext("2d"); c.clearRect(0, 0, ch.width, ch.height); spark(c, sc.chart, 10, 10, ch.width - 20, ch.height - 20, 2.5); }
  document.getElementById("scLines").replaceChildren(...sc.lines.map(l => el("li", "", l)));
  document.getElementById("scRows").replaceChildren(...sc.rows.map(([a, b]) => { const tr = el("tr"); tr.append(el("td", "", a), el("td", "", b)); return tr; }));
}
const closeScreen = () => { screenId = null; renderScreen(); };
document.getElementById("scClose").onclick = closeScreen;

function setMute(m) { muted = m; localStorage.setItem("ff_mute", m ? "1" : "0"); document.getElementById("snd").textContent = m ? "sound off" : "sound on"; }
window.addEventListener("keydown", ev => {
  if (ev.metaKey || ev.ctrlKey || ev.altKey) return;
  const k = ev.key.toLowerCase(); unlock();
  if (["arrowup", "arrowdown", "arrowleft", "arrowright", " "].includes(k)) ev.preventDefault();
  if (k === "escape") return closeScreen();
  if (ev.repeat && "efhm".includes(k)) return;
  if (k === "m") return setMute(!muted);
  if (k === "h") return document.body.classList.toggle("cinema");
  if (k === "e") { screenId = screenId ? null : near && near.id; if (screenId) sfx.open(); keys.clear(); return renderScreen(); }
  if (screenId) return;
  if (k === "f") return hit(near);
  keys.add(k);
});
window.addEventListener("keyup", ev => keys.delete(ev.key.toLowerCase()));
window.addEventListener("blur", () => keys.clear());
window.addEventListener("pointerdown", unlock);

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
    } else d.append(el("div", "none", room.pass && !["researching", "debating"].includes(room.phase) ? "Flat: no long or short calls." : "Flat until the first trading pass."));
    box.append(d);
  });
  if (f.fills.length) {
    const fl = el("div", "fills"); fl.append(el("h3", "", "Latest paper fills"));
    [...f.fills].reverse().slice(0, 8).forEach(x => fl.append(el("div", "", `${x.who || "desk"} ${x.side} ${Math.abs(x.qty).toLocaleString()} ${x.ticker} @ ${x.price.toFixed(2)}`)));
    box.append(fl);
  }
}
function renderDesks() {
  const box = document.getElementById("book"); box.replaceChildren();
  const all = state.rooms.flatMap(room => room.people.map(p => ({ p, room })));
  all.sort((a, b) => (b.p.red - a.p.red) || (b.p.shame - a.p.shame) || (a.p.score - b.p.score));
  all.forEach(({ p, room }) => {
    const d = el("div", "dk"), x = el("span", "x"); d.style.setProperty("--c", room.color);
    x.append(el("b", "", "■".repeat(p.shame)), "■".repeat(Math.max(0, state.strikes - p.shame)));
    d.append(el("i", p.red ? "rd" : ""), el("span", "n", p.name), el("span", "r", `${p.title}, ${room.name}${p.hires ? ` · hire ${p.hires + 1}` : ""}`), x, el("span", "s " + (p.score < 0 ? "down" : "up"), p.score_text));
    box.append(d);
  });
  box.append(el("div", "fills", `Red square: underperforming, so a hit counts. ${state.strikes} strikes and the desk gets a new hire, who inherits the same book.`));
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
function renderTape() {
  const one = () => state.tape.map(x => { const s = el("span", "tk"); s.append(x.t === "SPY" ? "S&P 500 ETF " : x.t + " ", el("b", "", x.last.toFixed(2)), " ", el("span", x.day < 0 ? "down" : "up", (x.day < 0 ? "▼" : "▲") + Math.abs(x.day * 100).toFixed(2) + "%")); return s; });
  document.getElementById("tape").replaceChildren(...one(), ...one());      // two copies, so the loop has no seam
}
function flash(id, text) { const e = document.getElementById(id); if (e.textContent !== text) { e.textContent = text; e.classList.remove("flash"); void e.offsetWidth; e.classList.add("flash"); } }
function once(key, value, fn) { const v = JSON.stringify(value); if (sig[key] !== v) { sig[key] = v; fn(); } }
document.getElementById("tabBook").onclick = () => { rail = "book"; sig.rail = null; paint(); };
document.getElementById("tabDesks").onclick = () => { rail = "desks"; sig.rail = null; paint(); };

function paint() {
  const s = state, f = s.fund;
  document.getElementById("loading").hidden = !s.loading;
  flash("aum", usd(f.aum)); flash("pnl", usd(f.pnl, true)); document.getElementById("pnl").className = (f.pnl < 0 ? "down" : "up") + (document.getElementById("pnl").classList.contains("flash") ? " flash" : "");
  const mode = document.getElementById("mode"); mode.textContent = s.claude ? "Claude on" : "rules desk"; mode.className = "tag" + (s.claude ? " on" : "");
  once("eq", f.history, () => { const c = document.getElementById("eq"), g = c.getContext("2d"), v = f.history.map(h => h[1]); g.clearRect(0, 0, c.width, c.height); spark(g, v.length > 1 ? v : [f.start, f.start], 6, 8, c.width - 12, c.height - 16, 3, f.pnl < 0 ? "#ff6b6b" : "#4cd08a"); });
  once("tape", s.tape, () => { if (s.tape.length) renderTape(); });
  document.getElementById("asof").textContent = s.market ? `marked ${s.market.as_of.slice(5)} · called ${s.market.decided_on.slice(5)}` : (s.error ? "data error" : "");
  document.getElementById("tabBook").className = rail === "book" ? "on" : ""; document.getElementById("tabDesks").className = rail === "desks" ? "on" : "";
  if (rail === "book") once("rail", ["b", f.rooms, f.fills.length && f.fills[f.fills.length - 1].t, s.rooms.map(r => r.phase)], renderBook);
  else once("rail", ["d", s.rooms.map(r => r.people.map(p => [p.name, p.shame, p.score_text, p.red, p.hires]))], renderDesks);
  once("feed", [s.feed.length && s.feed[s.feed.length - 1].t, Math.floor(s.now / 5)], renderFeed);
  renderScreen();
}
async function poll() {
  try {
    const s = await (await fetch("/api/state")).json(); state = s; sync();
    const fills = s.fund.fills, newest = fills.length ? fills[fills.length - 1].t : 0;
    const stack = {};
    if (lastFill !== null) fills.filter(f => f.t > lastFill).forEach((f, i) => {      // each fill prints beside the pit, clear of the speech bubbles: longs left, shorts right
      const ri = s.rooms.findIndex(r => r.id === f.room), short = s.rooms[ri].people.some(q => q.role === "short" && q.name === f.who);
      const n = stack[f.room + short] = (stack[f.room + short] || 0) + 1;
      floater(ri * RW + (short ? 352 : 48), 687 - n * 15, `${f.qty > 0 ? "+" : ""}${f.qty.toLocaleString()} ${f.ticker}`, f.qty > 0 ? "#4cd08a" : "#ff8a8a", { delay: i * 160, life: 2800, rise: 12 }); sfx.fill(i * .16);
    });
    lastFill = newest;
    paint();
  } catch (e) { /* server restarting: keep the last picture */ }
  setTimeout(poll, 1000);
}

// ---- fit the canvas to the space it has, keeping 1200:720 ----
function fit() {
  const box = cv.parentElement, stacked = matchMedia("(max-width: 980px)").matches;
  const s = Math.max(.2, Math.min(box.clientWidth / W, stacked || box.clientHeight < 200 ? 9 : box.clientHeight / H));
  cv.style.width = Math.floor(W * s) + "px"; cv.style.height = Math.floor(W * s * H / W) + "px";
}
new ResizeObserver(fit).observe(cv.parentElement); fit();

function at(ev) {
  const r = cv.getBoundingClientRect(), x = (ev.clientX - r.left) / r.width * W, y = (ev.clientY - r.top) / r.height * H;
  return Object.values(people).find(p => !p.gone && Math.abs(p.room * RW + p.x - x) < 14 && y > p.y - 46 && y < p.y + 16);
}
cv.onclick = ev => { if (state && !screenId) hit(at(ev)); };
cv.onmousemove = ev => {
  const tip = document.getElementById("tip"), p = state && at(ev);
  if (!p) { tip.hidden = true; return; }
  tip.replaceChildren(el("b", "", p.name), ` · ${p.title} · ${p.activity} · ${p.scoreText || ""}`);
  const fr = cv.parentElement.getBoundingClientRect(); tip.style.left = Math.max(0, Math.min(ev.clientX - fr.left + 14, fr.width - 380)) + "px"; tip.style.top = ev.clientY - fr.top + 14 + "px"; tip.hidden = false;
};
cv.onmouseleave = () => { document.getElementById("tip").hidden = true; };
setMute(muted); poll(); requestAnimationFrame(frame);
