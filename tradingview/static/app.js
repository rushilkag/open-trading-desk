/* Draws what the server computed. No signal is calculated in this file: every number comes from signals.py. */
const LC = LightweightCharts;
const UP = '#19c37d', DOWN = '#f0364c', MAG = [255, 47, 179], BLUE = [61, 123, 255];
const sec = ms => Math.floor(ms / 1000);
const fmt = (x, d = 2) => x == null ? '-' : Number(x).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });
const utc = ms => ms == null ? '-' : new Date(ms).toISOString().slice(5, 16).replace('T', ' ');
const day = ms => ms == null ? '-' : new Date(ms).toISOString().slice(0, 10);
const $ = id => document.getElementById(id);
const SIDE = { long: 'LONG', short: 'SHORT', none: 'NO SIDE' };

class Overlay {            // a lightweight-charts series primitive that calls one draw function
  constructor(draw, z) { this.drawFn = draw; this.z = z || 'bottom'; }
  attached(p) { this.p = p; }
  detached() { this.p = null; }
  updateAllViews() {}
  paneViews() {
    const self = this;
    return [{ zOrder: () => self.z, renderer: () => ({ draw(target) { target.useMediaCoordinateSpace(s => self.drawFn(s.context, s.mediaSize)); } }) }];
  }
  refresh() { if (this.p) this.p.requestUpdate(); }
}

function mkChart(id, candleOpts) {
  const chart = LC.createChart($(id), {
    autoSize: true,
    layout: { background: { type: 'solid', color: 'transparent' }, textColor: '#9aa3b8', fontSize: 11 },
    grid: { vertLines: { color: 'rgba(255,255,255,0.03)' }, horzLines: { color: 'rgba(255,255,255,0.03)' } },
    rightPriceScale: { borderColor: '#1c2030' },
    timeScale: { borderColor: '#1c2030', timeVisible: true, secondsVisible: false, rightOffset: 8 },
    crosshair: { mode: 0 },
  });
  const candles = chart.addSeries(LC.CandlestickSeries, Object.assign({
    upColor: UP, downColor: DOWN, borderVisible: false, wickUpColor: UP, wickDownColor: DOWN,
  }, candleOpts || {}));
  return { chart, candles, markers: LC.createSeriesMarkers(candles, []), lastClosed: null, first: true };
}

const C = {
  '1d': mkChart('c-1d', { upColor: '#ffffff', downColor: '#ff3fc0', wickUpColor: '#ffffff', wickDownColor: '#ff3fc0' }),
  '5m': mkChart('c-5m', { upColor: '#e8e8e8', downColor: '#8a8a8a', wickUpColor: '#e8e8e8', wickDownColor: '#8a8a8a' }),
  '1h': mkChart('c-1h'),
};
const SHOW = { '1d': 150, '5m': 170, '1h': 140 };
let S = null;   // latest state from the server

const band = C['1h'].chart.addSeries(LC.LineSeries, { lineWidth: 3, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false });

const X = (tf, ms) => C[tf].chart.timeScale().timeToCoordinate(sec(ms));
const Y = (tf, p) => C[tf].candles.priceToCoordinate(p);
const mix = (a, b, t, alpha) => `rgba(${Math.round(a[0] + (b[0] - a[0]) * t)},${Math.round(a[1] + (b[1] - a[1]) * t)},${Math.round(a[2] + (b[2] - a[2]) * t)},${alpha})`;

/* ---- Hologram: volume profiles as see-through blocks, magenta at the lows to blue at the highs ---- */
const holoOverlay = new Overlay((ctx, size) => {
  if (!S) return;
  const h = S.signals.hologram, profs = h.profiles;
  if (!profs.length) return;
  const big = profs[profs.length - 1].bins, lo = big[0].low, hi = big[big.length - 1].high;
  const xLast = X('1d', profs[0].to);
  for (let k = profs.length - 1; k >= 0; k--) {
    const p = profs[k], x0 = X('1d', p.from);
    if (x0 == null || xLast == null) continue;
    const x1 = xLast + 14 + (profs.length - k) * 16;
    const max = Math.max(...p.bins.map(b => b.share));
    for (const b of p.bins) {
      const y0 = Y('1d', b.high), y1 = Y('1d', b.low);
      if (y0 == null || y1 == null) continue;
      const t = ((b.low + b.high) / 2 - lo) / (hi - lo);
      ctx.fillStyle = mix(MAG, BLUE, t, 0.035 + 0.2 * Math.pow(b.share / max, 0.8));
      ctx.fillRect(x0, y0, x1 - x0, y1 - y0 + 0.5);
    }
    const yt = Y('1d', p.bins[p.bins.length - 1].high), yb = Y('1d', p.bins[0].low);     // block edge
    if (yt != null && yb != null) { ctx.strokeStyle = 'rgba(150,140,255,0.13)'; ctx.lineWidth = 1; ctx.strokeRect(x0 + 0.5, yt + 0.5, x1 - x0, yb - yt); }
  }
  for (const [type, col] of [['high', '#4f8dff'], ['low', '#ff3fa8']]) {   // swing zigzag
    const pts = h.swings.filter(s => s.type === type).map(s => [X('1d', s.time), Y('1d', s.level)]).filter(p => p[0] != null && p[1] != null);
    ctx.strokeStyle = col; ctx.lineWidth = 1.6; ctx.setLineDash([7, 6]); ctx.beginPath();
    pts.forEach((p, i) => i ? ctx.lineTo(p[0], p[1]) : ctx.moveTo(p[0], p[1])); ctx.stroke(); ctx.setLineDash([]);
    ctx.lineWidth = 2;
    for (const [x, y] of pts) { ctx.beginPath(); ctx.moveTo(x - 5, y - 5); ctx.lineTo(x + 5, y + 5); ctx.moveTo(x + 5, y - 5); ctx.lineTo(x - 5, y + 5); ctx.stroke(); }
  }
});
C['1d'].candles.attachPrimitive(holoOverlay);

/* ---- Liquidity map: live pools glow (brighter = bigger volume), swept pools go grey ---- */
const liqOverlay = new Overlay((ctx, size) => {
  if (!S) return;
  const labels = [];
  for (const p of S.signals.liquidity.pools) {
    const y = Y('5m', p.level), x0 = X('5m', p.time);
    if (y == null || x0 == null || y < -20 || y > size.height + 20) continue;
    if (p.swept_time != null) {
      const x1 = X('5m', p.swept_time);
      if (x1 == null || x1 < 0) continue;
      const g = ctx.createLinearGradient(0, y - 5, 0, y + 5);
      g.addColorStop(0, 'rgba(150,150,150,0)'); g.addColorStop(0.5, 'rgba(150,150,150,0.28)'); g.addColorStop(1, 'rgba(150,150,150,0)');
      ctx.fillStyle = g; ctx.fillRect(x0, y - 5, x1 - x0, 10);
      ctx.strokeStyle = 'rgba(200,200,200,0.6)'; ctx.lineWidth = 1.2; ctx.beginPath();
      ctx.moveTo(x1 - 3, y - 3); ctx.lineTo(x1 + 3, y + 3); ctx.moveTo(x1 + 3, y - 3); ctx.lineTo(x1 - 3, y + 3); ctx.stroke();
    } else {
      const a = 0.2 + 0.8 * p.vol_pct / 100, hgt = 5 + 9 * p.vol_pct / 100;
      const g = ctx.createLinearGradient(0, y - hgt, 0, y + hgt);
      g.addColorStop(0, 'rgba(40,220,120,0)'); g.addColorStop(0.35, `rgba(80,230,90,${0.45 * a})`);
      g.addColorStop(0.5, `rgba(235,255,90,${a})`); g.addColorStop(0.65, `rgba(80,230,90,${0.45 * a})`); g.addColorStop(1, 'rgba(40,220,120,0)');
      ctx.fillStyle = g; ctx.fillRect(x0, y - hgt, size.width - x0, 2 * hgt);
      labels.push({ y, p });
    }
  }
  ctx.font = '10.5px ui-monospace, Menlo, Consolas, monospace'; ctx.textBaseline = 'middle';
  const placed = [];
  for (const { y, p } of labels.sort((a, b) => a.y - b.y)) {
    const txt = `${p.type.toUpperCase()}  ${fmt(p.level)}  vol ${p.vol_pct}%`;
    const w = ctx.measureText(txt).width + 12;
    let x = Math.min(Math.max(6, (X('5m', p.time) ?? 0) + 10), size.width - w - 6);
    for (let tries = 0; tries < 6 && placed.some(r => Math.abs(r.y - y) < 17 && x < r.x + r.w + 4 && r.x < x + w + 4); tries++) x += w + 8;
    if (x + w > size.width - 4 || (y < 150 && x + w > size.width - 270)) continue;      // no room, or the info box is there
    placed.push({ x, y, w });
    ctx.fillStyle = 'rgba(6,10,6,0.85)'; ctx.fillRect(x, y - 8, w, 16);
    ctx.strokeStyle = 'rgba(190,255,90,0.55)'; ctx.lineWidth = 1; ctx.strokeRect(x + 0.5, y - 7.5, w - 1, 15);
    ctx.fillStyle = '#d8ff8a'; ctx.fillText(txt, x + 6, y + 0.5);
  }
});
C['5m'].candles.attachPrimitive(liqOverlay);

/* ---- Waves: ribbon behind the band, and the open trade's entry, stop and targets ---- */
const wavesOverlay = new Overlay((ctx, size) => {
  if (!S) return;
  const w = S.signals.waves, b = w.band;
  for (let i = 1; i < b.length; i++) {
    if (b[i].side !== b[i - 1].side) continue;
    const x0 = X('1h', b[i - 1].time), x1 = X('1h', b[i].time);
    if (x0 == null || x1 == null || x1 < 0 || x0 > size.width) continue;
    const s = b[i].side, col = s === 1 ? '25,195,125' : '240,54,76';
    for (const [k, a] of [[0.9, 0.10], [0.45, 0.16]]) {
      ctx.fillStyle = `rgba(${col},${a})`; ctx.beginPath();
      ctx.moveTo(x0, Y('1h', b[i - 1].value)); ctx.lineTo(x1, Y('1h', b[i].value));
      ctx.lineTo(x1, Y('1h', b[i].value - s * k * b[i].atr)); ctx.lineTo(x0, Y('1h', b[i - 1].value - s * k * b[i - 1].atr)); ctx.fill();
    }
  }
  const t = w.trades[w.trades.length - 1];
  if (!t || t.exit_time != null) return;
  const x0 = Math.max(0, X('1h', t.time) ?? 0);
  const line = (price, col, label, dash) => {
    const y = Y('1h', price); if (y == null) return;
    ctx.strokeStyle = col; ctx.lineWidth = 1.3; ctx.setLineDash(dash || []); ctx.beginPath(); ctx.moveTo(x0, y); ctx.lineTo(size.width, y); ctx.stroke(); ctx.setLineDash([]);
    ctx.font = '600 10.5px -apple-system, Segoe UI, sans-serif'; ctx.fillStyle = col; ctx.textBaseline = 'bottom'; ctx.fillText(label, size.width - ctx.measureText(label).width - 8, y - 2);
  };
  line(t.entry, '#c8ccd8', `ENTRY ${fmt(t.entry)}`, [4, 4]);
  line(w.band_now, DOWN, `SL (band) ${fmt(w.band_now)}`);
  t.targets.forEach((tp, k) => line(tp, t.target_hits[k] ? '#7dffb8' : UP, `TP${k + 1} ${fmt(tp)}${t.target_hits[k] ? ' hit' : ''}`, t.target_hits[k] ? [] : [2, 3]));
});
C['1h'].candles.attachPrimitive(wavesOverlay);

/* ---- data to charts ---- */
function setCandles(tf) {
  const c = C[tf], d = S.charts[tf], all = d.closed.concat(d.forming);
  const bar = r => ({ time: sec(r.time), open: r.open, high: r.high, low: r.low, close: r.close });
  const lastClosed = S.signals.last_closed[tf];
  if (c.lastClosed !== lastClosed) { c.candles.setData(all.map(bar)); c.lastClosed = lastClosed; }
  else if (d.forming.length) c.candles.update(bar(d.forming[d.forming.length - 1]));
  if (c.first) { c.chart.timeScale().setVisibleLogicalRange({ from: all.length - SHOW[tf], to: all.length + ({ '1d': 46, '1h': 24 }[tf] || 8) }); c.first = false; }
  const last = all[all.length - 1], cls = last.close >= last.open ? 'up' : 'down';
  $('ohlc-' + tf).innerHTML = `O <span class="${cls}">${fmt(last.open)}</span> H <span class="${cls}">${fmt(last.high)}</span> L <span class="${cls}">${fmt(last.low)}</span> C <span class="${cls}">${fmt(last.close)}</span>` + (d.forming.length ? ' <span class="none-t">forming</span>' : '');
}

function setMarkers() {
  const sg = S.signals, al = sg.agreement.alerts[sg.agreement.alerts.length - 1];
  const agree = (tf, key) => (al && al.candles[key]) ? [{ time: sec(al.candles[key]), position: 'aboveBar', color: '#c9a6ff', shape: 'square', text: '3/3 ' + al.side }] : [];
  const sorted = m => m.filter(x => x.time != null).sort((a, b) => a.time - b.time);
  const first = tf => S.charts[tf].closed[0].time;
  const wm = [];
  for (const t of sg.waves.trades) {
    wm.push({ time: sec(t.time), position: t.side === 'long' ? 'belowBar' : 'aboveBar', color: t.side === 'long' ? UP : DOWN, shape: t.side === 'long' ? 'arrowUp' : 'arrowDown', text: t.side === 'long' ? 'LONG' : 'SHORT' });
    t.target_hits.forEach((h, k) => { if (h) wm.push({ time: sec(h), position: t.side === 'long' ? 'aboveBar' : 'belowBar', color: '#7dffb8', shape: 'circle', text: 'TP' + (k + 1) }); });
  }
  C['1h'].markers.setMarkers(sorted(wm.concat(agree('1h', 'waves')).filter(m => m.time >= sec(first('1h')))));
  const nL = sg.liquidity.signals.length;
  const lm = sg.liquidity.signals.map((s, i) => ({ time: sec(s.time), position: s.side === 'long' ? 'belowBar' : 'aboveBar', color: s.side === 'long' ? '#7dffb8' : '#ff7a8a', shape: s.side === 'long' ? 'arrowUp' : 'arrowDown', text: i >= nL - 6 ? 'REV' : '' }));
  C['5m'].markers.setMarkers(sorted(lm.concat(agree('5m', 'liquidity')).filter(m => m.time >= sec(first('5m')))));
  C['1d'].markers.setMarkers(sorted(agree('1d', 'hologram').filter(m => m.time >= sec(first('1d')))));
}

function cards() {
  const sg = S.signals, h = sg.hologram, l = sg.liquidity, w = sg.waves;
  const tcls = { up: 'blu', down: 'mag', range: 'none-t' }[h.trend];
  const pair = a => a.length === 2 ? `${fmt(a[0])} &rarr; ${fmt(a[1])} ${a[1] > a[0] ? '(higher)' : '(lower)'}` : '-';
  $('holo-card').innerHTML = `<h4>STRUCTURE</h4><table>
    <tr><td>Trend</td><td class="${tcls}"><b>${{ up: 'TREND UP', down: 'TREND DOWN', range: 'RANGE' }[h.trend]}</b> since ${day(h.since)}</td></tr>
    <tr><td>Last 2 highs</td><td>${pair(h.last_highs)}</td></tr>
    <tr><td>Last 2 lows</td><td>${pair(h.last_lows)}</td></tr>
    <tr><td>Busiest price, 80d</td><td>${fmt(h.busiest_level)}</td></tr>
    <tr><td>Profiles</td><td>${h.profiles.map(p => p.days + 'd').join(' ')}</td></tr></table>`;
  const price = S.charts['5m'].closed[S.charts['5m'].closed.length - 1].close;
  const live = l.pools.filter(p => p.swept_time == null);
  const near = (type) => { const c = live.filter(p => p.type === type && (type === 'high' ? p.level > price : p.level < price)).sort((a, b) => Math.abs(a.level - price) - Math.abs(b.level - price))[0]; return c ? `${fmt(c.level)}  vol ${c.vol_pct}%` : 'none'; };
  const last = l.signals[l.signals.length - 1];
  $('liq-card').innerHTML = `<div class="t"><span>LIQUIDITY MAP</span><span>${l.n_pools} POOLS</span></div><div class="b">${S.meta.symbol} · 5m · swing ${S.meta.settings.swing_len}
live ${l.n_live} · swept ${l.n_swept}
nearest high above  ${near('high')}
nearest low below   ${near('low')}
reversals ${l.signals.length} · last ${last ? last.side.toUpperCase() + ' ' + utc(last.time) : '-'}</div>`;
  const t = w.trades[w.trades.length - 1];
  $('waves-card').innerHTML = `<table>
    <tr><td>Wave</td><td class="${w.side}"><b>${SIDE[w.side]}</b> since ${utc(w.since)}</td></tr>
    <tr><td>Band now</td><td>${fmt(w.band_now)}</td></tr>
    <tr><td>ATR 14</td><td>${fmt(w.atr)}</td></tr>
    <tr><td>Open trade</td><td>${t ? `${t.side} from ${fmt(t.entry)}, ${t.target_hits.filter(Boolean).length}/3 targets hit` : '-'}</td></tr></table>`;
}

function logPanel() {
  const sg = S.signals, ag = sg.agreement, col = { long: UP, short: DOWN, none: '#3a4058' };
  const row = (name, key, tf, extra) => `<div class="row"><span class="name">${name}</span><span class="bar"><i style="width:100%;background:${col[ag.sides[key]]}"></i></span><span class="val ${ag.sides[key]}">${SIDE[ag.sides[key]]}${ag.candles[key] ? ' · candle ' + (tf === '1d' ? day(ag.candles[key]) : utc(ag.candles[key])) : ''}${extra || ''}</span></div>`;
  const al = ag.alerts[ag.alerts.length - 1];
  $('sides').innerHTML = row('Waves 1h', 'waves', '1h') + row('Liquidity 5m', 'liquidity', '5m') + row('Hologram 1d', 'hologram', '1d', sg.hologram.trend === 'range' ? ' (range)' : '') +
    `<div class="mtf"><span class="name" style="width:118px;color:#7b8298">Wave side by TF</span>${Object.entries(sg.mtf).map(([tf, m]) => `<span class="tf ${m.side}">${tf} ${m.side === 'long' ? '&uarr;' : '&darr;'}</span>`).join('')}
     <span style="margin-left:auto;color:#7b8298">last 3/3: ${al ? `<span class="${al.side}">${al.side.toUpperCase()}</span> ${utc(al.time)}` : 'none yet'}</span></div>`;
  const rows = sg.log.map(r => ({ t: r.known_at, html: `<tr><td>${utc(r.time)}</td><td class="src-${r.source}">${r.source} ${r.tf}</td><td class="${r.side}">${r.side.toUpperCase()}</td><td>${fmt(r.entry)}</td><td>${fmt(r.stop)}</td><td>${r.targets.length ? r.targets.map((x, k) => (r.target_hits[k] ? '<span class="up-t">' + fmt(x, 0) + '</span>' : fmt(x, 0))).join(' / ') : '-'}</td><td class="st">${r.status}</td></tr>` }));
  for (const a of ag.alerts) rows.push({ t: a.time + 0.5, html: `<tr class="alert"><td>${utc(a.time)}</td><td class="src-all">ALL 3 AGREE</td><td class="${a.side}">${a.side.toUpperCase()}</td><td colspan="4">candles that made each agree: waves 1h ${utc(a.candles.waves)} · liquidity 5m ${utc(a.candles.liquidity)} · hologram 1d ${day(a.candles.hologram)} · last to agree: ${a.last_to_agree}</td></tr>` });
  rows.sort((a, b) => b.t - a.t);
  document.querySelector('#log tbody').innerHTML = rows.slice(0, 120).map(r => r.html).join('');
  const el = $('agree');
  el.className = 'agree ' + ag.now;
  el.textContent = ag.now === 'none' ? 'No 3/3 agreement now' : 'ALL 3 AGREE: ' + ag.now.toUpperCase();
}

/* ---- alerts ---- */
let alertsOn = localStorage.getItem('alertsOn') === '1';
function beep() { try { const a = new AudioContext(), o = a.createOscillator(), g = a.createGain(); o.connect(g); g.connect(a.destination); o.frequency.value = 880; g.gain.value = 0.08; o.start(); o.stop(a.currentTime + 0.35); } catch (e) {} }
function checkAlert() {
  const al = S.signals.agreement.alerts, last = al[al.length - 1];
  if (!last) return;
  const seen = Number(localStorage.getItem('lastAlert') || 0);
  if (seen === 0) { localStorage.setItem('lastAlert', last.time); return; }   // first visit: nothing is "new"
  if (last.time > seen) {
    localStorage.setItem('lastAlert', last.time);
    const msg = `ALL 3 AGREE: ${last.side.toUpperCase()} at ${utc(last.time)} UTC. Waves candle ${utc(last.candles.waves)}, liquidity candle ${utc(last.candles.liquidity)}, hologram candle ${day(last.candles.hologram)}.`;
    const b = $('banner'); b.hidden = false; b.className = last.side; b.textContent = msg + ' (signal only, no order placed)';
    if (alertsOn) { beep(); if (window.Notification && Notification.permission === 'granted') new Notification('All 3 indicators agree: ' + last.side.toUpperCase(), { body: msg }); }
  }
}
$('alertBtn').onclick = async () => {
  alertsOn = !alertsOn; localStorage.setItem('alertsOn', alertsOn ? '1' : '0');
  if (alertsOn) { if (window.Notification && Notification.permission === 'default') await Notification.requestPermission(); beep(); }
  btn();
};
function btn() { const b = $('alertBtn'); b.textContent = alertsOn ? 'Alerts are on' : 'Turn on alerts'; b.className = alertsOn ? 'on' : ''; }
btn();

/* ---- loop ---- */
function render() {
  for (const tf of ['1d', '5m', '1h']) setCandles(tf);
  band.setData(S.signals.waves.band.map(p => ({ time: sec(p.time), value: p.value, color: p.side === 1 ? '#27e08f' : '#ff4a3d' })));
  setMarkers(); cards(); logPanel(); checkAlert();
  holoOverlay.refresh(); liqOverlay.refresh(); wavesOverlay.refresh();
  const f = S.charts['5m'], price = (f.forming[0] || f.closed[f.closed.length - 1]).close;
  const d = S.charts['1d'].closed, prev = d[d.length - 1].close, chg = (price / prev - 1) * 100;
  $('symbol').textContent = S.meta.symbol; $('price').textContent = fmt(price);
  $('chg').textContent = `${chg >= 0 ? '+' : ''}${chg.toFixed(2)}% today`; $('chg').className = chg >= 0 ? 'up' : 'down';
  $('exchange').textContent = 'live from ' + S.meta.exchange + (S.error ? ' · last update failed: ' + S.error : '');
  document.title = `${S.meta.symbol} ${fmt(price)}`;
}
let version = -1;
async function poll() {
  try {
    const r = await (await fetch('/api/state')).json();
    if (r.loading) { $('agree').textContent = r.error || 'loading'; }
    else if (r.version !== version) { version = r.version; S = r; render(); }
  } catch (e) { $('exchange').textContent = 'server not reachable'; }
  setTimeout(poll, 5000);
}
poll();
