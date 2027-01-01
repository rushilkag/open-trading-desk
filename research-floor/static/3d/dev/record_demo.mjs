// Makes the recording the 3D page plays when it sits on a plain website with no server behind it (see js/net.js).
// It only ever sends GET requests: /api/state once a second and /report once. Nothing is posted to the floor.
//
//   node static/3d/dev/record_demo.mjs --from http://127.0.0.1:8060 --seconds 600
//   node static/3d/dev/record_demo.mjs --frames captured.jsonl --report report.html     (states already saved, one per line)
//
// Writes static/3d/demo/session.json (the first state, then only what changed each second) and demo/report.html.
import { readFileSync, writeFileSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { diff, apply } from "../js/patch.js";

const arg = name => { const i = process.argv.indexOf("--" + name); return i < 0 ? null : process.argv[i + 1]; };
const OUT = join(dirname(fileURLToPath(import.meta.url)), "..", "demo");
// Left out of the recording: the owner's Claude bill, which the 3D page never shows. The saved report page is kept
// exactly as the server wrote it, and that page has its own "Claude spend" table for the day.
const DROP = ["claude_spend"];
const sleep = ms => new Promise(r => setTimeout(r, ms));

async function get(url, text) {
  const r = await fetch(url, { signal: AbortSignal.timeout(5000) });
  if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`);
  return text ? r.text() : r.json();
}

let frames = [], report = null;
if (arg("frames")) {
  for (const line of readFileSync(arg("frames"), "utf8").split("\n")) { if (!line.trim()) continue; try { frames.push(JSON.parse(line)); } catch (e) { /* a request that got no answer */ } }
  if (arg("report")) report = readFileSync(arg("report"), "utf8");
} else {
  const from = (arg("from") || "http://127.0.0.1:8060").replace(/\/$/, ""), seconds = Number(arg("seconds")) || 600;
  console.log(`Recording ${seconds} seconds from ${from} (GET only)…`);
  const end = Date.now() + seconds * 1000;
  while (Date.now() < end) {
    const t = Date.now();
    try { frames.push(await get(from + "/api/state")); } catch (e) { console.log("  no answer, skipped one second:", e.message); }
    await sleep(Math.max(0, 1000 - (Date.now() - t)));
  }
  try { report = await get(from + "/report", true); } catch (e) { console.log("  no report page:", e.message); }
}

frames = frames.filter(f => f && Array.isArray(f.rooms) && f.rooms.length && typeof f.now === "number" && !f.loading);
if (frames.length < 2) throw new Error("fewer than two usable states were recorded, so there is nothing to play");
for (const f of frames) for (const k of DROP) delete f[k];

const first = frames[0], t0 = first.now, steps = [], replay = structuredClone(first);
for (const f of frames.slice(1)) {
  const ops = diff(replay, f).filter(op => !(op[0].length === 1 && op[0][0] === "now"));     // the player makes `now` from the clock
  apply(replay, ops); replay.now = f.now;
  if (diff(replay, f).length) throw new Error("a step did not rebuild the state it was made from");
  if (ops.length) steps.push([Math.round((f.now - t0) * 100) / 100, ops]);
}
const seconds = Math.round((frames[frames.length - 1].now - t0 + 1) * 100) / 100;
const session = { format: 1, recorded_at: t0, seconds, report: !!report, first, steps };

mkdirSync(OUT, { recursive: true });
const body = JSON.stringify(session);
writeFileSync(join(OUT, "session.json"), body);
if (report) {
  if (/<script|javascript:/i.test(report)) throw new Error("the report page contains a script, so it was not saved");
  writeFileSync(join(OUT, "report.html"), report);
}
console.log(`Saved ${frames.length} states as ${steps.length} steps: ${seconds} seconds, ${(body.length / 1024).toFixed(0)} KB${report ? ", and the report page" : ""}.`);
