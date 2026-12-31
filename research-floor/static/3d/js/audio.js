// Sound: tiny synth blips, no files, the same ones as the 2D floor plus footsteps and a swing. M mutes.
let ac = null, muted = false;
try { muted = localStorage.getItem("ff_mute") === "1"; } catch (e) { /* storage blocked: start with sound on */ }

function tone(f0, f1, dur, type, vol, when) {
  if (muted || !ac) return;
  const t = ac.currentTime + (when || 0), o = ac.createOscillator(), g = ac.createGain();
  o.type = type || "square"; o.frequency.setValueAtTime(f0, t); o.frequency.exponentialRampToValueAtTime(f1, t + dur);
  g.gain.setValueAtTime(vol || .05, t); g.gain.exponentialRampToValueAtTime(.0001, t + dur);
  o.connect(g).connect(ac.destination); o.start(t); o.stop(t + dur + .02);
}
export const sfx = {
  hit: () => tone(190, 48, .13, "square", .09),
  swing: () => tone(420, 120, .11, "sawtooth", .025),
  shame: () => { tone(330, 220, .12, "triangle", .08, .1); tone(220, 147, .2, "triangle", .08, .24); },
  fired: () => { tone(392, 392, .1, "square", .06, .1); tone(311, 311, .1, "square", .06, .24); tone(196, 98, .45, "sawtooth", .06, .38); },
  ok: () => tone(520, 660, .08, "square", .04, .1),
  fill: when => tone(988, 1480, .07, "square", .03, when),
  open: () => tone(660, 990, .05, "sine", .05),
  close: () => tone(880, 520, .05, "sine", .04),
  pick: () => tone(740, 740, .03, "square", .025),
  confirm: () => { tone(523, 523, .08, "square", .05); tone(784, 784, .14, "square", .05, .09); },
  deny: () => tone(160, 110, .18, "sawtooth", .05),
  step: alt => tone(alt ? 92 : 78, 46, .05, "triangle", .05),
};
export function unlock() {
  if (!ac) { try { ac = new (window.AudioContext || window.webkitAudioContext)(); } catch (e) { /* no audio */ } }
  if (ac && ac.state === "suspended") ac.resume().catch(() => {});
}
export const isMuted = () => muted;
export function setMute(m) { muted = !!m; try { localStorage.setItem("ff_mute", muted ? "1" : "0"); } catch (e) { /* not saved */ } }
