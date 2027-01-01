// Fund Floor in first person. Reads the floor's state once a second, as the 2D floor does, and draws the same
// office in 3D. No number is made up here: prices, scores, fills and backtests all come from the server, or on a
// website with no server, from a session recorded from one (net.js).
import * as THREE from "../vendor/three.module.min.js";
import * as L from "./layout.js";
import * as D from "./boards.js";
import * as UI from "./ui.js";
import * as Net from "./net.js";
import { buildWorld } from "./world.js";
import { Staff } from "./staff.js";
import { Fx } from "./fx.js";
import { sfx, unlock, isMuted, setMute } from "./audio.js";

const { S, RW } = L, canvas = document.getElementById("view");
const REACH = 2.5, READ = 9, BODY = 9;         // punch reach and reading distance in metres; the owner's radius in floor pixels

let renderer;
try { renderer = new THREE.WebGLRenderer({ canvas, antialias: true, powerPreference: "high-performance" }); }
catch (e) { UI.status("This browser could not start WebGL, so the 3D floor cannot be drawn. The 2D view still works.", true); throw e; }
renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.PCFSoftShadowMap;
renderer.toneMapping = THREE.ACESFilmicToneMapping; renderer.toneMappingExposure = 1.22; renderer.autoClear = false; renderer.info.autoReset = false;
const scene = new THREE.Scene(); scene.background = new THREE.Color("#0b0c12"); scene.fog = new THREE.Fog("#0b0c12", 20, 70);
const camera = new THREE.PerspectiveCamera(72, 1, .08, 90); camera.rotation.order = "YXZ";

// ---- the owner's hands, drawn over the room so they never poke through a wall ----
const handScene = new THREE.Scene(), handCam = new THREE.PerspectiveCamera(52, 1, .01, 10);
handScene.add(new THREE.HemisphereLight(0xffffff, 0x50506a, 1.5)); { const d = new THREE.DirectionalLight(0xfff1d8, 1.5); d.position.set(.4, 2, 1.2); handScene.add(d); }
const hands = [-1, 1].map(side => {             // a yellow sleeve, a white cuff and a fist. Local +z runs from the fist back to the elbow.
  const g = new THREE.Group(), part = (w, h, d, x, y, z, c) => { const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), new THREE.MeshLambertMaterial({ color: c })); m.position.set(x, y, z); g.add(m); };
  part(.105, .105, .56, 0, 0, .37, "#ffd866"); part(.115, .115, .05, 0, 0, .085, "#e8e4d8"); part(.11, .1, .12, 0, 0, 0, "#f2c9a0"); part(.035, .05, .09, -side * .07, .01, .01, "#d9a273");
  handScene.add(g); return { g, side, punch: 1, elbow: new THREE.Vector3() };
});
let nextHand = 1;

const fx = new Fx(scene), staff = new Staff(scene, fx);
const player = { x: 200, y: 600, yaw: 0, pitch: -.04, vx: 0, vy: 0, step: 0, moving: false, stride: 0 };
const keys = new Set(), sig = {};
let state = null, world = null, boxes = [], serverNow = 0, lastOk = 0, everOk = false, lastFill = null, aim = null, shakeUntil = 0, swingAt = -9;
// The risk officer and the idea lab speak in the feed but have no desk. The feed only holds about a minute, so
// their lines are kept here while the page is open (newest first) and each new one is shown on screen.
const VOICES = ["Risk", "Quant", "Skeptic"], heard = new Set(); let voices = [], firstFeed = true, loop = 0;
let locked = false, everLocked = false, refused = false, lastLockFail = 0, quietFails = 0, drag = null, showPerf = false, started = false;
const perf = { fps: 60, work: 0, frames: 0, since: performance.now(), calls: 0, tris: 0, dpr: Math.min(2, window.devicePixelRatio || 1), slow: 0 };

function resize() {
  const w = window.innerWidth, h = window.innerHeight;
  renderer.setPixelRatio(perf.dpr); renderer.setSize(w, h, false);
  camera.aspect = handCam.aspect = w / Math.max(1, h); camera.updateProjectionMatrix(); handCam.updateProjectionMatrix();
}
window.addEventListener("resize", resize); resize();

// ---- data ----
function once(key, value, fn) { const v = JSON.stringify(value); if (sig[key] !== v) { sig[key] = v; fn(); } }
function build(rooms) {
  world = buildWorld(scene, renderer, rooms); boxes = L.colliders(rooms.length);
  renderer.compile(scene, camera);
}
function refresh() {
  const rooms = state.rooms, fund = state.fund || {}, fills = Array.isArray(fund.fills) ? fund.fills : [];
  rooms.forEach((room, ri) => {
    const R = world.rooms[ri], book = fund.rooms && fund.rooms[room.id];
    (room.people || []).slice(0, 5).forEach((p, k) => once(`mon${ri}.${k}`, p.screen, () => { D.drawMonitor(R.monitors[k].c, 384, 240, p); R.monitors[k].dirty(); }));
    const stances = (room.tickers || []).map(t => room.theses && room.theses[t] && room.theses[t].stance);
    for (const k of [2, 3]) once(`grid${ri}.${k}`, [room.name, room.tickers, room.sparks, stances], () => { D.drawTapeGrid(R.grids[k].c, 384, 240, room); R.grids[k].dirty(); });
    once(`board${ri}`, D.boardPick(room), () => { D.drawWhiteboard(R.board.c, 1232, 400, room); R.board.dirty(); });
    once(`sign${ri}`, [room.name, room.color, room.phase, book && book.pnl], () => { D.drawSign(R.sign.c, 768, 200, room, book); R.sign.dirty(); });
    const mine = fills.filter(f => f && f.room === room.id);
    once(`pit${ri}`, [room.name, room.phase, room.current, room.tickers, stances, room.targets, mine.slice(-2)], () => { D.drawPit(R.pit.c, 928, 200, room, mine); R.pit.dirty(); });
    once(`strat${ri}`, [room.name, room.color, room.style, room.strategy, room.strategies, room.next_strategy, room.next_strategy_from, room.backtest, room.backtest_status], () => { D.drawStrategy(R.strat.c, 1512, 640, room); R.strat.dirty(); });
    once(`risk${ri}`, [room.name, room.color, "risk" in room, room.risk], () => { D.drawRisk(R.risk.c, 846, 600, room); R.risk.dirty(); });
  });
  once("lab", ["lab" in state, state.lab], () => { D.drawLab(world.lab.c, 846, 600, state.lab, "lab" in state); world.lab.dirty(); });
  once("tape", state.tape, () => world.ticker.set(state.tape));
  const d = new Date();
  once("clock", [d.getHours(), d.getMinutes()], () => world.rooms.forEach(R => { D.drawClock(R.clock.c, 96, d); R.clock.dirty(); }));
}
function onState(s) {
  if (!s || !Array.isArray(s.rooms) || !s.rooms.length) throw new Error("the server sent no rooms");
  s.rooms = s.rooms.slice(0, 3);
  if (!world) build(s.rooms);
  if (s.rooms.length !== world.nr) s.rooms = s.rooms.slice(0, world.nr);
  state = s; serverNow = D.num(s.now) ? s.now : Date.now() / 1000;
  if (loop !== Net.loops) { loop = Net.loops; heard.clear(); voices = []; firstFeed = true; lastFill = null; }   // a recording started over: its lines and fills are new again
  staff.sync(s.rooms, s.strikes || 3);
  const fills = s.fund && Array.isArray(s.fund.fills) ? s.fund.fills : [], newest = fills.length ? fills[fills.length - 1].t : 0, stack = {};
  if (lastFill !== null) fills.filter(f => f.t > lastFill).forEach((f, i) => {            // each fill pops up over the pit: longs on the left, shorts on the right
    const ri = s.rooms.findIndex(r => r.id === f.room); if (ri < 0) return;
    const short = (s.rooms[ri].people || []).some(q => q.role === "short" && q.name === f.who), n = stack[f.room + short] = (stack[f.room + short] || 0) + 1;
    fx.word((ri * RW + (short ? 262 : 138)) * S, 1.5 + n * .34, 624 * S, `${f.qty > 0 ? "+" : ""}${D.num(f.qty) ? f.qty.toLocaleString("en-US") : "?"} ${D.str(f.ticker)}`, f.qty > 0 ? "#4cd08a" : "#ff8a8a", { delay: i * 160, life: 3200, rise: .5, size: 60 });
    sfx.fill(i * .16);
  });
  lastFill = newest;
  for (const f of Array.isArray(s.feed) ? s.feed : []) {
    if (!f || !VOICES.includes(f.who) || typeof f.text !== "string") continue;
    const k = `${f.t}|${f.who}|${f.text}`; if (heard.has(k)) continue;
    heard.add(k); voices.unshift(f);
    if (!firstFeed || serverNow - f.t < 20) { UI.voice(f); if (started) sfx.pick(); }           // lines already old when the page opened are kept, not announced
  }
  firstFeed = false; if (voices.length > 30) voices.length = 30;
  refresh(); UI.hud(s); UI.setState(s, voices);
}
async function poll() {
  try {
    onState(await Net.state()); lastOk = performance.now();
    if (!everOk) { everOk = true; UI.status(Net.mode === "demo" ? "Your punches stay in your browser. Click to walk in." : "The floor is open. Click to walk in."); }
  } catch (e) {
    if (!everOk) UI.status("Cannot reach the floor's server yet. Trying again every second…", true);
    else if (e && !/abort|fetch|network|HTTP/i.test(String(e))) console.error(e);
  }
  setTimeout(poll, 1000);
}

// ---- what the crosshair is on ----
function rayBox(o, d, min, max) {
  let t0 = 0, t1 = Infinity;
  for (let i = 0; i < 3; i++) {
    if (Math.abs(d[i]) < 1e-9) { if (o[i] < min[i] || o[i] > max[i]) return null; continue; }
    let a = (min[i] - o[i]) / d[i], b = (max[i] - o[i]) / d[i]; if (a > b) [a, b] = [b, a];
    t0 = Math.max(t0, a); t1 = Math.min(t1, b); if (t0 > t1) return null;
  }
  return t0;
}
const dirV = new THREE.Vector3();
function findAim() {
  aim = null; if (!world || !state) return;
  camera.getWorldDirection(dirV);
  const o = [camera.position.x, camera.position.y, camera.position.z], d = [dirV.x, dirV.y, dirV.z];
  let best = READ, soft = null, softA = .11;
  for (const p of staff.list) {
    if (p.gone || p.out || !p.s) continue;
    const x = p.wx, z = p.wz, h = p.height, t = rayBox(o, d, [x - .36, 0, z - .36], [x + .36, h + .08, z + .36]);
    if (t != null && t < best) { best = t; aim = { kind: "person", p, dist: t }; }
    const vx = x - o[0], vy = h * .62 - o[1], vz = z - o[2], len = Math.hypot(vx, vy, vz);      // a near miss still counts when you are close
    if (len < 4.5) { const a = Math.acos(Math.min(1, (vx * d[0] + vy * d[1] + vz * d[2]) / len)); if (a < softA) { softA = a; soft = { kind: "person", p, dist: len }; } }
  }
  for (const tg of world.targets) {
    const t = rayBox(o, d, tg.min, tg.max);
    if (t == null || t >= best) continue;
    if (tg.kind === "monitor") { const p = staff.at(tg.ri, tg.k); if (p && p.s) { best = t; aim = { kind: "monitor", p, dist: t }; } }
    else { best = t; aim = { kind: tg.kind, ri: tg.ri, dist: t }; }               // a board on the front wall: strategy, risk or lab
  }
  if ((!aim || !aim.p) && soft && (!aim || soft.dist < aim.dist)) aim = soft;
  if (aim && aim.p) aim.reach = Math.hypot(aim.p.wx - o[0], aim.p.wz - o[2]) <= REACH;
}
function showPrompt() {
  if (!aim || UI.isOpen() || !started) return UI.prompt(null, "", false, false);
  if (aim.kind === "strategy") return UI.prompt("Strategy", "E open", false, true);
  if (aim.kind === "risk") return UI.prompt("Risk officer", "E open", false, true);
  if (aim.kind === "lab") return UI.prompt("Idea lab", "E open", false, true);
  const s = aim.p.s;
  if (aim.kind === "monitor") return UI.prompt(`${s.name}'s screen`, "E read", !!s.red, true);
  UI.prompt(`${s.name} · ${s.title}` + (s.red ? " · underperforming" : ""), aim.reach ? "E read · click punch" : "E read", !!s.red, true);
}

// ---- punching and reading ----
async function hit(p) {
  const t = performance.now();
  p.flinchLocal = t / 1000 + 1.4; shakeUntil = t + 170; fx.burst(p.wx, p.height * .72, p.wz); sfx.hit();
  // words pop up a step toward the owner at face height, so they are in view even from arm's length
  const dx = camera.position.x - p.wx, dz = camera.position.z - p.wz, dl = Math.hypot(dx, dz) || 1, wx = p.wx + dx / dl * .35, wz = p.wz + dz / dl * .35, up = p.height - .2;
  try {
    const r = await Net.hit(p.id);
    if (!r.ok) return;
    if (r.line && p.s) { p.s.bubble = r.line; p.s.bubble_at = serverNow; }
    if (p.s && D.num(r.shame)) { p.s.shame = r.shame; p.sync(p.s, state.strikes || 3, fx); }
    if (r.fired) { p.out = true; fx.word(wx, up, wz, "FIRED", "#ff4d4d", { size: 84, rise: .3, life: 2800, scale: 1.5 }); sfx.fired(); }
    else if (r.shamed) { fx.word(wx, up, wz, `STRIKE ${r.shame}/${state.strikes}`, "#ff8a8a", { size: 62, rise: .5, life: 2000 }); sfx.shame(); }
    else if (r.line) { fx.word(wx, up, wz, "?!", "#ffd866", { size: 76, rise: .45 }); sfx.ok(); }
  } catch (e) { fx.word(wx, up, wz, "NO ANSWER FROM SERVER", "#9aa0b5", { size: 30, rise: .3 }); }   // server away: the flinch still plays
}
function punch() {
  const t = performance.now() / 1000;
  if (UI.isOpen() || !started || t - swingAt < .3) return;
  swingAt = t; hands[nextHand].punch = 0; nextHand = 1 - nextHand;
  if (aim && aim.kind === "person" && aim.reach) hit(aim.p); else sfx.swing();
}
function interact() {
  if (UI.isOpen()) return UI.closeAll();
  if (!aim) return;
  keys.clear();
  if (aim.kind === "strategy") UI.openStrategy(aim.ri); else if (aim.kind === "risk" || aim.kind === "lab") UI.openInfo(aim.kind, aim.ri); else UI.openScreen(aim.p.id);
}

// ---- input ----
function look(dx, dy) {
  if (UI.isOpen()) return;
  player.yaw -= dx * .0023; player.pitch = Math.max(-1.45, Math.min(1.45, player.pitch - dy * .0023));
}
const NO_CAPTURE = "No mouse capture here: drag to look, click to punch.";
function lockFailed() {
  const t = performance.now(); if (t - lastLockFail < 300) return; lastLockFail = t;
  if (!everLocked) { refused = true; UI.hint(NO_CAPTURE); }
  else UI.hint("Click once more to look around.");
}
function askLock() {
  if (locked || refused) return;
  try { const p = canvas.requestPointerLock(); if (p && p.catch) p.catch(lockFailed); } catch (e) { lockFailed(); }
  // Some embedded browsers neither capture the mouse nor report an error. Two clicks that capture nothing, or a
  // capture that is dropped at once, and the page stops asking: from then on drag looks and click punches.
  setTimeout(() => { if (!locked && !refused && ++quietFails >= 2) { refused = true; UI.hint(NO_CAPTURE); } }, 600);
}
document.addEventListener("pointerlockerror", lockFailed);
document.addEventListener("pointerlockchange", () => {
  locked = document.pointerLockElement === canvas;
  if (locked) { everLocked = true; UI.hint(""); setTimeout(() => { if (locked) quietFails = 0; }, 1500); }
  else { if (UI.isOpen()) UI.closeAll(); keys.clear(); if (started && !refused) UI.hint("Click to look around again.", 4000); }
});
// The card at the door starts the floor. H brings the same card back as the list of keys, and a click on it goes back in.
function start() {
  if (started) { if (UI.isOpen()) UI.closeAll(); askLock(); return; }
  started = true; UI.started(true); unlock(); askLock();
}
document.getElementById("start").addEventListener("click", ev => { if (ev.target.tagName !== "A") start(); });
canvas.addEventListener("mousedown", ev => {
  if (ev.button !== 0) return; unlock();
  if (locked) return punch();
  drag = { x: ev.clientX, y: ev.clientY, moved: 0 };
});
window.addEventListener("mousemove", ev => {
  if (locked) return look(ev.movementX, ev.movementY);
  if (!drag) return;
  const dx = ev.clientX - drag.x, dy = ev.clientY - drag.y; drag.x = ev.clientX; drag.y = ev.clientY; drag.moved += Math.abs(dx) + Math.abs(dy);
  look(dx * 1.6, dy * 1.6);
});
window.addEventListener("mouseup", () => {
  if (!drag) return; const click = drag.moved < 6; drag = null;
  if (click && started && !UI.isOpen()) { if (refused) punch(); else askLock(); }
});
window.addEventListener("wheel", ev => { if (UI.isOpen()) UI.wheel(ev.deltaY); }, { passive: true });
window.addEventListener("keydown", ev => {
  if (ev.metaKey || ev.ctrlKey || ev.altKey) return;
  const k = ev.key.toLowerCase(); unlock();
  if (["arrowup", "arrowdown", "arrowleft", "arrowright", " ", "pageup", "pagedown", "backspace"].includes(k)) ev.preventDefault();
  if (!started) { if (k === "enter" || k === " ") start(); return; }
  if (k === "escape") return UI.closeAll();
  if (k === "m" && !ev.repeat) { setMute(!isMuted()); return UI.sound(!isMuted(), true); }
  if (UI.isOpen()) { if (!ev.repeat || k.startsWith("arrow") || k.startsWith("page")) UI.key(k); return; }
  if (ev.repeat && "efph".includes(k)) return;
  if (k === "e") return interact();
  if (k === "h") { keys.clear(); return UI.toggleHelp(); }
  if (k === "p") { showPerf = !showPerf; if (!showPerf) UI.perf(""); return; }
  if (k === "f") return punch();
  keys.add(k);
});
window.addEventListener("keyup", ev => keys.delete(ev.key.toLowerCase()));
window.addEventListener("blur", () => { keys.clear(); drag = null; });

// ---- moving the owner ----
const down = (...names) => names.some(n => keys.has(n));
function movePlayer(dt) {
  if (UI.isOpen() || !started) { player.vx = player.vy = 0; player.moving = false; return; }
  const turn = (down("arrowright") ? 1 : 0) - (down("arrowleft") ? 1 : 0); player.yaw -= turn * dt * 2.2;
  const f = (down("w", "arrowup") ? 1 : 0) - (down("s", "arrowdown") ? 1 : 0), r = (down("d") ? 1 : 0) - (down("a") ? 1 : 0);
  const sin = Math.sin(player.yaw), cos = Math.cos(player.yaw);
  let wx = -sin * f + cos * r, wy = -cos * f - sin * r; const n = Math.hypot(wx, wy), speed = down("shift") ? 235 : 150;
  if (n > 0) { wx = wx / n * speed; wy = wy / n * speed; }
  const k = Math.min(1, dt * 12); player.vx += (wx - player.vx) * k; player.vy += (wy - player.vy) * k;
  const nx = player.x + player.vx * dt, ny = player.y + player.vy * dt;
  if (!L.hits(boxes, nx, player.y, BODY)) player.x = nx; else player.vx = 0;
  if (!L.hits(boxes, player.x, ny, BODY)) player.y = ny; else player.vy = 0;
  for (const p of staff.list) {                     // people are solid too: step around them
    if (p.gone) continue;
    const dx = player.x - (p.ri * RW + p.x), dy = player.y - p.y, d = Math.hypot(dx, dy), min = BODY + 9;
    if (d < min && d > .01) { const px = player.x + dx / d * (min - d), py = player.y + dy / d * (min - d); if (!L.hits(boxes, px, py, BODY)) { player.x = px; player.y = py; } }
  }
  const v = Math.hypot(player.vx, player.vy); player.moving = v > 20;
  if (player.moving) {
    player.step += dt * v / 26; player.stride += dt * v * S;
    if (player.stride > .85) { player.stride = 0; sfx.step(Math.floor(player.step) % 2); }
  }
}
function placeCamera(now) {
  const bob = player.moving ? Math.sin(player.step) * .028 : 0, shake = now < shakeUntil ? .012 : 0;
  camera.position.set(player.x * S, L.EYE + bob, player.y * S);
  camera.rotation.set(player.pitch + (Math.random() - .5) * shake, player.yaw + (Math.random() - .5) * shake, 0);
}
function poseHands(dt) {
  for (const h of hands) {
    h.punch = Math.min(1, h.punch + dt / .27);
    const ext = Math.sin(h.punch * Math.PI) ** .7, sway = player.moving ? Math.sin(player.step + (h.side > 0 ? 0 : Math.PI)) : 0, low = player.pitch * .05;
    h.g.position.set(h.side * (.3 - ext * .26), -.4 + ext * .32 + sway * .014 + low, -.96 - ext * .36 + Math.abs(sway) * .012);
    h.elbow.set(h.side * (.58 - ext * .26), -.74 + ext * .24 + low, -.46 - ext * .18); h.g.lookAt(h.elbow);
    h.g.visible = !UI.isOpen();
  }
}

// ---- the frame ----
let last = performance.now();
function frame(now) {
  requestAnimationFrame(frame);
  const dt = Math.min(.1, (now - last) / 1000), t = now / 1000; last = now;
  if (world && state) {
    serverNow += dt;
    movePlayer(dt); placeCamera(now);
    const doors = staff.update(dt, t, serverNow, camera.position, world.nr);
    world.tick(dt, t, state.rooms, doors);
    findAim(); showPrompt(); fx.update(now, camera.position); poseHands(dt);
    const ri = Math.max(0, Math.min(world.nr - 1, Math.floor(player.x / RW))), room = state.rooms[ri];
    const entered = started && frame.ri !== ri;                       // the room's name shows for a moment when the owner walks into it
    if (entered || frame.tick !== Math.floor(t)) {
      if (entered) frame.ri = ri; frame.tick = Math.floor(t);
      UI.where(room, room && state.fund && state.fund.rooms && state.fund.rooms[room.id], entered);
    }
    const stale = (now - lastOk) / 1000;
    UI.banner(stale > 3 ? `The server is not answering. Showing the last data, ${Math.round(stale)} seconds old. Still trying…`
      : state.loading ? "Staff are arriving… the server is still loading prices" : state.error ? "The server reported a data error. Prices may be stale." : "", stale <= 3);
  }
  renderer.info.reset(); renderer.clear(); renderer.render(scene, camera);
  if (started) { renderer.clearDepth(); renderer.render(handScene, handCam); }
  perf.work += (performance.now() - now - perf.work) * .1;                 // rough milliseconds of our own work per frame
  // ---- frame rate: measured, and the resolution is lowered a step if the machine cannot hold 50 ----
  perf.frames++;
  if (now - perf.since >= 1000) {
    perf.fps = perf.frames * 1000 / (now - perf.since); perf.frames = 0; perf.since = now; perf.calls = renderer.info.render.calls; perf.tris = renderer.info.render.triangles;
    // a tab the browser has throttled reports a few frames a second while doing almost no work: that is not a slow machine
    perf.slow = perf.fps < 48 && !document.hidden && (perf.fps >= 12 || perf.work > 20) ? perf.slow + 1 : 0;
    if (perf.slow >= 3 && perf.dpr > 1) { perf.dpr = Math.max(1, perf.dpr - .25); perf.slow = 0; resize(); }
    else if (perf.slow >= 3 && world && world.lights.sun.castShadow) { world.lights.sun.castShadow = false; perf.slow = 0; }      // last resort: no shadows
    if (showPerf) UI.perf(`${perf.fps.toFixed(0)} fps · ${perf.calls} draws · ${(perf.tris / 1000).toFixed(0)}k tris · x${perf.dpr.toFixed(2)}${world && !world.lights.sun.castShadow ? " · no shadows" : ""}`);
  }
}

window.__ff = { player, staff, perf, camera, renderer, get state() { return state; }, get world() { return world; }, get aim() { return aim; }, get locked() { return locked; }, start, punch, interact, UI, get voices() { return voices; }, Net };
requestAnimationFrame(frame);
Net.init().then(() => { UI.mode(Net.mode, Net.session); poll(); }, e => UI.status("The recorded session could not be loaded: " + (e && e.message || e), true));
