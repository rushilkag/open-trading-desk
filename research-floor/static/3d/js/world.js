// Builds the office out of boxes: floor, walls, glass, desks, whiteboards, coffee, doors, pits, lights.
// Every model is made here in code. Anything that never moves is merged into a few big meshes so the
// whole room costs a handful of draw calls.
import * as THREE from "../vendor/three.module.min.js";
import * as L from "./layout.js";
import * as D from "./boards.js";

const { S, RW, WALL, FRONT, CEIL } = L;
const rgb = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16));
export const safeColor = h => /^#[0-9a-f]{6}$/i.test(h || "") ? h : "#6d738a";
export const mix = (a, b, t) => "#" + rgb(a).map((v, i) => Math.round(v + (rgb(b)[i] - v) * t).toString(16).padStart(2, "0")).join("");

const FACES = [
  [[1, 0, 0], [[1, -1, 1], [1, -1, -1], [1, 1, -1], [1, 1, 1]]], [[-1, 0, 0], [[-1, -1, -1], [-1, -1, 1], [-1, 1, 1], [-1, 1, -1]]],
  [[0, 1, 0], [[-1, 1, 1], [1, 1, 1], [1, 1, -1], [-1, 1, -1]]], [[0, -1, 0], [[-1, -1, -1], [1, -1, -1], [1, -1, 1], [-1, -1, 1]]],
  [[0, 0, 1], [[-1, -1, 1], [1, -1, 1], [1, 1, 1], [-1, 1, 1]]], [[0, 0, -1], [[1, -1, -1], [-1, -1, -1], [-1, 1, -1], [1, 1, -1]]],
];
const tmp = new THREE.Color();

// A pile of coloured boxes that becomes one mesh.
export class Boxes {
  constructor() { this.p = []; this.n = []; this.c = []; this.i = []; }
  // centre and size in metres
  add(x, y, z, w, h, d, color) {
    tmp.set(color);
    for (const [n, corners] of FACES) {
      const base = this.p.length / 3;
      for (const [sx, sy, sz] of corners) { this.p.push(x + sx * w / 2, y + sy * h / 2, z + sz * d / 2); this.n.push(n[0], n[1], n[2]); this.c.push(tmp.r, tmp.g, tmp.b); }
      this.i.push(base, base + 1, base + 2, base, base + 2, base + 3);
    }
    return this;
  }
  // footprint in floor pixels, heights in metres
  px(x0, z0, x1, z1, y0, y1, color) { return this.add((x0 + x1) / 2 * S, (y0 + y1) / 2, (z0 + z1) / 2 * S, Math.abs(x1 - x0) * S, y1 - y0, Math.abs(z1 - z0) * S, color); }
  mesh(material, cast, receive) {
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.Float32BufferAttribute(this.p, 3)); g.setAttribute("normal", new THREE.Float32BufferAttribute(this.n, 3));
    g.setAttribute("color", new THREE.Float32BufferAttribute(this.c, 3)); g.setIndex(this.i);
    const m = new THREE.Mesh(g, material); m.castShadow = !!cast; m.receiveShadow = !!receive; m.matrixAutoUpdate = false; m.updateMatrix();
    return m;
  }
}

let aniso = 4;
export function canvasTex(w, h) {
  const cv = document.createElement("canvas"); cv.width = w; cv.height = h;
  const tex = new THREE.CanvasTexture(cv); tex.colorSpace = THREE.SRGBColorSpace; tex.anisotropy = aniso;
  return { cv, c: cv.getContext("2d"), tex, w, h, dirty() { tex.needsUpdate = true; } };
}
function plane(parent, map, w, h, x, y, z, ry, dim) {
  const m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial({ map, toneMapped: false, color: dim || 0xffffff }));
  m.position.set(x, y, z); m.rotation.y = ry || 0; m.matrixAutoUpdate = false; m.updateMatrix(); parent.add(m); return m;
}

export function buildWorld(scene, renderer, rooms) {
  aniso = Math.min(8, renderer.capabilities.getMaxAnisotropy());
  const nr = rooms.length, Wp = nr * RW, Wm = Wp * S, zBack = WALL * S, zFront = FRONT * S;
  const shell = new Boxes(), solid = new Boxes(), glow = new Boxes(), flat = new Boxes(), glass = new Boxes(), frost = new Boxes();
  const lit = new THREE.MeshLambertMaterial({ vertexColors: true });
  const out = { nr, rooms: [], targets: [], doors: [], lights: {} };
  out.lab = canvasTex(846, 600);

  // ---- floor ----
  const fk = 2, floorTex = canvasTex(Wp * fk, (FRONT + 4 - WALL) * fk);
  D.drawFloor(floorTex.c, rooms, fk); floorTex.tex.magFilter = THREE.NearestFilter;
  const floor = new THREE.Mesh(new THREE.PlaneGeometry(Wm, (FRONT + 4 - WALL) * S), new THREE.MeshLambertMaterial({ map: floorTex.tex }));
  floor.rotation.x = -Math.PI / 2; floor.position.set(Wm / 2, 0, (WALL + FRONT + 4) / 2 * S); floor.receiveShadow = true; scene.add(floor);

  // ---- outer shell: ceiling, side walls with windows ----
  flat.px(-8, WALL - 8, Wp + 8, FRONT + 8, CEIL, CEIL + .12, "#1b1e2e");                    // the ceiling is unlit: nothing shines up at it
  for (let x = 100; x < Wp; x += 100) if (x % RW) flat.px(x - 1, WALL, x + 1, FRONT, CEIL - .02, CEIL, "#12141f");
  for (let z = WALL + 96; z < FRONT; z += 110) flat.px(0, z - 1, Wp, z + 1, CEIL - .02, CEIL, "#12141f");
  for (const side of [0, 1]) {
    const x0 = side ? Wp : -8, face = side ? Wm - .012 : .012, sky = canvasTex(1536, 256);
    D.drawSkyline(sky.c, 1536, 256, 77 + side * 1000);
    shell.px(x0, WALL - 8, x0 + 8, FRONT + 8, 0, CEIL, "#2a2e47");
    shell.px(side ? Wp - .8 : 0, WALL, side ? Wp : .8, FRONT, 0, .14, "#0e1018");
    [190, 395, 600].forEach((zc, i) => {
      const t = sky.tex.clone(); t.repeat.set(1 / 3, 1); t.offset.set((side ? 2 - i : i) / 3, 0); t.needsUpdate = true;
      shell.px(side ? Wp - 1.2 : 0, zc - 74, side ? Wp : 1.2, zc + 74, .86, 2.74, "#0e1018");
      plane(scene, t, 140 * S, 1.7, side ? Wm - .04 : .04, 1.8, zc * S, side ? -Math.PI / 2 : Math.PI / 2, 0xd8d8d8);
      shell.px(side ? Wp - 1.6 : 0, zc - 1, side ? Wp : 1.6, zc + 1, .95, 2.65, "#0e1018");      // the window's centre bar
    });
  }

  rooms.forEach((room, ri) => {
    const ox = ri * RW, col = safeColor(room.color), R = { ri, monitors: [], grids: {}, steam: [] };
    const back = mix("#1b1e2d", col, .3), front = mix("#1b1e2d", col, .16), seam = mix(back, "#000000", .22);
    // ---- back wall, with a hole for the door ----
    shell.px(ox, 62, ox + L.DOOR_X[0], WALL, 0, CEIL, back); shell.px(ox + L.DOOR_X[1], 62, ox + RW, WALL, 0, CEIL, back);
    shell.px(ox + L.DOOR_X[0], 62, ox + L.DOOR_X[1], WALL, 2.15, CEIL, back);
    for (let x = 40; x < RW; x += 40) if (x < L.DOOR_X[0] - 4 || x > L.DOOR_X[1] + 4) shell.px(ox + x - .5, WALL, ox + x + .5, WALL + .3, .14, 2.92, seam);
    shell.px(ox, WALL, ox + L.DOOR_X[0] - 2, WALL + .8, 0, .14, "#0e1018"); shell.px(ox + L.DOOR_X[1] + 2, WALL, ox + RW, WALL + .8, 0, .14, "#0e1018");
    shell.px(ox, WALL, ox + RW, WALL + .5, 2.92, 2.97, "#0e1018");
    // ---- front wall ----
    shell.px(ox, FRONT, ox + RW, FRONT + 8, 0, CEIL, front); shell.px(ox, FRONT - .8, ox + RW, FRONT, 0, .14, "#0e1018");
    shell.px(ox, FRONT - .5, ox + RW, FRONT, 2.92, 2.97, "#0e1018");
    for (let x = 40; x < RW; x += 40) if (![L.RISK_X, L.STRATEGY_X, L.LAB_X].some(([a, b]) => x > a - 4 && x < b + 4)) shell.px(ox + x - .5, FRONT - .3, ox + x + .5, FRONT, .14, 2.92, mix(front, "#000000", .22));

    // ---- whiteboard, with a tray of three markers ----
    const [wb0, wb1] = L.WHITEBOARD_X;
    solid.px(ox + wb0 - 2, WALL, ox + wb1 + 2, WALL + 1, .82, 2.58, "#0e1018"); solid.px(ox + wb0, WALL, ox + wb1, WALL + 1.6, .86, 2.54, "#8a8f9e");
    R.board = canvasTex(1232, 400);
    plane(scene, R.board.tex, (wb1 - wb0 - 10) * S, 1.54, (ox + 200) * S, 1.7, (WALL + 1.7) * S, 0, 0xe2e2e2);
    solid.px(ox + 150, WALL, ox + 250, WALL + 4, .8, .84, "#6d738a");
    [["#d64545", 160], ["#1f9d62", 173], ["#3b6cff", 186]].forEach(([c, x]) => solid.px(ox + x, WALL + 1.2, ox + x + 9, WALL + 3, .84, .87, c));
    // ---- room sign ----
    solid.px(ox + 10, WALL, ox + 106, WALL + 1, 2.08, 2.88, "#0e1018");
    R.sign = canvasTex(768, 200); plane(scene, R.sign.tex, 92 * S, .72, (ox + 58) * S, 2.48, (WALL + 1.1) * S, 0, 0xf0f0f0);

    // ---- the door people leave by, an EXIT sign, a dark vestibule behind it ----
    const [d0, d1] = L.DOOR_X;
    solid.px(ox + d0 - 2, 62, ox + d0, WALL + 1, 0, 2.2, "#0e1018"); solid.px(ox + d1, 62, ox + d1 + 2, WALL + 1, 0, 2.2, "#0e1018");
    solid.px(ox + d0 - 2, 62, ox + d1 + 2, WALL + 1, 2.1, 2.2, "#0e1018");
    shell.px(ox + d0 - 8, 28, ox + d1 + 8, 62, -.04, 0, "#0a0b10"); shell.px(ox + d0 - 8, 28, ox + d1 + 8, 62, 2.3, 2.4, "#07080c");
    shell.px(ox + d0 - 10, 28, ox + d0 - 8, 62, 0, 2.4, "#07080c"); shell.px(ox + d1 + 8, 28, ox + d1 + 10, 62, 0, 2.4, "#07080c"); shell.px(ox + d0 - 10, 26, ox + d1 + 10, 28, 0, 2.4, "#07080c");
    const leaf = new Boxes(), dw = (d1 - d0) * S;
    leaf.add(dw / 2, 1.05, 0, dw, 2.1, .05, "#5a4632").add(dw / 2, 1.5, .03, dw * .7, .7, .02, "#6b5540").add(dw / 2, .55, .03, dw * .7, .75, .02, "#6b5540").add(dw - .12, 1.05, .05, .08, .08, .06, "#ffd866");
    const door = new THREE.Group(), leafMesh = leaf.mesh(lit, true, true); door.add(leafMesh);
    door.position.set((ox + d0) * S, 0, (WALL - 1.2) * S); scene.add(door); R.door = door; R.doorOpen = 0;
    const exit = canvasTex(128, 48); D.drawExit(exit.c, 128, 48); exit.dirty();
    solid.px(ox + 296, WALL, ox + 320, WALL + 1, 2.28, 2.56, "#0e1018"); plane(scene, exit.tex, 22 * S, .24, (ox + 308) * S, 2.42, (WALL + 1.1) * S, 0);
    // ---- clock ----
    R.clock = canvasTex(96, 96); plane(scene, R.clock.tex, .5, .5, (ox + 338) * S, 2.5, (WALL + .4) * S, 0, 0xe8e8e8);

    // ---- coffee counter and machine ----
    const [c0, , c1, cz] = L.COUNTER;
    solid.px(ox + c0, WALL, ox + c1, cz, 0, .88, "#5e3b22"); solid.px(ox + c0 - 1, WALL, ox + c1 + .5, cz + 1, .88, .94, "#8a5a36");
    solid.px(ox + 354, WALL, ox + 382, WALL + 10, .94, 1.62, "#3a3f58"); solid.px(ox + 353, WALL, ox + 383, WALL + 10.6, 1.62, 1.7, "#4d5375");
    solid.px(ox + 358, WALL + 10, ox + 378, WALL + 10.4, 1.3, 1.52, "#161927");
    glow.px(ox + 360, WALL + 10, ox + 363, WALL + 10.8, 1.2, 1.26, "#ff6b6b"); glow.px(ox + 368, WALL + 10, ox + 371, WALL + 10.8, 1.2, 1.26, "#4cd08a");
    solid.px(ox + 365.5, WALL + 11.5, ox + 368.5, WALL + 14.5, .94, 1.05, "#e8e4d8");
    for (let i = 0; i < 3; i++) {
      const s = new THREE.Mesh(new THREE.BoxGeometry(.03, .03, .03), new THREE.MeshBasicMaterial({ color: 0xffffff, transparent: true, opacity: .5, depthWrite: false }));
      s.userData = { x: (ox + 367) * S, z: (WALL + 13) * S, i }; scene.add(s); R.steam.push(s);
    }
    // ---- plants ----
    for (const [px, py] of L.PLANTS) {
      const x = ox + px;
      solid.px(x - 7, py - 7, x + 7, py + 7, 0, .34, "#8a5a36"); solid.px(x - 7.6, py - 7.6, x + 7.6, py + 7.6, .34, .42, "#a8744a");
      solid.px(x - 10, py - 10, x + 10, py + 10, .42, 1.05, "#2f8f5b"); solid.px(x - 5, py - 5, x + 5, py + 5, 1.05, 1.38, "#3fbf7f");
      solid.px(x - 13, py - 4, x - 9, py + 4, .6, .86, "#3fbf7f"); solid.px(x + 9, py - 3, x + 13, py + 5, .72, .98, "#267a4c"); solid.px(x - 4, py + 9, x + 4, py + 13, .56, .8, "#267a4c");
    }

    // ---- desks, chairs, monitors ----
    L.DESKS.forEach(([dx, dy], k) => {
      const hw = L.DESK_HW[k], x = ox + dx, wood = k === 4 ? ["#5d3b28", "#7a4e33", "#3a2417"] : ["#8a5a36", "#a8744a", "#5e3b22"];
      const z0 = dy + L.DESK_Z0, z1 = dy + L.DESK_Z1;
      solid.px(x - hw, z0, x + hw, z1, .68, .72, wood[0]); solid.px(x - hw, z0, x + hw, z1, .72, .76, wood[1]);
      solid.px(x - hw + 1.5, z1 - 2.5, x + hw - 1.5, z1 - 1, .16, .68, wood[2]);                      // the front panel, toward the pit
      solid.px(x - hw + 1.5, z0 + 1, x - hw + 3.5, z1 - 1, 0, .68, wood[2]); solid.px(x + hw - 3.5, z0 + 1, x + hw - 1.5, z1 - 1, 0, .68, wood[2]);
      const sz = dy + L.SEAT;                                                                            // chair
      solid.px(x - 8, sz - 8, x + 8, sz + 8, .34, .42, "#454a6b"); solid.px(x - 8, sz - 9.5, x + 8, sz - 7, .42, 1.02, "#565c80");
      solid.px(x - 9.5, sz - 7, x - 8, sz + 6, .42, .6, "#2f3350"); solid.px(x + 8, sz - 7, x + 9.5, sz + 6, .42, .6, "#2f3350");
      solid.px(x - 1.5, sz - 1.5, x + 1.5, sz + 1.5, .06, .34, "#1a1d2b"); solid.px(x - 8, sz - 1.5, x + 8, sz + 1.5, 0, .06, "#1a1d2b"); solid.px(x - 1.5, sz - 8, x + 1.5, sz + 8, 0, .06, "#1a1d2b");
      solid.px(x - 9, dy + 1, x + 9, dy + 6, .76, .78, "#3a3f58");                                      // keyboard
      const mz = dy + 15, mons = k === 2 || k === 3 ? [[-.36, -.2], [.36, .2]] : [[0, 0]];
      R.monitors[k] = canvasTex(384, 240); if (mons.length > 1) R.grids[k] = canvasTex(384, 240);
      mons.forEach(([mx, turn], mi) => {
        const g = new THREE.Group(), b = new Boxes(), t = mi === 1 ? R.grids[k] : R.monitors[k];
        b.add(0, 0, -.02, .62, .41, .04, "#161927").add(0, -.28, -.03, .08, .2, .04, "#161927").add(0, -.37, -.02, .26, .02, .16, "#161927");
        g.add(b.mesh(lit, true, false)); plane(g, t.tex, .56, .35, 0, 0, .002, 0);
        g.position.set(x * S + mx, 1.14, mz * S); g.rotation.y = Math.PI + turn; scene.add(g);
        out.targets.push({ kind: "monitor", ri, k, min: [x * S + mx - .33, .9, mz * S - .14], max: [x * S + mx + .33, 1.36, mz * S + .14] });
      });
      if (k === 2 || k === 3) solid.px(x - hw + 4, dy + 8, x - hw + 9, dy + 12, .76, .86, "#c0392b");                   // the red phone
      else if (k === 4) {
        solid.px(x - 12, dy - 1.5, x + 12, dy, .76, .88, "#c9a94e");                                                        // name plate
        solid.px(x - hw + 7, dy + 10, x - hw + 9, dy + 12, .76, 1.12, "#c9a94e"); glow.px(x - hw + 3, dy + 6.5, x - hw + 13, dy + 15.5, 1.12, 1.26, "#ffd866");   // desk lamp
        solid.px(x + hw - 15, dy + 7, x + hw - 6, dy + 16, .76, .775, "#e8e4d8");
      } else { solid.px(x - hw + 5, dy + 6, x - hw + 15, dy + 15, .76, .775, "#d9dce6"); solid.px(x + hw - 11, dy + 9, x + hw - 7, dy + 13, .76, .87, "#e8e4d8"); }
    });

    // ---- trading pit: brass posts, an edge that lights up while trading, and the display hanging over it ----
    const [p0, q0, p1, q1] = L.PIT_RECT;
    for (const [px, py] of [[p0, q0], [p1 - 6, q0], [p0, q1 - 6], [p1 - 6, q1 - 6]]) { solid.px(ox + px, py, ox + px + 6, py + 6, 0, .92, "#c9a94e"); solid.px(ox + px - .6, py - .6, ox + px + 6.6, py + 6.6, .92, 1, "#ffe9a6"); }
    const rim = new Boxes();
    rim.px(ox + p0 + 6, q0 + 1, ox + p1 - 6, q0 + 4, .005, .03, "#ffffff").px(ox + p0 + 6, q1 - 4, ox + p1 - 6, q1 - 1, .005, .03, "#ffffff");
    rim.px(ox + p0 + 1, q0 + 6, ox + p0 + 4, q1 - 6, .005, .03, "#ffffff").px(ox + p1 - 4, q0 + 6, ox + p1 - 1, q1 - 6, .005, .03, "#ffffff");
    R.rim = new THREE.MeshBasicMaterial({ color: 0xffd866, transparent: true, opacity: 0, toneMapped: false, depthWrite: false }); scene.add(rim.mesh(R.rim));
    const pz = (q0 + q1) / 2;
    solid.px(ox + 150, pz - 2.5, ox + 250, pz + 2.5, 2.42, 3.16, "#0e1018"); solid.px(ox + 165, pz - .6, ox + 166.5, pz + .6, 3.16, CEIL, "#1a1d2b"); solid.px(ox + 233.5, pz - .6, ox + 235, pz + .6, 3.16, CEIL, "#1a1d2b");
    R.pit = canvasTex(928, 200);
    plane(scene, R.pit.tex, 96 * S, .62, (ox + 200) * S, 2.79, (pz - 2.6) * S, Math.PI); plane(scene, R.pit.tex, 96 * S, .62, (ox + 200) * S, 2.79, (pz + 2.6) * S, 0);

    // ---- strategy board on the front wall ----
    const [s0, s1] = L.STRATEGY_X;
    solid.px(ox + s0 - 2, FRONT - 3.2, ox + s1 + 2, FRONT, .5, 2.7, "#0e1018"); solid.px(ox + s0 - 3, FRONT - 3.8, ox + s1 + 3, FRONT, .44, .5, "#c9a94e");
    R.strat = canvasTex(1512, 640);
    plane(scene, R.strat.tex, (s1 - s0 - 2) * S, 2.0, (ox + 200) * S, 1.6, (FRONT - 3.3) * S, Math.PI);
    out.targets.push({ kind: "strategy", ri, min: [(ox + s0) * S, .5, (FRONT - 6) * S], max: [(ox + s1) * S, 2.7, FRONT * S] });
    // ---- beside it: the risk officer's board for this room, and the idea lab's board (the same in every room) ----
    R.risk = canvasTex(846, 600);
    for (const [kind, [b0, b1], tex, trim] of [["risk", L.RISK_X, R.risk.tex, "#d9584a"], ["lab", L.LAB_X, out.lab.tex, D.LAB]]) {
      solid.px(ox + b0 - 2, FRONT - 3.2, ox + b1 + 2, FRONT, .5, 2.7, "#0e1018"); solid.px(ox + b0 - 3, FRONT - 3.8, ox + b1 + 3, FRONT, .44, .5, trim);
      plane(scene, tex, (b1 - b0 - 2) * S, 2.0, (ox + (b0 + b1) / 2) * S, 1.6, (FRONT - 3.3) * S, Math.PI);
      out.targets.push({ kind, ri, min: [(ox + b0) * S, .5, (FRONT - 6) * S], max: [(ox + b1) * S, 2.7, FRONT * S] });
    }

    // ---- ceiling lights, and one soft light in the room's colour ----
    for (const [lx, lz] of L.LIGHTS) { glow.px(ox + lx - 24, lz - 13, ox + lx + 24, lz + 13, CEIL - .05, CEIL, "#fff1cf"); shell.px(ox + lx - 26, lz - 15, ox + lx + 26, lz + 15, CEIL - .03, CEIL, "#0e1018"); }
    const pl = new THREE.PointLight(col, 13, 17, 1.7); pl.position.set((ox + 200) * S, 2.7, 190 * S); scene.add(pl);
    out.rooms.push(R);
  });

  // ---- glass walls between rooms, each with one wide opening ----
  for (let ri = 1; ri < nr; ri++) {
    const x = ri * RW, [g0, g1] = L.GAP;
    for (const [a, b] of [[WALL, g0], [g1, FRONT]]) {
      glass.px(x - .8, a, x + .8, b, .1, CEIL - .1, "#9cc7ff"); frost.px(x - 1, a, x + 1, b, .92, 1.22, "#dcebff");
      solid.px(x - 1.6, a, x + 1.6, b, 0, .1, "#1a1d2b"); solid.px(x - 1.6, a, x + 1.6, b, CEIL - .1, CEIL, "#1a1d2b");
      for (let z = a; z <= b + 1; z += (b - a) / Math.max(1, Math.round((b - a) / 110))) solid.px(x - 1.8, z - 1.8, x + 1.8, z + 1.8, 0, CEIL, "#1a1d2b");
    }
    glass.px(x - .8, g0, x + .8, g1, 2.42, CEIL - .1, "#9cc7ff");
    solid.px(x - 2.4, g0 - 2.4, x + 2.4, g0 + 2.4, 0, CEIL, "#0e1018"); solid.px(x - 2.4, g1 - 2.4, x + 2.4, g1 + 2.4, 0, CEIL, "#0e1018");
    solid.px(x - 2.4, g0, x + 2.4, g1, 2.3, 2.42, "#0e1018"); solid.px(x - 1.6, g0, x + 1.6, g1, CEIL - .1, CEIL, "#1a1d2b");
  }

  scene.add(shell.mesh(lit, false, true), solid.mesh(lit, true, true));
  scene.add(glow.mesh(new THREE.MeshBasicMaterial({ vertexColors: true, toneMapped: false })));
  scene.add(flat.mesh(new THREE.MeshBasicMaterial({ vertexColors: true })));
  if (nr > 1) {
    const gm = glass.mesh(new THREE.MeshBasicMaterial({ vertexColors: true, transparent: true, opacity: .13, depthWrite: false, side: THREE.DoubleSide })); gm.renderOrder = 2; scene.add(gm);
    const fm = frost.mesh(new THREE.MeshBasicMaterial({ vertexColors: true, transparent: true, opacity: .2, depthWrite: false, side: THREE.DoubleSide })); fm.renderOrder = 3; scene.add(fm);
  }

  // ---- the ticker: one band around all four outer walls, reading left to right from inside ----
  const tk = { cv: document.createElement("canvas"), natural: 1, sig: null };
  tk.tex = new THREE.CanvasTexture(tk.cv); tk.tex.colorSpace = THREE.SRGBColorSpace; tk.tex.wrapS = THREE.RepeatWrapping; tk.tex.anisotropy = aniso;
  const y0 = 3.0, y1 = 3.3, e = .05, loop = [[e, zBack + e], [Wm - e, zBack + e], [Wm - e, zFront - e], [e, zFront - e], [e, zBack + e]];
  const tp = [], tu = []; let run = 0;
  for (let i = 0; i < 4; i++) {
    const [ax, az] = loop[i], [bx, bz] = loop[i + 1], len = Math.hypot(bx - ax, bz - az);
    tp.push(ax, y0, az, bx, y0, bz, bx, y1, bz, ax, y0, az, bx, y1, bz, ax, y1, az); tu.push(run, 0, run + len, 0, run + len, 1, run, 0, run + len, 1, run, 1); run += len;
  }
  tk.length = run; tk.height = y1 - y0;
  const tg = new THREE.BufferGeometry(); tg.setAttribute("position", new THREE.Float32BufferAttribute(tp, 3)); tg.setAttribute("uv", new THREE.Float32BufferAttribute(tu, 2));
  scene.add(new THREE.Mesh(tg, new THREE.MeshBasicMaterial({ map: tk.tex, toneMapped: false, side: THREE.DoubleSide })));
  tk.set = tape => {                       // redraw, then stretch a whole number of copies around the room so there is no seam
    tk.natural = D.drawTicker(tk.cv, tape, Math.min(8192, renderer.capabilities.maxTextureSize));
    const copyLen = tk.height * tk.natural / tk.cv.height, copies = Math.max(1, Math.round(tk.length / copyLen));
    tk.tex.repeat.set(copies / tk.length, 1); tk.tex.dispose(); tk.tex.needsUpdate = true;
  };
  out.ticker = tk;

  // ---- light: soft sky fill, and one warm key light from above that casts the shadows ----
  const hemi = new THREE.HemisphereLight(0xe6ebff, 0x6a6480, 2.6); scene.add(hemi);
  const sun = new THREE.DirectionalLight(0xfff1d8, 2.3); sun.position.set(Wm / 2 + 5, 16, (zBack + zFront) / 2 + 6); sun.target.position.set(Wm / 2, 0, (zBack + zFront) / 2);
  sun.castShadow = true; sun.shadow.mapSize.set(2048, 2048); sun.shadow.bias = -.0006; sun.shadow.normalBias = .03;
  const sc = sun.shadow.camera; sc.left = -Wm / 2 - 2; sc.right = Wm / 2 + 2; sc.top = 12; sc.bottom = -12; sc.near = 2; sc.far = 40; sc.updateProjectionMatrix();
  scene.add(sun, sun.target); out.lights = { hemi, sun };

  // ---- the few things that move ----
  out.tick = (dt, t, roomsState, doorWanted) => {
    tk.tex.offset.x = (tk.tex.offset.x + dt * .55 * tk.tex.repeat.x) % 1;
    out.rooms.forEach((R, ri) => {
      const st = roomsState && roomsState[ri];
      R.rim.opacity = st && st.phase === "trading" ? .45 + .35 * Math.sin(t * 7) : 0;
      R.doorOpen += ((doorWanted && doorWanted[ri] ? 1 : 0) - R.doorOpen) * Math.min(1, dt * 7); R.door.rotation.y = R.doorOpen * 1.45;
      for (const s of R.steam) { const u = ((t * .45 + s.userData.i / 3 + ri * .17) % 1); s.position.set(s.userData.x + Math.sin(t * 3 + s.userData.i * 2) * .015, 1.08 + u * .42, s.userData.z); s.scale.setScalar(1.4 - u); s.material.opacity = .55 * (1 - u); }
    });
  };
  return out;
}
