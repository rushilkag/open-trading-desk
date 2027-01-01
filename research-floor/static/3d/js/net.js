// Where the floor's data comes from.
//   live  the fund's own server: /api/state once a second, punches and strategy picks posted back to it.
//   demo  a plain website with no server behind it. A session recorded from a real floor (demo/session.json, made
//         by dev/record_demo.mjs) plays in a loop. Nothing is sent anywhere. A visitor's punches are scored here by
//         the server's own rules, change only their copy and last until the page is reloaded.
// No number is invented in either mode. The demo shows what the server sent while it was being recorded.
import { apply } from "./patch.js";

const query = new URLSearchParams(location.search);
export let mode = "";                            // "live" or "demo", once init() has run
export let loops = 0;                            // how many times the recording has started over
export const session = { recordedAt: null, seconds: 0, report: false };

let rec = null, cur = null, idx = 0, loopAt = 0;
const clock = () => performance.now() / 1000;

async function loadDemo() {
  const r = await fetch("demo/session.json");
  if (!r.ok) throw new Error("no recording: HTTP " + r.status);
  const s = await r.json();
  if (!s || !s.first || !Array.isArray(s.first.rooms) || !Array.isArray(s.steps) || !(s.seconds > 0)) throw new Error("the recording is not in a format this page knows");
  rec = s; session.recordedAt = s.recorded_at; session.seconds = s.seconds; session.report = !!s.report;
}
// ?demo and ?live force a mode. Otherwise: a server that answers /api/state with rooms is live, and a site that
// has no such address (a 404, or a page of HTML) gets the recording. A server that exists but is failing stays
// live, so the owner sees "cannot reach the server" and never a recording passed off as today's floor.
export async function init() {
  if (query.has("demo")) { await loadDemo(); return mode = "demo"; }
  if (query.has("live")) return mode = "live";
  try {
    const r = await fetch("/api/state", { cache: "no-store" });
    if (r.status >= 500) return mode = "live";
    if (r.ok) { const s = await r.json().catch(() => null); if (s && Array.isArray(s.rooms)) return mode = "live"; }
  } catch (e) { /* nothing is listening there */ }
  try { await loadDemo(); return mode = "demo"; } catch (e) { return mode = "live"; }
}

// ---- the visitor's own copy of the desks ----
// These mirror app.py: the lines a desk says when there is no Claude key, the spare names, three strikes, the
// ninety seconds a new hire cannot be struck and the five and a half seconds a fired person takes to reach the door.
const SHAME_LINES = ["I see the P&L. I'm back on it.", "Don't. I know. The book is wrong and that's on me.", "Fine. I'll redo the name from scratch.", "That one's on my screen. I'll fix the position."];
const OK_LINES = ["I'm green. Hit the desk that's bleeding.", "My sheet is fine. Check the tape.", "Save it. Look at the blotter."];
const FIRED_LINES = ["Three strikes. I'll clear my desk.", "Understood. My badge is on the desk.", "It was the book, not me. I'm going."];
const FIRST_DAY_LINES = ["It's my first day. That book isn't mine yet.", "I just got here. Give me one pass."];
const SPARE_NAMES = ["Ivy", "Max", "Noor", "Eli", "Uma", "Rex", "Gia", "Abe", "Lux", "Kit", "Roz", "Dov", "Mei", "Sol", "Tess", "Hank", "Bea", "Cy", "Fern", "Gus", "Lola", "Ned", "Opal", "Pax", "Quinn", "Rae", "Sid", "Tova", "Vic", "Wren"];
const GRACE_S = 90, WALK_OUT_S = 5.5;
// A new hire has made no calls. This is the empty card scorecards.py gives a name it has never seen.
const NEW_CARD = { calls: 0, right: 0, wrong: 0, passes: 0, hit_pct: null, bp: 0, edge_bp: 0, streak: 0, pending: 0, since: null, edge_right: 0, edge_wrong: 0, edge_hit_pct: null, last: [] };
const any = list => list[Math.floor(Math.random() * list.length)];
const mine = new Map(), usedNames = new Set();   // desk id -> what this visitor has done to it

const recorded = id => { for (const r of cur.rooms) for (const p of r.people || []) if (p && p.id === id) return p; return null; };
function dress(p, now) {                         // one recorded person with this visitor's changes laid over them
  const m = mine.get(p.id), q = { ...p }; if (!m) return q;
  const t = clock();
  q.shame = m.shame;
  if (m.name) { q.name = m.name; q.hires = m.hires; q.card = structuredClone(NEW_CARD); q.screen = { ...p.screen, title: `${m.name} · ${p.title}` }; }
  if (m.leaving) { q.place = "exit"; q.activity = "clearing out the desk"; }
  else if (t < m.settle) { q.place = "desk"; q.activity = "first day: reading the book"; q.bubble = ""; }
  else if (t < m.back) { q.place = "desk"; q.activity = "back at the desk after a talking-to"; }
  if (m.line && t - m.lineAt < 7) { q.bubble = m.line; q.bubble_at = now - (t - m.lineAt); }
  return q;
}
function replace(id) {                           // the fired person has reached the door: a new hire takes the desk
  const m = mine.get(id); if (!m || !m.leaving || !cur) return;
  const taken = new Set(usedNames); for (const r of cur.rooms) for (const p of r.people || []) taken.add((mine.get(p.id) || {}).name || p.name);
  let k = m.hires + 1, name = SPARE_NAMES.find(n => !taken.has(n));
  while (!name || taken.has(name)) name = `Temp ${k++}`;
  usedNames.add(name);
  Object.assign(m, { leaving: false, name, hires: m.hires + 1, shame: 0, joined: clock(), settle: clock() + 5, back: 0, line: "" });
}
function demoHit(id) {
  const p = cur && recorded(id); if (!p) return { ok: false };
  let m = mine.get(id); if (!m) mine.set(id, m = { shame: p.shame || 0, hires: p.hires || 0, settle: 0, back: 0 });
  if (m.leaving) return { ok: true, shamed: false, fired: false, line: "", id, shame: m.shame };
  const t = clock(), newHire = m.joined != null ? t - m.joined < GRACE_S : p.joined_at > 0 && cur.now - p.joined_at < GRACE_S;
  const shamed = !!p.red && !newHire, strikes = cur.strikes || 3;
  let fired = false;
  if (shamed) {
    fired = ++m.shame >= strikes;
    if (fired) { m.leaving = true; setTimeout(() => replace(id), WALK_OUT_S * 1000); } else m.back = t + 8;
  }
  m.line = any(fired ? FIRED_LINES : shamed ? SHAME_LINES : newHire ? FIRST_DAY_LINES : OK_LINES); m.lineAt = t;
  return { ok: true, shamed, fired, line: m.line, id, shame: m.shame };
}
function demoState() {
  let t = clock() - loopAt;
  if (!cur || t >= rec.seconds) { if (cur) loops++; cur = structuredClone(rec.first); idx = 0; loopAt = clock(); t = 0; }
  while (idx < rec.steps.length && rec.steps[idx][0] <= t) apply(cur, rec.steps[idx++][1]);
  cur.now = rec.first.now + t;
  return { ...cur, rooms: cur.rooms.map(r => ({ ...r, people: (r.people || []).map(p => dress(p, cur.now)) })) };
}

// ---- what the page calls ----
export async function state() {
  if (mode === "demo") return demoState();
  const ctl = new AbortController(), timer = setTimeout(() => ctl.abort(), 5000);
  try {
    const r = await fetch("/api/state", { signal: ctl.signal, cache: "no-store" });
    if (!r.ok) throw new Error("HTTP " + r.status);
    return await r.json();
  } finally { clearTimeout(timer); }
}
export async function hit(id) {
  if (mode === "demo") return demoHit(id);
  return (await fetch("/api/hit", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id }) })).json();
}
// Live only. A recording cannot run a different strategy, so the page never offers the switch in a demo.
export function pickStrategy(room, strategy) {
  return fetch("/api/strategy", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ room, strategy }) });
}
