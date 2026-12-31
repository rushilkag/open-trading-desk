// Short-lived effects: floating words (fills, STRIKE, FIRED) and the sparks of a punch.
import * as THREE from "../vendor/three.module.min.js";
import { drawWord } from "./boards.js";

export class Fx {
  constructor(scene) { this.scene = scene; this.items = []; this.cube = new THREE.BoxGeometry(.05, .05, .05); }
  word(x, y, z, text, color, o = {}) {
    const cv = document.createElement("canvas"); cv.width = 512; cv.height = 112;
    drawWord(cv.getContext("2d"), 512, 112, text, color, o.size || 56);
    const tex = new THREE.CanvasTexture(cv); tex.colorSpace = THREE.SRGBColorSpace;
    const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, depthTest: false, depthWrite: false, transparent: true, toneMapped: false }));
    sp.renderOrder = 12; sp.visible = false; this.scene.add(sp);
    this.items.push({ kind: "word", sp, tex, x, y, z, t0: performance.now() + (o.delay || 0), life: o.life || 1700, rise: o.rise == null ? .7 : o.rise, scale: o.scale || 1 });
  }
  burst(x, y, z) {
    for (let i = 0; i < 14; i++) {
      const m = new THREE.Mesh(this.cube, new THREE.MeshBasicMaterial({ color: 0xffffff, toneMapped: false })); this.scene.add(m);
      const a = Math.random() * Math.PI * 2, e = (Math.random() - .3) * 1.6, v = 1.6 + Math.random() * 2.2;
      this.items.push({ kind: "spark", m, x, y, z, vx: Math.cos(a) * Math.cos(e) * v, vy: Math.sin(e) * v + 1, vz: Math.sin(a) * Math.cos(e) * v, t0: performance.now(), life: 420 });
    }
  }
  update(now, cam) {
    for (let i = this.items.length - 1; i >= 0; i--) {
      const f = this.items[i], u = (now - f.t0) / f.life;
      if (u < 0) continue;
      if (u > 1) {
        if (f.kind === "word") { this.scene.remove(f.sp); f.tex.dispose(); f.sp.material.dispose(); } else { this.scene.remove(f.m); f.m.material.dispose(); }
        this.items.splice(i, 1); continue;
      }
      if (f.kind === "spark") {
        const s = u * f.life / 1000; f.m.position.set(f.x + f.vx * s, f.y + f.vy * s - 4 * s * s, f.z + f.vz * s); f.m.rotation.set(s * 9, s * 7, 0);
        f.m.material.color.set(u < .4 ? 0xffffff : 0xffd866); f.m.scale.setScalar(1.2 - u);
      } else {
        const d = Math.hypot(cam.x - f.x, cam.z - f.z), k = f.scale * Math.max(.4, Math.min(3, d / 5));
        f.sp.visible = true; f.sp.position.set(f.x, f.y + f.rise * u, f.z); f.sp.scale.set(2.2 * k, .48 * k, 1); f.sp.material.opacity = 1 - u * u;
      }
    }
  }
}
