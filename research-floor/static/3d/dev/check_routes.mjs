// Walks every staff route between every pair of places, for all five desks, and fails if a body would
// touch furniture, a wall or a glass partition. Run from anywhere:  node static/3d/dev/check_routes.mjs
import { colliders, hits, route, spot, DOOR_OUT, RW, WALL } from "../js/layout.js";

const BODY = 6.5;                       // staff body radius in floor pixels (about 0.2 m)
const places = ["desk", "board", "coffee", "pit", "exit"];
let legs = 0, bad = 0;
for (let ri = 0; ri < 3; ri++) {
  // people sit in their own chair, and the door they leave by is a hole in the back wall
  const boxes = colliders(3).filter(b => b[4] !== "chair");
  for (let k = 0; k < 5; k++) for (const from of [...places, "outside"]) for (const to of places) {
    if (from === to || from === "exit") continue;
    let [x, y] = from === "outside" ? DOOR_OUT : spot(from, k);
    for (const [tx, ty] of route([x, y], to, k)) {
      legs++;
      if (x !== tx && y !== ty) { bad++; console.log(`diagonal leg: desk ${k} ${from} -> ${to}`); }
      const n = Math.max(1, Math.ceil(Math.hypot(tx - x, ty - y)));
      for (let i = 0; i <= n; i++) {
        const px = x + (tx - x) * i / n, py = y + (ty - y) * i / n;
        const inDoor = Math.abs(px - DOOR_OUT[0]) < 9 && py < WALL + BODY + 1;
        const hit = !inDoor && hits(boxes, ri * RW + px, py, BODY);
        if (hit) { bad++; console.log(`room ${ri} desk ${k} ${from} -> ${to}: touches ${hit[4]} at ${px.toFixed(0)},${py.toFixed(0)}`); break; }
      }
      [x, y] = [tx, ty];
    }
  }
}
console.log(`${legs} legs checked, ${bad} problems`);
process.exit(bad ? 1 : 0);
