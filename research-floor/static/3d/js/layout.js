// Where everything stands. Pure numbers, no Three.js, so dev/check_routes.mjs can test it in Node.
//
// Navigation uses the same pixel grid as the 2D floor (static/floor.js): a room is 400 px wide, the back
// wall is at y = 70 and the front of the floor at y = 716. One pixel is S metres in the 3D world, with
// pixel x -> world x and pixel y -> world z. Spots are room-local; add room index * RW for the floor.
export const S = 0.03, RW = 400, WALL = 70, FRONT = 716, CEIL = 3.4, EYE = 1.56;

// indexed tape, book, long, short, md, exactly as in floor.js
export const DESKS = [[110, 200], [290, 200], [110, 340], [290, 340], [200, 470]];
export const DESK_HW = [30, 30, 36, 36, 44];
export const DESK_Z0 = -3, DESK_Z1 = 23;      // the desk top, front to back, relative to its 2D anchor
export const SEAT = -17;                      // the chair sits this far behind the anchor, toward the back wall
const BOARD = [[140, 100], [170, 104], [200, 106], [230, 104], [260, 100]];
const COFFEE = [[332, 108], [352, 118], [316, 124], [344, 100], [328, 138]];
const PIT = [[130, 646], [270, 646], [165, 612], [235, 612], [200, 650]];
export const DOOR = [308, 98], DOOR_OUT = [308, 44], DOOR_X = [292, 324];
export const GAP = [270, 410];                // the opening in each glass wall between two rooms
export const PIT_RECT = [94, 572, 306, 676];
export const COUNTER = [346, WALL, 390, 86];
export const PLANTS = [[18, 90], [18, 566], [382, 566]];
export const WHITEBOARD_X = [116, 284], STRATEGY_X = [120, 280];
export const RISK_X = [14, 110], LAB_X = [290, 386];   // on the front wall, either side of the strategy board
export const LIGHTS = [[110, 218], [290, 218], [110, 358], [290, 358], [200, 486], [200, 626]];
export const SPEED = { exit: 175, pit: 165, walk: 92 };   // px per second, as in floor.js

export function spot(place, k) {
  if (place === "exit") return DOOR;
  if (place === "board") return BOARD[k];
  if (place === "coffee") return COFFEE[k];
  if (place === "pit") return PIT[k];
  return [DESKS[k][0], DESKS[k][1] + SEAT];
}

// Down the side aisle and never across a desk, as in floor.js. `from` is the current room-local position.
// Every leg is horizontal or vertical. Someone behind the door comes in through it first.
export function route(from, place, k) {
  const [tx, ty] = spot(place, k), aisle = DESKS[k][0] > 200 ? 360 : 40, pts = [];
  let y = from[1];
  if (y < DOOR[1] - 6) { pts.push([DOOR[0], DOOR[1]]); y = DOOR[1]; }
  pts.push([aisle, y], [aisle, ty], [tx, ty]);
  if (place === "exit") pts.push([DOOR_OUT[0], DOOR_OUT[1]]);
  return pts;
}

// Which way someone faces once they have arrived. 0 looks toward the front of the room (+z).
export function facing(place, k, x, y) {
  if (place === "desk") return 0;
  if (place === "coffee") return Math.atan2(368 - x, 78 - y);
  if (place === "pit") return k === 4 ? Math.PI : Math.atan2(200 - x, 628 - y + 0.001);
  return Math.PI;                              // board and exit: toward the back wall
}

// Solid things as [x0, y0, x1, y1, kind] in floor pixels. The owner cannot walk into any of them.
export function colliders(nr) {
  const w = nr * RW, out = [
    [-60, WALL - 60, w + 60, WALL, "wall"], [-60, FRONT, w + 60, FRONT + 60, "wall"],
    [-60, WALL - 60, 0, FRONT + 60, "wall"], [w, WALL - 60, w + 60, FRONT + 60, "wall"],
  ];
  for (let ri = 1; ri < nr; ri++) {
    const x = ri * RW;
    out.push([x - 3, WALL, x + 3, GAP[0], "glass"], [x - 3, GAP[1], x + 3, FRONT, "glass"]);
  }
  for (let ri = 0; ri < nr; ri++) {
    const ox = ri * RW;
    DESKS.forEach(([dx, dy], k) => {
      out.push([ox + dx - DESK_HW[k], dy + DESK_Z0, ox + dx + DESK_HW[k], dy + DESK_Z1, "desk"]);
      out.push([ox + dx - 8, dy + SEAT - 8, ox + dx + 8, dy + SEAT + 8, "chair"]);
    });
    out.push([ox + COUNTER[0], COUNTER[1], ox + COUNTER[2], COUNTER[3], "counter"]);
    for (const [px, py] of PLANTS) out.push([ox + px - 8, py - 8, ox + px + 8, py + 8, "plant"]);
    const [a, b, c, d] = PIT_RECT;
    for (const [px, py] of [[a, b], [c - 6, b], [a, d - 6], [c - 6, d - 6]]) out.push([ox + px, py, ox + px + 6, py + 6, "post"]);
  }
  return out;
}

// Is a circle of radius r at (x, y) inside any box?
export function hits(boxes, x, y, r) {
  for (const b of boxes) {
    const cx = Math.max(b[0], Math.min(x, b[2])), cy = Math.max(b[1], Math.min(y, b[3]));
    if ((x - cx) * (x - cx) + (y - cy) * (y - cy) < r * r) return b;
  }
  return null;
}
