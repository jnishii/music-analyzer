// 共有用 HTML の画面(見るだけ)。データは window.VIEW(view.py が埋め込む)。外部の読み込みはしない。
// ピアノロールの色・鍵盤・目盛りと合成音(voice)は app.js に合わせてある。編集の機能はない
'use strict';
(function () {
const V = window.VIEW;
const $ = (id) => document.getElementById(id);
const LO = 21, HI = 108, KEYW = 46, RULER = 22, PEDAL = 26, TOP = RULER + PEDAL;
const COLOR = { model: '#2a78d6', user: '#eb6834', cand: '#1baf7a', score: '#6250d6', muted: '#8a8983', weak: '#e34948',
                text: '#0b0b0b', text2: '#52514e', grid: '#e9e8e4', black: '#f1f0ec', surface: '#fcfcfb' };
const KIND_COLOR = { missing: '#E34948', extra: '#E34948', pitch: '#EB6834', rhythm: '#6250D6' };
const JUDG_LABEL = { fixed: '採譜を修正', performance: '演奏どおり', unknown: '不明' };
const NAMES = ['C', 'C#', 'D', 'Eb', 'E', 'F', 'F#', 'G', 'G#', 'A', 'Bb', 'B'];
const pitchName = (p) => NAMES[p % 12] + (Math.floor(p / 12) - 1);
const isBlack = (p) => [1, 3, 6, 8, 10].includes(p % 12);

const notes = V.notes, pedal = V.pedal, diffs = V.diffs, measures = V.measures || [];
const hasScore = !!V.original_svg;
const duration = V.duration || Math.max(1, ...notes.map((n) => n.off));
const pitches = notes.map((n) => n.pitch);
const pLo = Math.max(LO, (pitches.length ? Math.min(...pitches) : 48) - 3);
const pHi = Math.min(HI, (pitches.length ? Math.max(...pitches) : 84) + 3);
const view = { t0: 0, pps: 100 };
const st = { cursor: 0, active: null, playing: false };
const kindsShown = new Set(Object.keys(V.kind_label));

const canvas = $('roll'), ctx = canvas.getContext('2d');
let W = 0, H = 0;
const rowH = () => Math.max(4, (H - TOP) / (pHi - pLo + 1));
const xOf = (t) => KEYW + (t - view.t0) * view.pps;
const tOf = (x) => view.t0 + (x - KEYW) / view.pps;
const yOf = (p) => TOP + (pHi - p) * rowH();

function clampView() { view.t0 = Math.min(Math.max(-0.5, view.t0), Math.max(0, duration - 1)); }
function fit() { view.pps = Math.max(5, (W - KEYW - 10) / duration); view.t0 = 0; }
function resize() {
  const r = canvas.getBoundingClientRect(), dpr = window.devicePixelRatio || 1;
  const first = W === 0;
  W = r.width; H = r.height;
  canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr);
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  if (first) { view.pps = Math.min(120, Math.max(5, (W - KEYW - 10) / duration)); }
  clampView(); draw();
}
let pending = false;
function draw() { if (pending) return; pending = true; requestAnimationFrame(() => { pending = false; render(); }); }

function roundRect(x, y, w, h, r) {
  ctx.beginPath(); r = Math.min(r, w / 2, h / 2);
  ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath();
}
function timeStep() {
  for (const s of [0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60]) if (s * view.pps >= 70) return s;
  return 120;
}
const fmtTime = (t) => { const s = timeStep(), m = Math.floor(t / 60), x = t - 60 * m; return `${m}:${x.toFixed(s < 1 ? 2 : 0).padStart(s < 1 ? 5 : 2, '0')}`; };

function render() {
  const rh = rowH(), t1 = tOf(W), f = '"Hiragino Sans", sans-serif';
  ctx.clearRect(0, 0, W, H); ctx.fillStyle = COLOR.surface; ctx.fillRect(0, 0, W, H);
  ctx.save(); ctx.beginPath(); ctx.rect(KEYW, TOP, W - KEYW, H - TOP); ctx.clip();
  for (let p = pLo; p <= pHi; p++) {
    const y = yOf(p);
    if (isBlack(p)) { ctx.fillStyle = COLOR.black; ctx.fillRect(KEYW, y, W - KEYW, rh); }
    if (p % 12 === 0) { ctx.fillStyle = COLOR.grid; ctx.fillRect(KEYW, y + rh - 1, W - KEYW, 1); }
  }
  const st0 = timeStep(); ctx.fillStyle = COLOR.grid;
  for (let t = Math.ceil(view.t0 / st0) * st0; t < t1; t += st0) ctx.fillRect(Math.round(xOf(t)), TOP, 1, H - TOP);
  // 小節の線(楽譜があるとき)
  if (measures.length) {
    ctx.fillStyle = 'rgba(98,80,214,.25)';
    for (const m of measures) if (m.t0 >= view.t0 && m.t0 <= t1) ctx.fillRect(Math.round(xOf(m.t0)), TOP, 1, H - TOP);
  }
  const act = diffs.find((d) => d.key === st.active);
  for (const n of notes) {
    if (n.off < view.t0 || n.on > t1) continue;
    const x = xOf(n.on), w = Math.max(3, (n.off - n.on) * view.pps), y = yOf(n.pitch);
    const c = n.src === 'cand' ? COLOR.cand : n.src === 'score' ? COLOR.score : (n.src === 'user' || n.edited) ? COLOR.user : COLOR.model;
    ctx.globalAlpha = 0.3 + 0.7 * Math.min(1, n.vel / 110); ctx.fillStyle = c;
    roundRect(x, y + 1, w, rh - 2, 2); ctx.fill(); ctx.globalAlpha = 1;
    if (n.weak) { ctx.setLineDash([3, 2]); ctx.strokeStyle = COLOR.weak; ctx.lineWidth = 1.5; roundRect(x, y + 1, w, rh - 2, 2); ctx.stroke(); ctx.setLineDash([]); }
    if (act && act.note_id === n.id) { ctx.strokeStyle = COLOR.text; ctx.lineWidth = 2; roundRect(x, y + 1, w, rh - 2, 2); ctx.stroke(); }
  }
  if (act && act.suggestion && act.suggestion.action === 'add') {   // 提案の音(まだ足していない)
    const n = act.suggestion.note, x = xOf(n.on), w = Math.max(3, (n.off - n.on) * view.pps), y = yOf(n.pitch);
    ctx.setLineDash([4, 3]); ctx.strokeStyle = COLOR.score; ctx.lineWidth = 2; ctx.strokeRect(x + 0.5, y + 1.5, w - 1, rh - 3); ctx.setLineDash([]);
  }
  ctx.restore();
  // 鍵盤
  ctx.fillStyle = '#fff'; ctx.fillRect(0, TOP, KEYW, H - TOP);
  ctx.save(); ctx.beginPath(); ctx.rect(0, TOP, KEYW, H - TOP); ctx.clip();
  ctx.font = '10px ' + f; ctx.textBaseline = 'middle';
  for (let p = pLo; p <= pHi; p++) {
    const y = yOf(p);
    if (isBlack(p)) { ctx.fillStyle = '#3a3936'; ctx.fillRect(0, y, KEYW * 0.6, rh); }
    if (p % 12 === 0) { ctx.fillStyle = COLOR.grid; ctx.fillRect(0, y + rh - 1, KEYW, 1); ctx.fillStyle = COLOR.text2; ctx.fillText(pitchName(p), KEYW * 0.62, y + rh / 2); }
  }
  ctx.restore();
  ctx.fillStyle = COLOR.grid; ctx.fillRect(KEYW - 1, TOP, 1, H - TOP);
  // 目盛り
  ctx.fillStyle = '#fff'; ctx.fillRect(0, 0, W, RULER); ctx.fillStyle = COLOR.grid; ctx.fillRect(KEYW, RULER - 1, W - KEYW, 1);
  ctx.fillStyle = COLOR.text2; ctx.font = '11px ' + f; ctx.textBaseline = 'middle';
  for (let t = Math.max(0, Math.ceil(view.t0 / st0) * st0); t < t1; t += st0) {
    const x = Math.round(xOf(t)); if (x < KEYW) continue;
    ctx.fillRect(x, RULER - 6, 1, 6); ctx.fillText(fmtTime(t), x + 3, RULER / 2 - 1);
  }
  // ペダル
  const y = RULER;
  ctx.fillStyle = '#fff'; ctx.fillRect(0, y, W, PEDAL); ctx.fillStyle = COLOR.grid; ctx.fillRect(KEYW, y + PEDAL - 1, W - KEYW, 1);
  ctx.fillStyle = COLOR.text2; ctx.font = '10px ' + f; ctx.fillText('ペダル', 6, y + PEDAL / 2);
  ctx.save(); ctx.beginPath(); ctx.rect(KEYW, y, W - KEYW, PEDAL); ctx.clip();
  for (const [a, b] of pedal) {
    if (b < view.t0 || a > t1) continue;
    ctx.fillStyle = COLOR.model; ctx.globalAlpha = 0.45; roundRect(xOf(a), y + 6, Math.max(2, (b - a) * view.pps), PEDAL - 12, 2); ctx.fill(); ctx.globalAlpha = 1;
  }
  ctx.restore();
  const xc = xOf(st.cursor);
  if (xc >= KEYW && xc <= W) { ctx.fillStyle = st.playing ? COLOR.user : COLOR.text; ctx.fillRect(Math.round(xc), 0, 1.5, H); }
}

// ---- 操作(拡大縮小・横にずらす・目盛りから再生)
const zoom = (k) => { const tc = tOf((KEYW + W) / 2); view.pps = Math.min(4000, Math.max(5, view.pps * k)); view.t0 = tc - (W - KEYW) / 2 / view.pps; clampView(); draw(); };
$('btn-zoom-in').onclick = () => zoom(1.4);
$('btn-zoom-out').onclick = () => zoom(1 / 1.4);
$('btn-fit').onclick = () => { fit(); draw(); };
canvas.addEventListener('wheel', (e) => {
  e.preventDefault();
  if (e.ctrlKey || e.metaKey) {
    const t = tOf(e.offsetX); view.pps = Math.min(4000, Math.max(5, view.pps * Math.exp(-e.deltaY * 0.01)));
    view.t0 = t - (e.offsetX - KEYW) / view.pps;
  } else view.t0 += (Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY) / view.pps;
  clampView(); draw();
}, { passive: false });
let drag = null;
canvas.addEventListener('mousedown', (e) => {
  if (e.offsetY < RULER && e.offsetX > KEYW) { st.cursor = Math.max(0, tOf(e.offsetX)); play(st.cursor); draw(); return; }
  drag = { x: e.clientX, t0: view.t0 }; canvas.style.cursor = 'grabbing';
});
window.addEventListener('mousemove', (e) => { if (drag) { view.t0 = drag.t0 - (e.clientX - drag.x) / view.pps; clampView(); draw(); } });
window.addEventListener('mouseup', () => { drag = null; canvas.style.cursor = 'grab'; });
window.addEventListener('resize', resize);

// ---- 違いの一覧と判定
const diffTime = (d) => {
  if (d.time !== undefined && d.time !== null) return d.time;
  const m = measures.find((x) => String(x.n) === String(d.measure)); return m ? m.t0 : 0;
};
const KIND_LABEL = V.kind_label;
function shownDiffs() {
  const s = $('diff-status').value;
  return diffs.filter((d) => kindsShown.has(d.kind) && (s === 'all' || (s === 'todo' ? !d.judgment : !!d.judgment)));
}
function renderDiffs() {
  const done = diffs.filter((d) => d.judgment).length;
  $('diff-summary').textContent = `違い ${diffs.length} 件(判定済み ${done})`;
  const cnt = (k) => diffs.filter((d) => d.kind === k).length;
  $('diff-kinds').innerHTML = Object.keys(KIND_LABEL).map((k) =>
    `<label><input type="checkbox" data-k="${k}" ${kindsShown.has(k) ? 'checked' : ''}><span style="color:${KIND_COLOR[k]}">●</span>${KIND_LABEL[k]} ${cnt(k)}</label>`).join('');
  $('diff-kinds').querySelectorAll('input').forEach((el) => {
    el.onchange = () => { el.checked ? kindsShown.add(el.dataset.k) : kindsShown.delete(el.dataset.k); renderDiffs(); };
  });
  const ol = $('diff-list'); ol.innerHTML = '';
  for (const d of shownDiffs().slice(0, 500)) {
    const li = document.createElement('li');
    li.className = d.key === st.active ? 'active' : '';
    li.innerHTML = `<div class="head"><span class="kind" style="color:${KIND_COLOR[d.kind]}">● ${KIND_LABEL[d.kind]}</span>` +
      `<span class="m">${d.measure}小節 ${(d.beat + 1).toFixed(2).replace(/\.?0+$/, '')}拍</span>` +
      `<span class="badge ${d.judgment || ''}">${d.judgment ? JUDG_LABEL[d.judgment] : '未判定'}</span></div>` +
      `<div class="desc"></div><div class="why"></div>`;
    li.querySelector('.desc').textContent = d.desc; li.querySelector('.why').textContent = d.reason || '';
    li.onclick = () => selectDiff(d);
    ol.appendChild(li);
  }
}
$('diff-status').onchange = renderDiffs;

function selectDiff(d) {
  st.active = d.key;
  const t = diffTime(d), span = (W - KEYW) / view.pps;
  view.t0 = t - span * 0.35; st.cursor = Math.max(0, t - 0.5); clampView();
  revealMeasure($('sheet-orig'), d.measure, true); revealMeasure($('sheet-perf'), d.measure, true);
  renderDiffs(); draw();
}

// ---- 楽譜(Verovio の SVG。小節は g.measure[data-n])
const measureEl = (sheet, n) => sheet.querySelector(`g.measure[data-n="${CSS.escape(String(n))}"]`);
function measureRect(m) {
  const lines = m.querySelectorAll(':scope > g.staff > path');
  if (!lines.length) return m.getBoundingClientRect();
  let l = Infinity, t = Infinity, r = -Infinity, b = -Infinity;
  for (const x of lines) { const q = x.getBoundingClientRect(); l = Math.min(l, q.left); t = Math.min(t, q.top); r = Math.max(r, q.right); b = Math.max(b, q.bottom); }
  return { left: l, top: t - 12, width: r - l, height: b - t + 24, bottom: b + 12 };
}
function placeBox(sheet, m, cls) {
  const sr = sheet.getBoundingClientRect(), r = measureRect(m);
  let el = cls === 'cur' ? sheet.querySelector('.hl.cur') : null;
  if (!el) { el = document.createElement('div'); el.className = 'hl' + (cls ? ' ' + cls : ''); sheet.appendChild(el); }
  el.style.left = (r.left - sr.left - 4) + 'px'; el.style.top = (r.top - sr.top + sheet.scrollTop - 4) + 'px';
  el.style.width = (r.width + 8) + 'px'; el.style.height = (r.height + 8) + 'px';
  return el;
}
function revealMeasure(sheet, n, flash) {
  const m = measureEl(sheet, n);
  if (!m) return;
  const sr = sheet.getBoundingClientRect(), mr = measureRect(m);
  if (mr.top < sr.top + 10 || mr.bottom > sr.bottom - 10) sheet.scrollTop += mr.top - sr.top - 20;
  if (flash) { const el = placeBox(sheet, m, ''); setTimeout(() => { el.style.opacity = 0; }, 1200); setTimeout(() => el.remove(), 2600); }
}
let lastFollow = null;
function followScore() {
  if (!hasScore || !measures.length) return;
  const m = measures.find((x) => st.cursor >= x.t0 && st.cursor < x.t1);
  if (!m || m.n === lastFollow) return;
  lastFollow = m.n;
  for (const sheet of [$('sheet-orig'), $('sheet-perf')]) {
    revealMeasure(sheet, m.n, false);
    const el = measureEl(sheet, m.n); if (el) placeBox(sheet, el, 'cur');
  }
}
for (const id of ['sheet-orig', 'sheet-perf']) {
  $(id).addEventListener('click', (e) => {
    const g = e.target.closest('g.measure'); if (!g) return;
    const m = measures.find((x) => String(x.n) === g.dataset.n); if (!m) return;
    const span = (W - KEYW) / view.pps;
    st.cursor = m.t0; view.t0 = m.t0 - span * 0.1; clampView(); lastFollow = null; followScore(); draw();
    if (st.playing) play(st.cursor);
  });
}

// ---- 再生(録音と音符の合成音。app.js の voice と同じ音)
let actx = null, synth = null, recGain = null, audioBuf = null, audioReady = null;
function voice(when, dur, pitch, vel, dest) {
  const f = 440 * Math.pow(2, (pitch - 69) / 12), peak = 0.22 * Math.pow(vel / 127, 1.5), tau = 0.4 + 2.2 * (HI - pitch) / (HI - LO);
  const g = actx.createGain(), lp = actx.createBiquadFilter();
  lp.type = 'lowpass'; lp.frequency.value = Math.min(9000, f * 8);
  const o1 = actx.createOscillator(), o2 = actx.createOscillator(), g2 = actx.createGain();
  o1.type = 'triangle'; o1.frequency.value = f; o2.type = 'sine'; o2.frequency.value = 2 * f; g2.gain.value = 0.3;
  o1.connect(g); o2.connect(g2); g2.connect(g); g.connect(lp); lp.connect(dest);
  g.gain.setValueAtTime(0, when); g.gain.linearRampToValueAtTime(peak, when + 0.004);
  g.gain.setTargetAtTime(0, when + 0.004, tau); g.gain.setTargetAtTime(0, when + Math.max(0.03, dur), 0.04);
  const end = when + Math.max(0.03, dur) + 0.3;
  o1.start(when); o2.start(when); o1.stop(end); o2.stop(end);
  return { g, end };
}
function ensureAudio() {
  if (actx) return;
  actx = new (window.AudioContext || window.webkitAudioContext)();
  const comp = actx.createDynamicsCompressor(); comp.connect(actx.destination);
  synth = actx.createGain(); synth.gain.value = 0.6; synth.connect(comp);
  recGain = actx.createGain(); recGain.gain.value = 0.8; recGain.connect(actx.destination);
  if (V.audio) {
    const bin = atob(V.audio), u8 = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) u8[i] = bin.charCodeAt(i);
    audioReady = actx.decodeAudioData(u8.buffer).then((b) => { audioBuf = b; }).catch(() => { $('sub').textContent += '(録音を読み込めませんでした)'; });
  }
}
const pl = { src: null, timer: null, voices: [], queue: [], qi: 0, from: 0, start: 0 };
const mode = () => document.querySelector('input[name=mode]:checked').value;
async function play(from) {
  ensureAudio(); stop();
  if (audioReady) await audioReady;
  if (actx.state === 'suspended') await actx.resume();
  const m = mode();
  st.playing = true; pl.from = from; pl.start = actx.currentTime + 0.06;
  if (m !== 'midi' && audioBuf) { pl.src = actx.createBufferSource(); pl.src.buffer = audioBuf; pl.src.connect(recGain); pl.src.start(pl.start, Math.max(0, from)); }
  pl.queue = m !== 'audio' ? notes.filter((n) => n.on >= from).sort((a, b) => a.on - b.on) : [];
  pl.qi = 0;
  pl.timer = setInterval(schedule, 25); schedule();
  $('btn-play').textContent = '■ 停止'; tick();
}
function schedule() {
  const now = actx.currentTime - pl.start + pl.from;
  if (now > duration + 0.5) { stop(); return; }
  while (pl.qi < pl.queue.length && pl.queue[pl.qi].on < now + 0.3) {
    const n = pl.queue[pl.qi++]; pl.voices.push(voice(pl.start + (n.on - pl.from), n.off - n.on, n.pitch, n.vel, synth));
  }
  pl.voices = pl.voices.filter((v) => v.end > actx.currentTime);
}
function tick() {
  if (!st.playing) return;
  st.cursor = pl.from + Math.max(0, actx.currentTime - pl.start);
  const span = (W - KEYW) / view.pps;
  if (st.cursor > view.t0 + span * 0.9 || st.cursor < view.t0) { view.t0 = st.cursor - span * 0.1; clampView(); }
  followScore(); draw(); requestAnimationFrame(tick);
}
function stop() {
  if (pl.src) { try { pl.src.stop(); } catch (e) { /* 停止済み */ } pl.src = null; }
  clearInterval(pl.timer); pl.timer = null;
  if (actx) for (const v of pl.voices) { v.g.gain.cancelScheduledValues(actx.currentTime); v.g.gain.setTargetAtTime(0, actx.currentTime, 0.02); }
  pl.voices = []; st.playing = false; $('btn-play').textContent = '▶ 再生'; draw();
}
$('btn-play').onclick = () => (st.playing ? stop() : play(st.cursor));
window.addEventListener('keydown', (e) => { if (e.code === 'Space' && !/INPUT|SELECT|BUTTON/.test(e.target.tagName)) { e.preventDefault(); $('btn-play').click(); } });

// ---- 見出し・件数・記録
function init() {
  $('name').textContent = V.name;
  $('sub').textContent = `書き出し ${V.exported_at}。音 ${notes.length}、ペダル ${pedal.length}、${Math.round(duration)} 秒。` + (V.note ? ' ' + V.note : '');
  if (!V.audio) {   // 録音がないときは合成音だけ
    document.querySelector('input[name=mode][value=midi]').checked = true;
    document.querySelector('input[name=mode][value=audio]').parentNode.hidden = true;
    document.querySelector('input[name=mode][value=both]').parentNode.hidden = true;
  }
  $('diff-empty').hidden = hasScore; $('diff-tools').hidden = !hasScore;
  $('scores').hidden = !hasScore; $('noscore').hidden = hasScore;
  if (hasScore) { $('sheet-orig').innerHTML = V.original_svg; $('sheet-perf').innerHTML = V.performance_svg; renderDiffs(); }
  const rows = V.info.slice();
  const o = V.onset;
  if (o) rows.push(['発音時刻の確認', `${o.total} 音(動かした ${o.moved}、候補を採用 ${o.candidate}、不明の印 ${o.unclear})`]);
  const dl = $('info-list');
  for (const [k, v] of rows) {
    dl.insertAdjacentHTML('beforeend', '<dt></dt><dd></dd>');
    dl.lastElementChild.textContent = v; dl.lastElementChild.previousElementSibling.textContent = k;
  }
  resize();
}
init();
})();
