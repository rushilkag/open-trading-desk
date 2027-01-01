// A recorded session is stored as its first state and then, for each second, only what changed. These two
// functions are the whole format: diff() is used when recording (dev/record_demo.mjs), apply() when playing (net.js).
//   [path, value]      set what is at path
//   [path]             remove it
//   [path, k, tail]    an array that slid along: drop its first k entries, then add tail (the feed, a price chart)
const J = JSON.stringify, kind = v => Array.isArray(v) ? "a" : v && typeof v === "object" ? "o" : "v";

export function diff(a, b, path = [], out = []) {
  const k = kind(a);
  if (k !== kind(b) || k === "v") { if (a !== b) out.push([path, b]); return out; }
  if (k === "a") {
    const sa = a.map(J), sb = b.map(J);
    if (sa.length === sb.length && sa.every((s, i) => s === sb[i])) return out;
    for (let d = 0; d < sa.length; d++) {                  // d entries dropped from the front, the rest kept in order
      const keep = sa.length - d;
      if (keep <= sb.length && sa.slice(d).every((s, i) => s === sb[i])) { out.push([path, d, b.slice(keep)]); return out; }
    }
    const each = sa.length === sb.length ? a.flatMap((x, i) => diff(x, b[i], [...path, i])) : null;
    if (each && J(each).length < J([path, b]).length) out.push(...each); else out.push([path, b]);   // whichever is shorter to store
    return out;
  }
  for (const key of new Set([...Object.keys(a), ...Object.keys(b)])) {
    if (!(key in b)) out.push([[...path, key]]);
    else if (!(key in a)) out.push([[...path, key], b[key]]);
    else diff(a[key], b[key], [...path, key], out);
  }
  return out;
}

// Values are copied in, never shared, so playing a recording a second time starts from the same steps.
export function apply(state, ops) {
  for (const op of ops) {
    const path = op[0]; let o = state;
    for (let i = 0; i < path.length - 1; i++) o = o[path[i]];
    const key = path[path.length - 1];
    if (op.length === 1) delete o[key];
    else if (op.length === 2) o[key] = structuredClone(op[1]);
    else o[key] = o[key].slice(op[1]).concat(structuredClone(op[2]));
  }
  return state;
}
