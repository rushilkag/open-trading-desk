// The fifteen people: blocky models built in code, walking the same side-aisle routes as the 2D floor,
// with a name tag, a red marker when they are underperforming and a speech bubble.
import * as THREE from "../vendor/three.module.min.js";
import * as L from "./layout.js";
import * as D from "./boards.js";

const { S, RW } = L;
export const SHIRT = { tape: "#4f8dff", book: "#3fbf7f", long: "#f0983a", short: "#e05252", md: "#e8e4d8", you: "#ffd866" };
const SKIN = ["#f2c9a0", "#d9a273", "#a8734a", "#7a4f2e", "#f5d7b8"];
const HAIR = ["#2b1d14", "#11131a", "#6b3f1d", "#c9952e", "#8a8f9e", "#7a2e1d"];
const PLACES = ["desk", "board", "coffee", "pit", "exit"];
const LEG = .42, SEAT_H = .42, TALL = 1.47;
export function hash(s) { let h = 7; for (const c of String(s)) h = (h * 31 + c.charCodeAt(0)) >>> 0; return h; }

const unit = new THREE.BoxGeometry(1, 1, 1), mats = new Map();
function mat(hex) { let m = mats.get(hex); if (!m) mats.set(hex, m = new THREE.MeshLambertMaterial({ color: hex })); return m; }
function box(parent, w, h, d, x, y, z, hex, cast = true) {
  const m = new THREE.Mesh(unit, mat(hex)); m.scale.set(w, h, d); m.position.set(x, y, z); m.castShadow = cast; parent.add(m); return m;
}
const darker = hex => "#" + [1, 3, 5].map(i => Math.round(parseInt(hex.slice(i, i + 2), 16) * .8).toString(16).padStart(2, "0")).join("");
const turn = (from, to, k) => from + Math.atan2(Math.sin(to - from), Math.cos(to - from)) * k;

function tag(w, h, sw, sh) {
  const cv = document.createElement("canvas"); cv.width = w; cv.height = h;
  const tex = new THREE.CanvasTexture(cv); tex.colorSpace = THREE.SRGBColorSpace;
  const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, depthTest: false, depthWrite: false, transparent: true, toneMapped: false }));
  sp.center.set(.5, 0); sp.renderOrder = 10; sp.userData = { cv, c: cv.getContext("2d"), tex, sw, sh };
  return sp;
}

class Person {
  constructor(scene, ri, k, s) {
    this.scene = scene; this.ri = ri; this.k = k; this.id = s.id; this.path = []; this.step = 0; this.sit = 0; this.yaw = 0; this.arm = [0, 0];
    this.flinchLocal = 0; this.out = false; this.gone = false; this.walking = false; this.sig = "";
    const place = PLACES.includes(s.place) ? s.place : "desk", [x, y] = place === "exit" ? L.DOOR_OUT : L.spot(place, k);
    this.x = x; this.y = y; this.place = place; this.yaw = L.facing(place, k, x, y);
    this.build(s);
  }
  build(s) {
    if (this.g) {                                         // a new hire: drop the old model and its tag textures
      this.scene.remove(this.g);
      for (const o of [this.name, this.bubble]) { o.userData.tex.dispose(); o.material.dispose(); }
      this.mark.geometry.dispose(); this.mark.material.dispose();
    }
    const h = this.h = hash(s.id + s.name), skin = SKIN[h % SKIN.length], hair = HAIR[(h >>> 4) % HAIR.length], shirt = SHIRT[s.role] || "#9aa0b5";
    const g = this.g = new THREE.Group(), body = this.body = new THREE.Group(); g.add(body);
    this.legs = [-1, 1].map(sd => { const p = new THREE.Group(); p.position.set(sd * .14, LEG, 0); box(p, .23, LEG, .26, 0, -LEG / 2, 0, "#2a2f45"); box(p, .23, .08, .32, 0, -LEG + .04, .03, "#14161f", false); body.add(p); return p; });
    box(body, .58, .5, .34, 0, LEG + .25, 0, shirt); box(body, .59, .08, .35, 0, LEG + .04, 0, darker(shirt), false);
    if (s.role === "md") box(body, .09, .3, .02, 0, LEG + .32, .176, "#c0392b", false);
    this.arms = [-1, 1].map(sd => { const p = new THREE.Group(); p.position.set(sd * .36, LEG + .46, 0); box(p, .14, .4, .18, 0, -.18, 0, shirt, false); box(p, .13, .1, .16, 0, -.43, 0, skin, false); body.add(p); return p; });
    this.cup = box(this.arms[1], .1, .12, .1, 0, -.5, .1, "#e8e4d8", false); this.cup.visible = false;
    const head = this.head = new THREE.Group(); head.position.set(0, LEG + .5, 0); body.add(head);
    box(head, .56, .48, .5, 0, .24, 0, skin); box(head, .6, .14, .54, 0, .48, 0, hair); box(head, .6, .34, .1, 0, .31, -.24, hair, false);
    if (h % 3 === 0) box(head, .08, .3, .3, -.29, .32, -.06, hair, false);
    if ((h >>> 8) % 2) box(head, .08, .42, .42, .29, .26, -.04, hair, false);
    this.eyes = [-1, 1].map(sd => box(head, .08, .09, .02, sd * .13, .27, .255, "#1a1c26", false));
    this.mouth = box(head, .18, .06, .02, 0, .1, .255, "#7a2e1d", false); this.mouth.visible = false;
    this.name = tag(256, 64, .92, .23); this.name.position.y = TALL + .16; g.add(this.name);
    this.bubble = tag(512, 288, 2.0, 1.125); this.bubble.visible = false; g.add(this.bubble);
    this.mark = new THREE.Mesh(new THREE.OctahedronGeometry(.11), new THREE.MeshBasicMaterial({ color: 0xff4d4d, toneMapped: false, depthTest: false })); this.mark.renderOrder = 9; this.mark.visible = false; g.add(this.mark);
    this.scene.add(g); this.sig = ""; this.words = null;
  }
  sync(s, strikes, fx) {
    if (!PLACES.includes(s.place)) s = { ...s, place: "desk" };        // a place this view does not know: stay at the desk
    if (this.s && s.name !== this.s.name) {             // the old one was fired: a new hire walks in through the door
      [this.x, this.y] = L.DOOR_OUT; this.place = "exit"; this.path = []; this.out = false; this.gone = false; this.build(s);
      fx.word((this.ri * RW + L.DOOR[0]) * S, 2.0, (L.DOOR[1] + 10) * S, "NEW HIRE", "#4cd08a", { size: 64, life: 2600, rise: .35, scale: 1.3 });
    }
    if (s.place !== this.place) { this.path = L.route([this.x, this.y], s.place, this.k); this.place = s.place; }
    this.s = s;
    const sig = s.name + "|" + (s.shame || 0) + "|" + strikes;
    if (sig !== this.sig) { this.sig = sig; const u = this.name.userData; D.drawName(u.c, 256, 64, s.name, s.shame || 0, strikes); u.tex.needsUpdate = true; }
  }
  say(words, color) {
    if (words === this.words) return;
    this.words = words; const u = this.bubble.userData; D.drawBubble(u.c, 512, 288, words, color); u.tex.needsUpdate = true;
  }
  get wx() { return (this.ri * RW + this.x) * S; }
  get wz() { return this.y * S; }
  get height() { return TALL - (LEG - SEAT_H + .0) * this.sit; }
  update(dt, t, serverNow, cam, talking) {
    const s = this.s;
    // ---- walk the route ----
    this.walking = this.path.length > 0;
    let left = (this.place === "exit" ? L.SPEED.exit : this.place === "pit" ? L.SPEED.pit : L.SPEED.walk) * dt, face = null;
    while (left > 0 && this.path.length) {
      const [tx, ty] = this.path[0], dx = tx - this.x, dy = ty - this.y, d = Math.hypot(dx, dy);
      if (d > .01) face = Math.atan2(dx, dy);
      if (d <= left) { this.x = tx; this.y = ty; this.path.shift(); left -= d; } else { this.x += dx / d * left; this.y += dy / d * left; left = 0; }
    }
    this.gone = this.place === "exit" && !this.path.length;
    this.g.visible = !this.gone;
    if (this.gone) return;
    const fast = this.place === "exit" || this.place === "pit";
    if (this.walking) this.step += dt * (fast ? 15 : 9.5);
    const seated = !this.walking && this.place === "desk", busy = seated && !/waiting|coffee/.test(s.activity || "");
    const flinch = serverNow < (s.flinch_until || 0) || t < this.flinchLocal;
    this.flinching = flinch;
    this.sit += ((seated ? 1 : 0) - this.sit) * Math.min(1, dt * 9);
    this.yaw = turn(this.yaw, face != null ? face : L.facing(this.place, this.k, this.x, this.y), Math.min(1, dt * (this.walking ? 12 : 7)));
    // ---- pose ----
    const sw = this.walking ? Math.sin(this.step) * (fast ? .95 : .7) : 0, sit = this.sit, P2 = -Math.PI / 2;
    this.legs[0].rotation.x = sw * (1 - sit) + P2 * sit; this.legs[1].rotation.x = -sw * (1 - sit) + P2 * sit;
    let a0 = -sw * .8, a1 = sw * .8;
    if (flinch) a0 = a1 = -2.5;
    else if (seated) { a0 = -1.12 + (busy ? Math.sin(t * 15 + this.h) * .09 : 0); a1 = -1.12 + (busy ? Math.sin(t * 15 + this.h + 2) * .09 : 0); }
    else if (!this.walking && this.place === "coffee") { a1 = -1.25 + Math.max(0, Math.sin(t * .8 + this.h)) ** 6 * -.9; }
    else if (!this.walking && this.place === "board") a1 = -2.3 * Math.max(0, Math.sin(t * .7 + this.h * 1.3)) ** 3;
    else if (!this.walking && this.place === "pit") { a0 = -2.6 * Math.max(0, Math.sin(t * 2.2 + this.h)) ** 2; a1 = -2.6 * Math.max(0, Math.sin(t * 1.7 + this.h * 2)) ** 2; }
    const ak = Math.min(1, dt * 14);
    this.arm[0] += (a0 - this.arm[0]) * ak; this.arm[1] += (a1 - this.arm[1]) * ak;
    this.arms[0].rotation.x = this.arm[0]; this.arms[1].rotation.x = this.arm[1];
    this.cup.visible = !this.walking && this.place === "coffee" && !flinch;
    this.body.position.y = (SEAT_H - LEG) * sit + (this.walking ? Math.abs(Math.sin(this.step)) * .035 : 0) - (flinch ? .04 : 0);
    this.body.rotation.x = flinch ? -.22 : 0; this.body.position.x = flinch ? Math.sin(t * 42) * .03 : 0;
    this.head.rotation.x = flinch ? -.25 : seated && busy ? .12 : 0;
    const d = Math.hypot(cam.x - this.wx, cam.z - this.wz);
    let look = 0;                                          // people glance at the owner when they come close
    if (d < 2.8 && !this.walking && !flinch) { const rel = Math.atan2(Math.sin(Math.atan2(cam.x - this.wx, cam.z - this.wz) - this.yaw), Math.cos(Math.atan2(cam.x - this.wx, cam.z - this.wz) - this.yaw)); if (Math.abs(rel) < 2.2) look = Math.max(-1.15, Math.min(1.15, rel)); }
    this.look = (this.look || 0) + (look - (this.look || 0)) * Math.min(1, dt * 6); this.head.rotation.y = this.look;
    const blink = flinch ? .35 : Math.floor(t * 5 + this.h) % 23 ? 1 : .15;
    this.eyes[0].scale.y = this.eyes[1].scale.y = .09 * blink; this.mouth.visible = flinch;
    this.g.position.set(this.wx, 0, this.wz); this.g.rotation.y = this.yaw;
    // ---- tag, marker and bubble: kept a readable size however far away they are ----
    const ns = Math.max(.5, Math.min(3, d / 4.5)), fade = Math.max(0, Math.min(1, (26 - d) / 6));
    const top = TALL + (SEAT_H - LEG) * sit + .14;
    this.name.position.y = top; this.name.scale.set(.92 * ns, .23 * ns, 1); this.name.material.opacity = fade; this.name.visible = fade > .02;
    let y = top + .23 * ns + .12 * ns;
    this.mark.visible = !!s.red && fade > .02;
    if (this.mark.visible) { this.mark.position.y = y; this.mark.scale.setScalar(ns * (1 + .18 * Math.sin(t * 9))); this.mark.rotation.y = t * 3; this.mark.material.color.set(Math.floor(t * 2.2) % 2 ? 0xff4d4d : 0xa01818); y += .18 * ns; }
    this.bubble.visible = !!talking;
    if (talking) { const bs = Math.max(.55, Math.min(3.4, d / 3.8)); this.bubble.position.y = y; this.bubble.scale.set(2.0 * bs, 1.125 * bs, 1); }
  }
}

export class Staff {
  constructor(scene, fx) { this.scene = scene; this.fx = fx; this.all = new Map(); this.list = []; }
  sync(rooms, strikes) {
    rooms.forEach((room, ri) => (room.people || []).slice(0, 5).forEach((s, k) => {
      if (!s || !s.id) return;
      let p = this.all.get(s.id);
      if (!p) { p = new Person(this.scene, ri, k, s); this.all.set(s.id, p); this.list.push(p); }
      p.sync(s, strikes, this.fx); p.room = room;
    }));
  }
  at(ri, k) { return this.list.find(p => p.ri === ri && p.k === k); }
  update(dt, t, serverNow, cam, nr) {
    // one bubble per room, the most recent speaker, for seven seconds: the same rule as the 2D floor
    const talk = new Array(nr).fill(null);
    for (const p of this.list) {
      const s = p.s; if (!s || p.gone || !s.bubble) continue;
      const at = s.bubble_at || 0;
      p.bubbleAt = at;
      if (serverNow - at < 7 && (!talk[p.ri] || at > talk[p.ri].bubbleAt)) talk[p.ri] = p;
    }
    const doors = new Array(nr).fill(false);
    for (const p of this.list) {
      const talking = talk[p.ri] === p;
      if (talking) p.say(p.s.bubble, SHIRT[p.s.role] || "#9aa0b5");
      p.update(dt, t, serverNow, cam, talking);
      if (p.y < 122 && Math.abs(p.x - L.DOOR[0]) < 30 && (p.walking || p.gone) && (p.place === "exit" || p.y < 100)) doors[p.ri] = doors[p.ri] || !p.gone;
    }
    return doors;
  }
}
