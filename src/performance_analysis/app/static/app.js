// 演奏の分析: 横に伸びるタイムライン(時刻が横軸)に、1段の楽譜・和声と句の帯・MIDI ロール・グラフを並べる。
// ロールでは、楽譜の各音について、局所テンポの曲線から予測した発音(細い印)と実際の発音(棒)を線で結び、ずれを色で示す。
// 演奏のデータは直さない(読むだけ)。
// 時間の軸・鍵盤・目盛り・1段の楽譜の置き方・和声の帯・合成音は、採譜 GUI(piano_transcribe/annotator/static/app.js)を
// 写して、編集の機能を除いたもの(パッケージの依存の向きのため共有せずに写した。T42)
'use strict';

const $ = (id) => document.getElementById(id);
const LO = 21, HI = 108;            // ピアノの音域
const KEYW = 46, RULER = 22, TOP = RULER;
const COLOR = { early: [42, 120, 214], mid: [138, 137, 131], late: [235, 104, 52], score: '#6250d6', weak: '#e34948',
                extra: '#8a8983', text: '#0b0b0b', text2: '#52514e', grid: '#e9e8e4', black: '#f1f0ec', surface: '#fcfcfb',
                play: '#eb6834' };
const DEV_MAX = 60;   // ms。ずれの色はここで飽和する
const VZ_MAX = 2;     // ベロシティ(velocity_z)の色はここで飽和する
const NAMES = ['C', 'C#', 'D', 'Eb', 'E', 'F', 'F#', 'G', 'G#', 'A', 'Bb', 'B'];
const pitchName = (p) => NAMES[p % 12] + (Math.floor(p / 12) - 1);
const isBlack = (p) => [1, 3, 6, 8, 10].includes(p % 12);
const escapeHtml = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

// ---- 状態
const S = {
  data: null, req: null, opts: null,
  view: { t0: 0, pps: 120, y0: 0, rowH: 9 },
  cursor: 0, sel: null, hover: null,
  byId: new Map(),     // 楽譜の音符ID -> 楽譜の音
  audioBuf: null, audioKey: '',
};
const canvas = $('roll'), g = canvas.getContext('2d');
let W = 0, H = 0;
function status(msg) { $('status').textContent = msg; }

// ---- 座標(すべての段で共通の時間の軸。左の KEYW は段の名前・鍵盤)
const xOf = (t) => KEYW + (t - S.view.t0) * S.view.pps;
const tOf = (x) => S.view.t0 + (x - KEYW) / S.view.pps;
const yOf = (p) => TOP + (HI - p) * S.view.rowH - S.view.y0;
const pOf = (y) => Math.round(HI - (y + S.view.y0 - TOP) / S.view.rowH + 0.5);
const duration = () => (S.data ? S.data.duration : 1);

function resize() {
  const r = canvas.getBoundingClientRect(), dpr = window.devicePixelRatio || 1;
  W = r.width; H = r.height;
  canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr);
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  clampView(); draw();
}
function clampView() {
  const v = S.view;
  const maxY = Math.max(0, (HI - LO + 1) * v.rowH - (H - TOP));
  v.y0 = Math.min(Math.max(0, v.y0), maxY);
  v.t0 = Math.min(Math.max(-0.5, v.t0), Math.max(0, duration() - 1));
}
const ROW_MIN = 3, ROW_MAX = 28;
function vzoom(f, py) {
  const v = S.view, y = py === undefined ? (TOP + H) / 2 : py;
  const p = HI + 0.5 - (y + v.y0 - TOP) / v.rowH;
  v.rowH = Math.min(ROW_MAX, Math.max(ROW_MIN, v.rowH * f));
  v.y0 = (HI + 0.5 - p) * v.rowH - (y - TOP);
  clampView(); draw();
}
function fitPitch() {
  if (!S.data) return;
  const ps = [...S.data.notes.map((n) => n.pitch), ...S.data.score_notes.map((n) => n.pitch).filter((p) => p != null)];
  if (!ps.length) return;
  const lo = Math.max(LO, Math.min(...ps) - 2), hi = Math.min(HI, Math.max(...ps) + 2);
  const h = H - TOP;
  if (h <= 0) return;
  S.view.rowH = Math.min(ROW_MAX, Math.max(ROW_MIN, h / (hi - lo + 1)));
  S.view.y0 = (HI - hi) * S.view.rowH;
  clampView();
}
const zoom = (f, x = (KEYW + W) / 2) => {
  const t = tOf(x);
  S.view.pps = Math.min(4000, Math.max(3, S.view.pps * f));
  S.view.t0 = t - (x - KEYW) / S.view.pps;
  clampView(); draw();
};
function fitAll() { S.view.pps = Math.max(3, (W - KEYW - 10) / Math.max(1, duration())); S.view.t0 = 0; clampView(); draw(); }

// ---- 楽譜の位置(四分音符) -> 時刻: 局所テンポの曲線の点(サーバーの data.BeatTime と同じ。両端の外は端の傾きで延ばす)
function beatTime(q) {
  const a = S.data.tempo, n = a.length;
  if (!n) return q * 0.5;
  const spb = (i) => (a[i][2] ? 60 / a[i][2] : 0.5);
  if (q <= a[0][0]) return a[0][1] + (q - a[0][0]) * spb(0);
  if (q >= a[n - 1][0]) return a[n - 1][1] + (q - a[n - 1][0]) * spb(n - 1);
  let lo = 0, hi = n - 1;
  while (hi - lo > 1) { const m = (lo + hi) >> 1; if (a[m][0] <= q) lo = m; else hi = m; }
  return a[lo][1] + (a[hi][1] - a[lo][1]) * (q - a[lo][0]) / (a[hi][0] - a[lo][0]);
}

// ---- 色
const mix = (a, b, k) => a.map((v, i) => Math.round(v + (b[i] - v) * k));
const rgb = (c, a = 1) => `rgba(${c[0]},${c[1]},${c[2]},${a})`;
function devColor(dev) {
  if (dev == null) return COLOR.mid;
  const k = Math.max(-1, Math.min(1, dev / DEV_MAX));
  return k < 0 ? mix(COLOR.mid, COLOR.early, -k) : mix(COLOR.mid, COLOR.late, k);
}
const velAlpha = (vel) => 0.3 + 0.7 * Math.min(1, (vel || 0) / 110);
const vzAlpha = (vz) => 0.18 + 0.82 * Math.max(0, Math.min(1, ((vz || 0) + VZ_MAX) / (2 * VZ_MAX)));

// ---- 描画
let drawPending = false;
function draw() {
  if (drawPending) return;
  drawPending = true;
  requestAnimationFrame(() => { drawPending = false; render(); });
}

function roundRect(c, x, y, w, h, r) {
  c.beginPath(); r = Math.min(r, w / 2, h / 2);
  c.moveTo(x + r, y); c.arcTo(x + w, y, x + w, y + h, r); c.arcTo(x + w, y + h, x, y + h, r);
  c.arcTo(x, y + h, x, y, r); c.arcTo(x, y, x + w, y, r); c.closePath();
}
function timeStep() {
  for (const s of [0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60]) if (s * S.view.pps >= 70) return s;
  return 120;
}
const fmtTime = (t) => { const s = timeStep(), m = Math.floor(t / 60), x = t - 60 * m; return `${m}:${x.toFixed(s < 1 ? 2 : 0).padStart(s < 1 ? 5 : 2, '0')}`; };

function render() {
  g.clearRect(0, 0, W, H);
  g.fillStyle = COLOR.surface; g.fillRect(0, 0, W, H);
  if (!S.data) return;
  const v = S.view, t1 = tOf(W);
  g.save();
  g.beginPath(); g.rect(KEYW, TOP, W - KEYW, H - TOP); g.clip();
  for (let p = LO; p <= HI; p++) {
    const y = yOf(p);
    if (y > H || y + v.rowH < TOP) continue;
    if (isBlack(p)) { g.fillStyle = COLOR.black; g.fillRect(KEYW, y, W - KEYW, v.rowH); }
    if (p % 12 === 0) { g.fillStyle = COLOR.grid; g.fillRect(KEYW, y + v.rowH - 1, W - KEYW, 1); }
  }
  const st = timeStep();
  g.fillStyle = COLOR.grid;
  for (let t = Math.ceil(v.t0 / st) * st; t < t1; t += st) g.fillRect(Math.round(xOf(t)), TOP, 1, H - TOP);
  drawMeasureLines(t1);
  drawNotes(t1);
  g.restore();
  drawKeys();
  drawRuler();
  const xc = xOf(S.cursor);
  if (xc >= KEYW && xc <= W) { g.fillStyle = player.playing ? COLOR.play : COLOR.text; g.fillRect(Math.round(xc), 0, 1.5, H); }
  markPlaying();
  updateStrip();
  drawHarm();
  drawIdy();
  drawGraph();
}

// 小節の線と番号、句の頭(楽曲分析があれば太い破線)
function drawMeasureLines(t1) {
  g.font = '10px "Hiragino Sans", sans-serif'; g.textBaseline = 'top';
  let lastX = -Infinity;
  for (const m of S.data.measures) {
    if (m.t0 < S.view.t0 || m.t0 > t1) continue;
    const x = Math.round(xOf(m.t0));
    g.fillStyle = 'rgba(98, 80, 214, .35)'; g.fillRect(x, TOP, 1, H - TOP);
    if (x - lastX < 24) continue;
    lastX = x;
    const label = String(m.n), w = g.measureText(label).width + 6;
    g.fillStyle = 'rgba(255,255,255,.85)'; g.fillRect(x + 1, TOP + 1, w, 13);
    g.fillStyle = COLOR.score; g.fillText(label, x + 4, TOP + 2);
  }
  const h = S.data.harmony;
  if (h && $('show-harm').checked) {
    g.strokeStyle = 'rgba(11,11,11,.35)'; g.lineWidth = 1.5; g.setLineDash([4, 4]);
    for (const q of h.phrases) {
      const x = Math.round(xOf(beatTime(q))) + 0.5;
      if (x < KEYW || x > W) continue;
      g.beginPath(); g.moveTo(x, TOP); g.lineTo(x, H); g.stroke();
    }
    g.setLineDash([]);
  }
}

// 演奏の音(棒)と、楽譜の音の予測の発音(細い印)・ずれの線・弾かれなかった音(破線の枠)
function drawNotes(t1) {
  const v = S.view, rh = v.rowH, byColor = $('color-by').value, showPred = $('show-pred').checked;
  // 演奏の音
  for (const n of S.data.notes) {
    if (n.off < v.t0 || n.on > t1) continue;
    const x = xOf(n.on), w = Math.max(3, (n.off - n.on) * v.pps), y = yOf(n.pitch);
    const s = n.sid ? S.byId.get(n.sid) : null;
    if (!s || n.status !== 0) {   // 楽譜にない音・装飾の音: 枠だけ(ずれの中間の灰色と見分けるため)
      g.fillStyle = '#fff'; g.strokeStyle = COLOR.extra; g.lineWidth = 1.5;
      roundRect(g, x + 0.5, y + 1.5, w - 1, rh - 3, 2); g.fill(); g.stroke();
    } else {
      g.globalAlpha = byColor === 'vel' ? vzAlpha(s.vz) : velAlpha(n.vel);
      g.fillStyle = byColor === 'vel' ? COLOR.score : rgb(devColor(s.dev));
      roundRect(g, x, y + 1, w, rh - 2, 2); g.fill();
      g.globalAlpha = 1;
    }
    if (n.err) {   // 音高の誤り
      g.strokeStyle = COLOR.weak; g.lineWidth = 1.5; roundRect(g, x, y + 1, w, rh - 2, 2); g.stroke();
    }
    if (s && S.sel === s.id) { g.strokeStyle = COLOR.text; g.lineWidth = 2; roundRect(g, x, y + 1, w, rh - 2, 2); g.stroke(); }
  }
  // 楽譜の音: 予測の発音と、実際の発音との線
  for (const s of S.data.score_notes) {
    if (s.pitch == null || s.pred == null) continue;
    const end = s.pred + Math.max(0.05, s.dur || 0);
    if (Math.max(end, s.on ?? -Infinity) < v.t0 || Math.min(s.pred, s.on ?? Infinity) > t1) continue;
    const xp = xOf(s.pred), y = yOf(s.pitch);
    if (s.status === 'missing') {
      g.setLineDash([3, 2]); g.strokeStyle = COLOR.weak; g.lineWidth = 1.5;
      g.strokeRect(xp + 0.5, y + 1.5, Math.max(3, (end - s.pred) * v.pps) - 1, rh - 3); g.setLineDash([]);
      continue;
    }
    if (!showPred) continue;
    g.fillStyle = COLOR.score; g.fillRect(Math.round(xp) - 1, y - 1, 2, rh + 2);
    if (s.on != null && Math.abs(xOf(s.on) - xp) > 1.5) {
      g.strokeStyle = rgb(devColor(s.dev), 0.95); g.lineWidth = 1.5;
      g.beginPath(); g.moveTo(xp, y + rh / 2); g.lineTo(xOf(s.on), y + rh / 2); g.stroke();
    }
  }
}

function drawRuler() {
  g.fillStyle = '#fff'; g.fillRect(KEYW, 0, W - KEYW, RULER);
  g.fillStyle = COLOR.grid; g.fillRect(KEYW, RULER - 1, W - KEYW, 1);
  g.fillStyle = COLOR.text2; g.font = '11px "Hiragino Sans", sans-serif'; g.textBaseline = 'middle';
  const st = timeStep();
  for (let t = Math.max(0, Math.ceil(S.view.t0 / st) * st); t < tOf(W); t += st) {
    const x = Math.round(xOf(t));
    if (x < KEYW) continue;
    g.fillRect(x, RULER - 6, 1, 6);
    g.fillText(fmtTime(t), x + 3, RULER / 2 - 1);
  }
}

function drawKeys() {
  g.fillStyle = '#fff'; g.fillRect(0, TOP, KEYW, H - TOP);
  g.save(); g.beginPath(); g.rect(0, TOP, KEYW, H - TOP); g.clip();
  g.font = '10px "Hiragino Sans", sans-serif'; g.textBaseline = 'middle';
  for (let p = LO; p <= HI; p++) {
    const y = yOf(p);
    if (isBlack(p)) { g.fillStyle = '#3a3936'; g.fillRect(0, y, KEYW * 0.6, S.view.rowH); }
    if (p % 12 === 0) {
      g.fillStyle = COLOR.grid; g.fillRect(0, y + S.view.rowH - 1, KEYW, 1);
      g.fillStyle = COLOR.text2; g.fillText(pitchName(p), KEYW * 0.62, y + S.view.rowH / 2);
    }
  }
  g.restore();
  g.fillStyle = COLOR.grid; g.fillRect(KEYW - 1, TOP, 1, H - TOP);
  g.fillStyle = '#fff'; g.fillRect(0, 0, KEYW, TOP);
}

// ---- 1段の楽譜: 楽譜の横位置と時刻を、楽譜の音の「予測の発音」で結ぶ(局所テンポの曲線に沿って置く)。
// 倍率は、表示している時間の範囲の楽譜がおおよそ画面の幅に入るように選ぶ(読める範囲に限る。annotator と同じ)
const STRIP = { svg: null, vbW: 0, vbH: 0, k0: 1, noteX: new Map(), anchors: [], k: 1, left: 0 };
const STRIP_H = 110, LINK_H = 26;
const STRIP_RATIO = 120 / 110;   // 楽譜の幅は 1秒 = 段の高さ × これ(alignment/notation.py の STRIP_RATIO と同じ)

function stripVisible() { return !!S.data && !!S.data.strip_svg && $('show-strip').checked; }
function setStrip() {
  const view = $('strip-view');
  view.innerHTML = S.data ? S.data.strip_svg || '' : '';
  STRIP.svg = view.querySelector('svg');
  STRIP.noteX = new Map(); STRIP.anchors = [];
  $('strip').hidden = !stripVisible() || !STRIP.svg;
  if ($('strip').hidden) return;
  const svg = STRIP.svg;
  const vb = svg.getAttribute('viewBox').split(/\s+/).map(Number);
  STRIP.vbW = vb[2]; STRIP.vbH = vb[3]; STRIP.k0 = (STRIP_H - 12) / STRIP.vbH;
  svg.style.width = STRIP.vbW + 'px'; svg.style.height = STRIP.vbH + 'px'; svg.style.left = '0px';
  const base = svg.getBoundingClientRect().left;
  for (const el of svg.querySelectorAll('g.note[id^="n-"]')) {
    const r = (el.querySelector('.notehead') || el).getBoundingClientRect();
    if (r.width) STRIP.noteX.set(el.id.slice(2), r.left - base + r.width / 2);
  }
  const pts = [];
  for (const s of S.data.score_notes) {
    const x = STRIP.noteX.get(s.id);
    if (x !== undefined && s.pred != null) pts.push([s.pred, x]);
  }
  pts.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  for (const p of pts) {   // 時刻も横位置も増える点だけ
    const q = STRIP.anchors[STRIP.anchors.length - 1];
    if (!q || (p[0] > q[0] + 0.02 && p[1] > q[1] + 1)) STRIP.anchors.push(p);
  }
}
function stripX(t) {
  const a = STRIP.anchors, n = a.length, r = STRIP.vbH * STRIP_RATIO;
  if (!n) return t * r;
  if (t <= a[0][0]) return a[0][1] + (t - a[0][0]) * r;
  if (t >= a[n - 1][0]) return a[n - 1][1] + (t - a[n - 1][0]) * r;
  let lo = 0, hi = n - 1;
  while (hi - lo > 1) { const m = (lo + hi) >> 1; if (a[m][0] <= t) lo = m; else hi = m; }
  const [t0, x0] = a[lo], [t1, x1] = a[hi];
  return x0 + (x1 - x0) * (t - t0) / (t1 - t0);
}
function updateStrip() {
  if (!STRIP.svg || $('strip').hidden) return;
  const vw = W - KEYW, tl = S.view.t0, tr = tOf(W), tc = (tl + tr) / 2;
  const span = Math.max(1, stripX(tr) - stripX(tl));
  const k = Math.min(STRIP.k0, Math.max(STRIP.k0 * 0.45, vw / span));
  const left = vw / 2 - stripX(tc) * k;
  STRIP.k = k; STRIP.left = left;
  const st = STRIP.svg.style;
  st.width = STRIP.vbW * k + 'px'; st.height = STRIP.vbH * k + 'px';
  st.left = left + 'px'; st.top = (STRIP_H - STRIP.vbH * k) / 2 + 'px';
  drawLinks();
}
// 楽譜の音符(段の下端)と、実際の発音の時刻(帯の下端)を結ぶ線。色はずれ
function drawLinks() {
  const c = $('strip-links'), dpr = window.devicePixelRatio || 1, w = c.clientWidth, h = LINK_H;
  if (c.width !== Math.round(w * dpr)) { c.width = Math.round(w * dpr); c.height = Math.round(h * dpr); }
  const lg = c.getContext('2d');
  lg.setTransform(dpr, 0, 0, dpr, 0, 0);
  lg.clearRect(0, 0, w, h);
  const sx = (x) => KEYW + STRIP.left + x * STRIP.k;
  lg.lineWidth = 1;
  let sel = null;
  for (const s of S.data.score_notes) {
    const x = STRIP.noteX.get(s.id);
    if (x === undefined || s.on == null) continue;
    const a = sx(x), b = xOf(s.on);
    if ((a < KEYW && b < KEYW) || (a > w && b > w)) continue;
    if (s.id === S.sel) { sel = [a, b]; continue; }
    lg.strokeStyle = rgb(devColor(s.dev), 0.45);
    lg.beginPath(); lg.moveTo(a, 0); lg.lineTo(b, h); lg.stroke();
  }
  if (sel) { lg.strokeStyle = COLOR.text; lg.lineWidth = 2; lg.beginPath(); lg.moveTo(sel[0], 0); lg.lineTo(sel[1], h); lg.stroke(); }
  lg.fillStyle = '#fff'; lg.fillRect(0, 0, KEYW, h);
}
function markStripNote(id, cls) {
  const box = $('strip-view');
  for (const el of box.querySelectorAll(`g.note.${cls}`)) el.classList.remove(cls);
  for (const x of [].concat(id || [])) { const el = box.querySelector(`[id="n-${CSS.escape(x)}"]`); if (el) el.classList.add(cls); }
}
// 再生中に鳴っている音の音符を青く
let playKey = '';
function markPlaying() {
  if (!S.data) return;
  const t = S.cursor;
  const ids = player.playing ? S.data.notes.filter((n) => n.sid && n.on <= t && t < n.off).map((n) => n.sid) : [];
  const key = ids.join(',');
  if (key === playKey) return;
  playKey = key;
  markStripNote(ids, 'play');
}
$('strip-view').addEventListener('click', (e) => {
  const el = e.target.closest('g.note[id^="n-"]');
  if (!el) return;
  const s = S.byId.get(el.id.slice(2));
  if (s) selectNote(s, true);
});

// ---- 楽曲分析の帯(annotator の T36 の描き方。1 つの推定だけを読む: 楽譜ごとの TSV)
const HARM_LANE = 36, HARM_KEY_H = 13;
const FN_COLOR = { T: '#dbe8f8', S: '#dcf2e6', D: '#fbe2d4', '': '#eeede9' };
const FN_EDGE = { T: '#2a78d6', S: '#1baf7a', D: '#eb6834', '': '#8a8983' };
const HARM_KIND = { edited: '人が直した', expert: '専門家の注釈から', file: '自動の出力', auto: '自動' };

function setHarm() {
  const d = S.data, h = d && d.harmony, on = $('show-harm').checked;
  $('harm').hidden = !(h && on);
  $('harm-none').hidden = !(d && !h && on);
  $('harm-none').textContent = d && !h ? `和声・句の帯なし: ${d.harmony_reason}` : '';
  if (!h) return;
  $('harm-kind').textContent = (HARM_KIND[h.source] || h.source) + (h.has_phrases ? '' : '(句の列なし)');
  $('harm-kind').className = 'hbadge ' + h.source;
  $('harm-path').textContent = h.path + (h.expert ? `(注釈: ${h.expert})` : '');
}
function drawHarm() {
  if ($('harm').hidden || !S.data.harmony) return;
  const c = $('harm-band'), dpr = window.devicePixelRatio || 1, w = c.clientWidth, h = HARM_LANE + 2;
  if (c.height !== Math.round(h * dpr) || c.width !== Math.round(w * dpr)) {
    c.style.height = h + 'px'; c.width = Math.round(w * dpr); c.height = Math.round(h * dpr);
  }
  const hg = c.getContext('2d');
  hg.setTransform(dpr, 0, 0, dpr, 0, 0);
  hg.clearRect(0, 0, w, h);
  hg.fillStyle = '#fff'; hg.fillRect(0, 0, w, h);
  hg.save(); hg.beginPath(); hg.rect(KEYW, 0, w - KEYW, h); hg.clip();
  drawHarmLane(hg, S.data.harmony, 0, w, S.view.t0, tOf(W));
  hg.restore();
  hg.fillStyle = '#fff'; hg.fillRect(0, 0, KEYW, h);
  hg.fillStyle = COLOR.text2; hg.font = '10px "Hiragino Sans", sans-serif'; hg.textBaseline = 'middle';
  hg.fillText('調', 6, HARM_KEY_H / 2 + 1); hg.fillText('和音', 6, HARM_KEY_H + 11);
  const xc = xOf(S.cursor);
  if (xc >= KEYW && xc <= w) { hg.fillStyle = player.playing ? COLOR.play : COLOR.text; hg.fillRect(Math.round(xc), 0, 1.5, h); }
}
// 上に調(変わる所に名前)、下に和音(機能で色分け、ローマ数字)、終止の印(赤い字)と句の頭(太い線と {)
function drawHarmLane(hg, d, y, w, t0, t1) {
  const kh = HARM_KEY_H, ch = HARM_LANE - kh - 2;
  hg.textBaseline = 'middle';
  let lastKey = null, first = true;
  for (const s of d.segs) {
    const ta = beatTime(s.q), tb = beatTime(s.end);
    if (tb < t0 || ta > t1) { lastKey = s.key; continue; }
    const xa = xOf(ta), xb = xOf(tb);
    hg.fillStyle = /^[a-g]/.test(s.key) ? '#ece6f8' : '#f8f2dc';
    hg.fillRect(xa, y, xb - xa, kh);
    if (s.key !== lastKey || first) {
      hg.fillStyle = '#4a3d99'; hg.font = '600 10px "Hiragino Sans", sans-serif';
      hg.fillText(s.key || '?', Math.max(xa, KEYW) + 3, y + kh / 2 + 1);
      hg.fillStyle = '#b9b2dc'; hg.fillRect(xa, y, 1, kh);
    }
    lastKey = s.key; first = false;
    hg.fillStyle = FN_COLOR[s.function] || FN_COLOR['']; hg.fillRect(xa, y + kh + 1, xb - xa, ch);
    hg.fillStyle = FN_EDGE[s.function] || FN_EDGE['']; hg.fillRect(xa, y + kh + 1, 1, ch);
    if (xb - xa > 14) {
      hg.font = '11px "Hiragino Sans", sans-serif'; hg.fillStyle = COLOR.text;
      hg.save(); hg.beginPath(); hg.rect(xa + 1, y, xb - xa - 2, HARM_LANE); hg.clip();
      hg.fillText(s.roman, xa + 3, y + kh + 1 + ch / 2);
      hg.restore();
    }
    if (s.cadence) {
      hg.font = '600 10px "Hiragino Sans", sans-serif';
      const tw = hg.measureText(s.cadence).width + 6;
      hg.fillStyle = '#b23a39'; hg.fillRect(xa - tw, y + kh + 1, tw, 12);
      hg.fillStyle = '#fff'; hg.fillText(s.cadence, xa - tw + 3, y + kh + 7);
    }
  }
  for (const q of d.phrases) {
    const x = xOf(beatTime(q));
    if (x < KEYW - 4 || x > w) continue;
    hg.fillStyle = COLOR.text; hg.fillRect(Math.round(x) - 1, y, 3, HARM_LANE);
    hg.font = '700 14px "Hiragino Sans", sans-serif'; hg.fillText('{', Math.round(x) + 3, y + kh / 2 + 1);
  }
}

// ---- IDyOM の帯(楽曲分析アプリの IDyOM のタブと同じ結果を読むだけ。結果がなければ出さない。T50)
// 楽譜の音ごとの IC(棒と実線)とエントロピー(点線)を、予測の発音の位置(局所テンポの曲線で求めた時刻)に置く。
// 同じ位置の音(和音など)は 1 つにまとめる(旋律・バスは 1 音、和声は切り口・和音の値)
const IDY_H = 44, IDY_COLOR = { melody: '#2a78d6', bass: '#1b9468', harmony: '#d9541f' };
const IDY_JA = { melody: '旋律', bass: 'バス', harmony: '和声' };
function idyPoints(stream) {
  const by = new Map();
  for (const n of S.data.score_notes) {
    const v = n.idyom && n.idyom[stream];
    if (v && v[0] !== null && !by.has(n.q)) by.set(n.q, [n.q, v[0], v[1], n.id]);
  }
  return [...by.values()].sort((a, b) => a[0] - b[0]);
}
function setIdy() {
  const d = S.data, I = d && d.idyom, on = $('show-idy').checked;
  $('idy').hidden = !(I && I.available && on);
  $('idy-none').hidden = !(d && I && !I.available && on);
  $('idy-none').textContent = d && I && !I.available ? `IDyOM の帯なし: この楽譜の結果がありません(${I.dir})` : '';
  if (!I || !I.available) return;
  const ok = ['melody', 'bass', 'harmony'].filter((w) => d.score_notes.some((n) => n.idyom && n.idyom[w]));
  const sel = $('idy-stream');
  for (const o of sel.options) o.hidden = o.disabled = !ok.includes(o.value);
  if (!ok.includes(sel.value) && ok.length) sel.value = ok[0];
  const hs = I.streams.includes(I.harmony_stream) ? I.harmony_stream : '';
  $('idy-info').textContent = `結果: ${I.set || '(直下)'}・和声は ${hs || '流れなし'}` + (I.meta && I.meta['IDyOM'] ? `・IDyOM ${I.meta['IDyOM']}` : '');
}
function drawIdy() {
  if ($('idy').hidden || !S.data.idyom) return;
  const c = $('idy-band'), dpr = window.devicePixelRatio || 1, w = c.clientWidth, h = IDY_H + 2;
  if (c.height !== Math.round(h * dpr) || c.width !== Math.round(w * dpr)) { c.style.height = h + 'px'; c.width = Math.round(w * dpr); c.height = Math.round(h * dpr); }
  const hg = c.getContext('2d'), st = $('idy-stream').value, col = IDY_COLOR[st] || '#52514e';
  hg.setTransform(dpr, 0, 0, dpr, 0, 0);
  hg.fillStyle = '#fff'; hg.fillRect(0, 0, w, h);
  const pts = idyPoints(st), max = Math.max(1, Math.ceil(Math.max(0, ...pts.map((p) => p[1]))));
  const y = (v) => h - 3 - (Math.min(v, max) / max) * (h - 8), t1 = tOf(W);
  hg.save(); hg.beginPath(); hg.rect(KEYW, 0, w - KEYW, h); hg.clip();
  const X = pts.map((p) => xOf(beatTime(p[0])));
  hg.lineWidth = 1; hg.strokeStyle = col + '73'; hg.setLineDash([3, 2]);
  hg.beginPath(); let moved = false;
  pts.forEach((p, i) => { if (p[2] === null) return; moved ? hg.lineTo(X[i], y(p[2])) : hg.moveTo(X[i], y(p[2])); moved = true; });
  hg.stroke(); hg.setLineDash([]);
  hg.strokeStyle = col + '59'; hg.lineWidth = 1.5;
  pts.forEach((p, i) => { if (X[i] < KEYW - 3 || X[i] > w + 3) return; hg.beginPath(); hg.moveTo(X[i], h - 1); hg.lineTo(X[i], y(p[1])); hg.stroke(); });
  hg.strokeStyle = col; hg.lineWidth = 1.3; hg.beginPath();
  pts.forEach((p, i) => (i ? hg.lineTo(X[i], y(p[1])) : hg.moveTo(X[i], y(p[1]))));
  hg.stroke();
  hg.fillStyle = col;
  pts.forEach((p, i) => { if (X[i] < KEYW - 3 || X[i] > w + 3) return; hg.beginPath(); hg.arc(X[i], y(p[1]), 2.3, 0, 6.2832); hg.fill(); });
  hg.restore();
  hg.fillStyle = '#fff'; hg.fillRect(0, 0, KEYW, h);
  hg.fillStyle = COLOR.text2; hg.font = '10px "Hiragino Sans", sans-serif'; hg.textBaseline = 'middle';
  hg.fillText(IDY_JA[st] || st, 6, 10); hg.fillText(max + ' bit', 6, h - 9);
  const xc = xOf(S.cursor);
  if (xc >= KEYW && xc <= w) { hg.fillStyle = player.playing ? COLOR.play : COLOR.text; hg.fillRect(Math.round(xc), 0, 1.5, h); }
}

// ---- グラフ(下の段、T43)。選んで出す段: 局所テンポ(線)・ずれ timing_dev(点)・強さ velocity_z(点、役割で色分け)・音の間の伸び縮み・IDyOM の IC。
// 横軸はロールと同じ時刻(音の点は実際の発音の時刻に置く)。段の縦の範囲は値から自動で決める。
const GPAD = 10, GP_H = { tempo: 110, dev: 96, vz: 96, stretch: 96, ic: 110 };
const ROLE_COLOR = { melody: '#2a78d6', upper: '#eb6834', low: '#1b9468' };
const roleOf = (n) => (n.melody ? 'melody' : n.staff === 2 ? 'low' : 'upper');
const GRAPH_IDS = { tempo: 'graph-canvas', dev: 'graph-dev', vz: 'graph-vz', stretch: 'graph-stretch', ic: 'graph-ic' };
const GP = { pts: {}, ev: [] };   // 点の当たり判定(段ごとの [x, y, 楽譜の音])と、出来事ごとの [拍, 時刻, 伸び縮み]
const gpOn = (k) => !!document.querySelector(`#graph input[data-gp="${k}"]`).checked;
const icOpts = () => [...document.querySelectorAll('#graph-ic-opts input:checked')].filter((e) => !e.disabled).map((e) => e.dataset.ic);
const niceStep = (range, n = 5) => {
  const raw = range / n, e = Math.pow(10, Math.floor(Math.log10(raw))), m = raw / e;
  return (m < 1.5 ? 1 : m < 3.5 ? 2 : m < 7.5 ? 5 : 10) * e;
};
const quantile = (a, k) => { const v = [...a].sort((x, y) => x - y); return v.length ? v[Math.min(v.length - 1, Math.max(0, Math.round(k * (v.length - 1))))] : 0; };

function setGraph() {
  const d = S.data;
  $('graph').hidden = !(d && $('show-graph').checked);
  for (const el of document.querySelectorAll('#graph .gp')) el.hidden = !gpOn(el.dataset.gp);
  $('graph-roles').hidden = !(gpOn('dev') || gpOn('vz'));
  $('graph-ic-opts').hidden = !gpOn('ic');
  const pi = d && d.perf_idyom;
  for (const e of document.querySelectorAll('#graph-ic-opts input')) {
    const [kind, line] = e.dataset.ic.split(':');
    if (kind === 'score') e.disabled = !(d && d.idyom && d.idyom.available && d.score_notes.some((n) => n.idyom && n.idyom[line]));
    else e.disabled = !(pi && pi.series[`${line}_${kind}`]);
    e.parentElement.style.opacity = e.disabled ? 0.45 : 1;
  }
  const notes = [];
  if (gpOn('ic') && d) {
    if (!(d.idyom && d.idyom.available)) notes.push('楽譜の IC なし(IDyOM の結果がない)');
    if (!(pi && pi.available)) notes.push(`演奏のリズムの IC なし(T52 の結果がない: ${pi ? pi.dir : ''}。PEDB のバッハの演奏だけ)`);
  }
  $('graph-note').textContent = notes.join(' / ');
  if (d) {   // 出来事ごと(同じ拍位置)の時刻と伸び縮み
    const by = new Map();
    for (const n of d.score_notes) if (n.on != null && n.status !== 'missing') { if (!by.has(n.q)) by.set(n.q, []); by.get(n.q).push(n); }
    GP.ev = [...by.entries()].sort((a, b) => a[0] - b[0]).map(([q, ns]) => [q, quantile(ns.map((n) => n.on), 0.5), ns[0].stretch, ns[0]]);
  }
}
// 段の枠(背景・目盛り・小節の線・左の名前)を描いて、描く道具を返す。lo..hi が縦の範囲(外は端に貼り付く)
function gbegin(k, label, lo, hi, opt = {}) {
  const c = $(GRAPH_IDS[k]), dpr = window.devicePixelRatio || 1, w = c.clientWidth, h = GP_H[k];
  if (c.height !== Math.round(h * dpr) || c.width !== Math.round(w * dpr)) { c.width = Math.round(w * dpr); c.height = Math.round(h * dpr); }
  const gg = c.getContext('2d');
  gg.setTransform(dpr, 0, 0, dpr, 0, 0);
  gg.fillStyle = '#fff'; gg.fillRect(0, 0, w, h);
  const yv = (v) => GPAD + (h - 2 * GPAD) * (1 - (Math.max(lo, Math.min(hi, v)) - lo) / (hi - lo));
  const step = niceStep(hi - lo, 4);
  gg.font = '10px "Hiragino Sans", sans-serif'; gg.textBaseline = 'middle';
  for (let b = Math.ceil(lo / step) * step; b <= hi + 1e-9; b += step) {
    const y = Math.round(yv(b)) + 0.5;
    gg.fillStyle = Math.abs(b) < 1e-9 && opt.zero ? '#b9b8b2' : COLOR.grid; gg.fillRect(KEYW, y, w - KEYW, 1);
    gg.fillStyle = COLOR.text2; gg.fillText(String(+b.toFixed(2)), 6, y);
  }
  gg.save(); gg.beginPath(); gg.rect(KEYW, 0, w - KEYW, h); gg.clip();
  const t0 = S.view.t0, t1 = tOf(W);
  for (const m of S.data.measures) {
    if (m.t0 < t0 || m.t0 > t1) continue;
    gg.fillStyle = 'rgba(98, 80, 214, .18)'; gg.fillRect(Math.round(xOf(m.t0)), 0, 1, h);
  }
  gg.fillStyle = COLOR.text2; gg.font = '10px "Hiragino Sans", sans-serif'; gg.textBaseline = 'top';
  gg.fillText(label, KEYW + 6, 2);
  return { gg, w, h, yv, k };
}
function gend(c) {
  const { gg, w, h } = c;
  gg.restore();
  gg.fillStyle = COLOR.grid; gg.fillRect(KEYW - 1, 0, 1, h);
  const xc = xOf(S.cursor);
  if (xc >= KEYW && xc <= w) { gg.fillStyle = player.playing ? COLOR.play : COLOR.text; gg.fillRect(Math.round(xc), 0, 1.5, h); }
}
function symRange(vals, floor) { const m = Math.max(floor, quantile(vals.map(Math.abs), 0.98) * 1.1); return [-m, m]; }

function drawGraph() {
  if ($('graph').hidden || !S.data) return;
  GP.pts = {};
  const t0 = S.view.t0, t1 = tOf(W);
  if (gpOn('tempo')) drawTempoPanel();
  for (const [k, label, floor] of [['dev', 'ずれ timing_dev(ms。+ は予測より遅い)', 30], ['vz', '強さ velocity_z(演奏の中で標準化)', 1.5]]) {
    if (!gpOn(k)) continue;
    const ns = S.data.score_notes.filter((n) => n[k] != null && n.on != null);
    const [lo, hi] = symRange(ns.map((n) => n[k]), floor);
    const c = gbegin(k, label, lo, hi, { zero: true }), gg = c.gg;
    GP.pts[k] = [];
    for (const n of ns) {
      if (n.on < t0 - 0.1 || n.on > t1 + 0.1) continue;
      const x = xOf(n.on), y = c.yv(n[k]);
      gg.globalAlpha = 0.75; gg.fillStyle = ROLE_COLOR[roleOf(n)];
      gg.beginPath(); gg.arc(x, y, S.sel === n.id ? 4 : 2.4, 0, 6.2832); gg.fill();
      if (S.sel === n.id) { gg.globalAlpha = 1; gg.strokeStyle = COLOR.text; gg.lineWidth = 1.5; gg.stroke(); }
      gg.globalAlpha = 1;
      GP.pts[k].push([x, y, n]);
    }
    gend(c);
  }
  if (gpOn('stretch')) {
    const ev = GP.ev.filter((e) => e[2] != null);
    const [lo, hi] = symRange(ev.map((e) => e[2]), 10);
    const c = gbegin('stretch', '音の間の伸び縮み(+ は直前の出来事からの間隔が、局所テンポで予想する長さより長い。100 × 対数)', lo, hi, { zero: true }), gg = c.gg;
    gg.strokeStyle = COLOR.score; gg.lineWidth = 1.2; gg.beginPath();
    let started = false;
    for (const e of ev) {
      const x = xOf(e[1]);
      if (x < KEYW - 200 || x > c.w + 200) { started = false; continue; }
      started ? gg.lineTo(x, c.yv(e[2])) : gg.moveTo(x, c.yv(e[2])); started = true;
    }
    gg.stroke();
    gg.fillStyle = COLOR.score;
    GP.pts.stretch = [];
    for (const e of ev) {
      const x = xOf(e[1]);
      if (x < KEYW - 4 || x > c.w + 4) continue;
      const y = c.yv(e[2]);
      gg.beginPath(); gg.arc(x, y, 2.2, 0, 6.2832); gg.fill();
      GP.pts.stretch.push([x, y, e[3]]);
    }
    gend(c);
  }
  if (gpOn('ic')) drawIcPanel();
}
function drawTempoPanel() {
  const pts = S.data.tempo.filter((p) => p[2] != null);
  if (!pts.length) return;
  // 縦の範囲: 曲全体の 2〜98% の値に余裕を付ける(極端な値は端に貼り付く)
  const vals = pts.map((p) => p[2]);
  let lo = quantile(vals, 0.02), hi = quantile(vals, 0.98);
  const pad = Math.max(2, (hi - lo) * 0.15); lo -= pad; hi += pad;
  const c = gbegin('tempo', '局所テンポ(BPM。拍位置ごとの出来事の時刻に当てた曲線の傾き)', lo, hi), gg = c.gg;
  gg.strokeStyle = COLOR.score; gg.lineWidth = 1.75; gg.lineJoin = 'round';
  gg.beginPath();
  let started = false;
  for (const [, t, b] of pts) {
    const x = xOf(t);
    if (x < KEYW - 200 || x > c.w + 200) { started = false; continue; }
    if (!started) { gg.moveTo(x, c.yv(b)); started = true; } else gg.lineTo(x, c.yv(b));
  }
  gg.stroke();
  gend(c);
}
// IDyOM の IC の段: 楽譜の旋律・バス・和声(実線と丸)、T52 の演奏のリズム(破線・四角)と楽譜のリズム(点線・丸)。横位置は実際の発音の時刻
function icSeries() {
  const d = S.data, out = [], pi = d.perf_idyom;
  for (const o of icOpts()) {
    const [kind, line] = o.split(':');
    let pts, label;
    if (kind === 'score') {
      pts = idyPoints(line).map((p) => { const n = S.byId.get(p[3]); return [n && n.on != null ? n.on : beatTime(p[0]), p[1]]; });
      label = `楽譜の${IDY_JA[line]}`;
    } else {
      const sr = pi && pi.series[`${line}_${kind}`];
      if (!sr) continue;
      pts = sr.pts.map(([id, ic]) => { const n = S.byId.get(id); return n && n.on != null ? [n.on, ic] : null; }).filter(Boolean);
      label = `${sr.label}(LTM)`;
    }
    pts.sort((a, b) => a[0] - b[0]);
    out.push({ kind, line, label, pts, color: IDY_COLOR[line] || '#52514e' });
  }
  return out;
}
function drawIcPanel() {
  const ser = icSeries(), all = ser.flatMap((s) => s.pts.map((p) => p[1]));
  const hi = Math.max(3, Math.ceil(quantile(all, 0.99) + 0.5));
  const c = gbegin('ic', 'IDyOM の IC(bit。予期しにくさ)', 0, hi), gg = c.gg;
  const t0 = S.view.t0, t1 = tOf(W);
  ser.forEach((s, i) => {
    gg.strokeStyle = s.color; gg.fillStyle = s.color; gg.lineWidth = 1.25;
    gg.setLineDash(s.kind === 'rhythm_perf' ? [5, 3] : s.kind === 'rhythm_score' ? [1.5, 2.5] : []);
    gg.globalAlpha = s.kind === 'rhythm_score' ? 0.7 : 1;
    gg.beginPath(); let started = false;
    for (const [t, ic] of s.pts) {
      const x = xOf(t);
      if (x < KEYW - 200 || x > c.w + 200) { started = false; continue; }
      started ? gg.lineTo(x, c.yv(ic)) : gg.moveTo(x, c.yv(ic)); started = true;
    }
    gg.stroke(); gg.setLineDash([]);
    for (const [t, ic] of s.pts) {
      if (t < t0 - 0.1 || t > t1 + 0.1) continue;
      const x = xOf(t), y = c.yv(ic);
      if (s.kind === 'rhythm_perf') gg.fillRect(x - 2, y - 2, 4, 4); else { gg.beginPath(); gg.arc(x, y, 2, 0, 6.2832); gg.fill(); }
    }
    gg.globalAlpha = 1;
    gg.font = '10px "Hiragino Sans", sans-serif'; gg.textBaseline = 'top'; gg.textAlign = 'right';
    gg.fillStyle = s.color; gg.fillText((s.kind === 'rhythm_perf' ? '▪ ' : '● ') + s.label, c.w - 6, 2 + 12 * i);
    gg.textAlign = 'left';
  });
  if (!ser.length) {
    gg.fillStyle = COLOR.text2; gg.font = '11px "Hiragino Sans", sans-serif'; gg.textBaseline = 'middle';
    gg.fillText('出す系列を選んでください(結果のない系列は選べません)', KEYW + 12, c.h / 2);
  }
  gend(c);
}
// グラフの上の操作: ホバーで最も近い点の音を状態欄に出す、クリックで点の音を選ぶ(点がなければ再生位置を移す)
function nearestPt(k, x, y) {
  let best = null, bd = 8 * 8;
  for (const p of GP.pts[k] || []) { const d = (p[0] - x) ** 2 + (p[1] - y) ** 2; if (d < bd && p[2]) { bd = d; best = p; } }
  return best;
}
for (const [k, id] of Object.entries(GRAPH_IDS)) {
  const cv = $(id);
  cv.addEventListener('pointermove', (e) => {
    const r = cv.getBoundingClientRect(), p = nearestPt(k, e.clientX - r.left, e.clientY - r.top);
    if (p) status(describe({ note: null, s: p[2] }) + (p[2].stretch != null ? ` | 伸び縮み ${p[2].stretch}` : ''));
  });
  cv.addEventListener('click', (e) => {
    const r = cv.getBoundingClientRect(), x = e.clientX - r.left, p = nearestPt(k, x, e.clientY - r.top);
    if (p) { selectNote(p[2], false); return; }
    if (x >= KEYW) { S.cursor = Math.max(0, tOf(x)); draw(); if (player.playing) player.play(S.cursor); }
  });
}
for (const el of document.querySelectorAll('#graph input[data-gp], #graph-ic-opts input')) el.onchange = () => { setGraph(); resize(); };

// ---- 当たり判定と、音の情報
function hit(x, y) {
  if (!S.data || x < KEYW || y < TOP) return null;
  const p = pOf(y), t = tOf(x), tol = 3 / S.view.pps;
  // 実際の音(楽譜の音に対応するもの) > 予測の印・弾かれなかった音
  for (const n of S.data.notes) if (n.pitch === p && n.on - tol <= t && t <= n.off + tol) return { note: n, s: n.sid ? S.byId.get(n.sid) : null };
  for (const s of S.data.score_notes) {
    if (s.pitch !== p || s.pred == null) continue;
    const end = s.status === 'missing' ? s.pred + Math.max(0.05, s.dur || 0) : s.pred;
    if (s.pred - 4 / S.view.pps <= t && t <= end + 4 / S.view.pps) return { note: null, s };
  }
  return null;
}
const fmtMs = (d) => (d == null ? '-' : (d >= 0 ? '+' : '−') + Math.abs(d).toFixed(1) + 'ms');
function describe(h) {
  if (!h) return '';
  const s = h.s, n = h.note;
  if (!s) return `${pitchName(n.pitch)} 楽譜にない音(余分)| 発音 ${n.on.toFixed(3)}s ベロシティ ${n.vel}`;
  const st = { ok: '', shared: '(共有の音)', pitch_error: '(音高の誤り)', missing: '(弾かれなかった)' }[s.status] || '';
  const parts = [`${s.id} ${s.bar} 小節 拍位置 ${s.q}(四分音符)${pitchName(s.pitch)}${st}`];
  if (n && n.status === 1) parts.push('装飾の音');
  parts.push(`予測 ${s.pred.toFixed(3)}s`);
  if (s.on != null) parts.push(`実際 ${s.on.toFixed(3)}s(ずれ ${fmtMs(s.dev)})`);
  if (s.vel != null) parts.push(`ベロシティ ${s.vel}(z ${s.vz >= 0 ? '+' : ''}${s.vz})`);
  if (s.tempo != null) parts.push(`局所テンポ ${s.tempo} BPM`);
  if (s.roman) parts.push(`和音 ${s.roman}(${s.key}、${s.function || '-'})`);
  if (s.phrase != null) parts.push(`句 ${s.phrase}`);
  return parts.join(' | ');
}
function selectNote(s, reveal) {
  S.sel = s ? s.id : null;
  markStripNote(S.sel, 'sel');
  if (s && reveal) {
    const t = s.on ?? s.pred, span = (W - KEYW) / S.view.pps;
    if (t < S.view.t0 || t > S.view.t0 + span) S.view.t0 = t - span * 0.35;
    const y = yOf(s.pitch);
    if (y < TOP || y + S.view.rowH > H) S.view.y0 = (HI - s.pitch) * S.view.rowH - (H - TOP) / 2;
    S.cursor = Math.max(0, t - 0.3);
    clampView();
  }
  if (s) status(describe({ note: null, s }));
  draw();
}

// ---- マウス(見るだけ: ドラッグで動かす、クリックで音を選ぶ、目盛りで再生位置)
let drag = null;
canvas.addEventListener('pointerdown', (e) => {
  const r = canvas.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
  canvas.focus({ preventScroll: true });
  if (y < RULER && x >= KEYW) {
    S.cursor = Math.max(0, tOf(x)); draw();
    if (player.playing) player.play(S.cursor);
    return;
  }
  drag = { x, y, t0: S.view.t0, y0: S.view.y0, moved: false };
  canvas.setPointerCapture(e.pointerId); canvas.classList.add('drag');
});
canvas.addEventListener('pointermove', (e) => {
  const r = canvas.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
  if (drag) {
    if (Math.abs(x - drag.x) + Math.abs(y - drag.y) > 3) drag.moved = true;
    S.view.t0 = drag.t0 - (x - drag.x) / S.view.pps;
    S.view.y0 = drag.y0 - (y - drag.y);
    clampView(); draw();
    return;
  }
  const h = hit(x, y), key = h ? (h.s ? h.s.id : h.note.on + ':' + h.note.pitch) : null;
  if (key !== S.hover) { S.hover = key; status(h ? describe(h) : (S.sel ? describe({ note: null, s: S.byId.get(S.sel) }) : '')); }
});
canvas.addEventListener('pointerup', (e) => {
  if (!drag) return;
  const moved = drag.moved;
  drag = null; canvas.classList.remove('drag');
  if (moved) return;
  const r = canvas.getBoundingClientRect(), h = hit(e.clientX - r.left, e.clientY - r.top);
  selectNote(h && h.s ? h.s : null, false);
});
function onWheel(e, roll) {
  e.preventDefault();
  const r = e.currentTarget.getBoundingClientRect(), x = e.clientX - r.left;
  if (e.ctrlKey || e.metaKey) { zoom(Math.exp(-e.deltaY * 0.01), x); return; }
  if (roll && e.altKey) { vzoom(Math.exp(-e.deltaY * 0.01), e.clientY - r.top); return; }
  if (e.shiftKey || !roll) S.view.t0 += (Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY) / S.view.pps;
  else { S.view.t0 += e.deltaX / S.view.pps; S.view.y0 += e.deltaY; }
  clampView(); draw();
}
canvas.addEventListener('wheel', (e) => onWheel(e, true), { passive: false });
for (const id of ['strip', 'harm-band', 'idy-band', ...Object.values(GRAPH_IDS)]) $(id).addEventListener('wheel', (e) => onWheel(e, false), { passive: false });

// ---- 再生(演奏 MIDI の合成音と録音。合成音の作り方は annotator と同じ)
let actx = null, audioGain = null, synthGain = null;
function ensureAudio() {
  if (actx) { if (actx.state === 'suspended') actx.resume(); return; }
  actx = new AudioContext();
  audioGain = actx.createGain(); audioGain.gain.value = +$('vol-audio').value; audioGain.connect(actx.destination);
  const comp = actx.createDynamicsCompressor(); comp.connect(actx.destination);
  synthGain = actx.createGain(); synthGain.gain.value = +$('vol-midi').value; synthGain.connect(comp);
}
function voice(when, dur, pitch, vel, dest) {
  const f = 440 * Math.pow(2, (pitch - 69) / 12);
  const peak = 0.22 * Math.pow(vel / 127, 1.5);
  const tau = 0.4 + 2.2 * (HI - pitch) / (HI - LO);
  const gn = actx.createGain(), lp = actx.createBiquadFilter();
  lp.type = 'lowpass'; lp.frequency.value = Math.min(9000, f * 8);
  const o1 = actx.createOscillator(), o2 = actx.createOscillator(), g2 = actx.createGain();
  o1.type = 'triangle'; o1.frequency.value = f; o2.type = 'sine'; o2.frequency.value = 2 * f; g2.gain.value = 0.3;
  o1.connect(gn); o2.connect(g2); g2.connect(gn); gn.connect(lp); lp.connect(dest);
  gn.gain.setValueAtTime(0, when);
  gn.gain.linearRampToValueAtTime(peak, when + 0.004);
  gn.gain.setTargetAtTime(0, when + 0.004, tau);
  gn.gain.setTargetAtTime(0, when + Math.max(0.03, dur), 0.04);
  const end = when + Math.max(0.03, dur) + 0.3;
  o1.start(when); o2.start(when); o1.stop(end); o2.stop(end);
  return { g: gn, end };
}
const player = {
  playing: false, src: null, timer: null, voices: [],
  mode() { return document.querySelector('input[name=mode]:checked').value; },
  play(from) {
    if (!S.data) return;
    ensureAudio();
    this.stop();
    const mode = this.mode();
    this.playing = true; this.from = from; this.start = actx.currentTime + 0.06;
    if (mode !== 'midi' && S.audioBuf) {
      this.src = actx.createBufferSource(); this.src.buffer = S.audioBuf; this.src.connect(audioGain);
      this.src.start(this.start, Math.max(0, from));
    }
    this.queue = mode !== 'audio' ? S.data.notes.filter((n) => n.on >= from) : [];
    this.qi = 0;
    this.timer = setInterval(() => this.schedule(), 25);
    this.schedule();
    $('btn-play').textContent = '■ 停止';
    this.tick();
  },
  schedule() {
    const now = actx.currentTime - this.start + this.from;
    if (now > duration() + 0.5) { this.stop(); return; }
    while (this.qi < this.queue.length && this.queue[this.qi].on < now + 0.3) {
      const n = this.queue[this.qi++];
      this.voices.push(voice(this.start + (n.on - this.from), n.off - n.on, n.pitch, n.vel, synthGain));
    }
    this.voices = this.voices.filter((v) => v.end > actx.currentTime);
  },
  tick() {
    if (!this.playing) return;
    S.cursor = this.from + Math.max(0, actx.currentTime - this.start);
    const span = (W - KEYW) / S.view.pps;
    if (S.cursor > S.view.t0 + span * 0.9 || S.cursor < S.view.t0) { S.view.t0 = S.cursor - span * 0.1; clampView(); }
    if (S.cursor > duration() + 0.5) { this.stop(); return; }
    draw();
    requestAnimationFrame(() => this.tick());
  },
  stop() {
    if (this.src) { try { this.src.stop(); } catch (e) { /* 停止済み */ } this.src = null; }
    clearInterval(this.timer); this.timer = null;
    if (actx) for (const v of this.voices) { v.g.gain.cancelScheduledValues(actx.currentTime); v.g.gain.setTargetAtTime(0, actx.currentTime, 0.02); }
    this.voices = [];
    this.playing = false;
    $('btn-play').textContent = '▶ 再生';
    draw();
  },
};
function togglePlay() { ensureAudio(); player.playing ? player.stop() : player.play(S.cursor); }
function rewind() { S.cursor = 0; S.view.t0 = 0; clampView(); draw(); if (player.playing) player.play(0); }

// 録音は再生の準備として裏で読む(復号は音を出さない OfflineAudioContext で。annotator と同じ)
async function loadAudio(query) {
  S.audioBuf = null;
  const key = query.toString();
  S.audioKey = key;
  updateModes();
  if (!S.data.audio) return;
  try {
    const r = await fetch('/api/audio?' + query);
    if (!r.ok) throw new Error((await r.json()).error || r.statusText);
    const buf = await new OfflineAudioContext(1, 1, 44100).decodeAudioData(await r.arrayBuffer());
    if (S.audioKey === key) { S.audioBuf = buf; updateModes(); }
  } catch (err) { status('録音を読めませんでした: ' + err.message); }
}
function updateModes() {
  const has = !!S.audioBuf;
  for (const r of document.querySelectorAll('input[name=mode]')) {
    if (r.value !== 'midi') r.disabled = !has;
    if (!has && r.checked && r.value !== 'midi') document.querySelector('input[name=mode][value=midi]').checked = true;
  }
}

// ---- 演奏を選んで読む
async function api(path) {
  const r = await fetch(path);
  const j = await r.json();
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}
async function loadOptions() {
  const o = await api('/api/options');
  S.opts = o;
  const opt = (v, label) => `<option value="${escapeHtml(v)}">${escapeHtml(label)}</option>`;
  let html = '<option value="">(演奏を選ぶ)</option>';
  if (o.pedb.length) html += `<optgroup label="PEDB">${o.pedb.map((p) => opt('pedb:' + p.name, p.name + (p.audio ? '' : '(録音なし)'))).join('')}</optgroup>`;
  if (o.annotator.length) html += `<optgroup label="採譜 GUI のプロジェクト(保存した MIDI)">${o.annotator.map((p) => opt('annotator:' + p.name, `${p.name}(楽譜: ${p.score})`)).join('')}</optgroup>`;
  html += `<optgroup label="ファイル">${opt('file', 'MIDI と楽譜のパスを指定…')}</optgroup>`;
  $('perf').innerHTML = html;
}
function currentQuery() {
  const v = $('perf').value;
  if (!v) return null;
  const q = new URLSearchParams();
  if (v.startsWith('pedb:')) {
    const p = S.opts.pedb.find((x) => 'pedb:' + x.name === v);
    let how = $('how').value;
    if (p && !p[how]) how = p.match ? 'match' : 'midi';
    $('how').value = how;
    q.set('perf', `${v}:${how}`);
  } else if (v === 'file') {
    if (!$('file-midi').value.trim() || !$('file-score').value.trim()) return null;
    q.set('perf', 'file'); q.set('midi', $('file-midi').value.trim()); q.set('score', $('file-score').value.trim());
    if ($('file-audio').value.trim()) q.set('audio', $('file-audio').value.trim());
  } else q.set('perf', v);
  return q;
}
function updateHeader() {
  const v = $('perf').value;
  $('how-wrap').hidden = !v.startsWith('pedb:');
  $('file-form').hidden = v !== 'file';
  if (v.startsWith('pedb:')) {
    const p = S.opts.pedb.find((x) => 'pedb:' + x.name === v) || {};
    for (const o of $('how').options) o.disabled = !p[o.value];
  }
}
let loadSeq = 0;
async function loadPerformance() {
  updateHeader();
  const q = currentQuery();
  if (!q) return;
  const seq = ++loadSeq;
  player.stop();
  status('読み込み中…(楽譜との対応付けと1段の楽譜の描画)');
  document.body.classList.add('loading');
  try {
    const d = await api('/api/performance?' + q);
    if (seq !== loadSeq) return;
    S.data = d; S.req = q; S.sel = null; S.hover = null; S.cursor = 0;
    S.byId = new Map(d.score_notes.map((s) => [s.id, s]));
    history.replaceState(null, '', '?' + q);
    document.body.classList.remove('nodata');
    $('empty').hidden = true;
    const sm = d.summary;
    $('summary').textContent = `${d.desc} | 楽譜 ${d.score}(${sm.n_score_notes} 音)| 演奏 ${sm.n_perf_notes} 音・余分 ${sm.extra}・抜け ${sm.missing}` +
      `・音高の誤り ${sm.pitch_errors} | 平均テンポ ${sm.mean_tempo_bpm} BPM | ずれの絶対値の中央値 ${sm.median_abs_dev_ms ?? '-'}ms`;
    setHarm();
    setIdy();
    setGraph();
    resize();       // 帯の出し入れでロールの高さが変わる
    setStrip();
    resize();
    S.view.pps = 120; S.view.t0 = 0;
    fitPitch(); clampView(); draw();
    updateModes();
    status(`読み込みました(${d.seconds} 秒)。音にマウスを重ねると、予測と実際の発音・ベロシティ・和音を出します。`);
    loadAudio(q);
  } catch (err) {
    if (seq === loadSeq) status('読み込めませんでした: ' + err.message);
  } finally { document.body.classList.remove('loading'); }
}

// ---- ボタン・キー
$('perf').onchange = loadPerformance;
$('how').onchange = loadPerformance;
$('file-open').onclick = loadPerformance;
$('btn-play').onclick = togglePlay;
$('btn-rewind').onclick = rewind;
$('btn-zoom-in').onclick = () => zoom(1.5);
$('btn-zoom-out').onclick = () => zoom(1 / 1.5);
$('btn-fit').onclick = fitAll;
$('btn-vzoom-in').onclick = () => vzoom(1.25);
$('btn-vzoom-out').onclick = () => vzoom(1 / 1.25);
$('btn-vfit').onclick = () => { fitPitch(); draw(); };
$('vol-audio').oninput = (e) => { if (audioGain) audioGain.gain.value = +e.target.value; };
$('vol-midi').oninput = (e) => { if (synthGain) synthGain.gain.value = +e.target.value; };
document.querySelectorAll('input[name=mode]').forEach((r) => { r.onchange = () => { if (player.playing) player.play(S.cursor); }; });
$('show-strip').onchange = () => { setStrip(); resize(); };
$('show-harm').onchange = () => { setHarm(); resize(); };
$('show-idy').onchange = () => { setIdy(); resize(); };
$('idy-stream').onchange = draw;
$('show-graph').onchange = () => { setGraph(); resize(); };
$('show-pred').onchange = draw;
$('color-by').onchange = (e) => { $('legend-dev').hidden = e.target.value !== 'dev'; $('legend-vel').hidden = e.target.value !== 'vel'; draw(); };
window.addEventListener('keydown', (e) => {
  if (['INPUT', 'SELECT'].includes(e.target.tagName) && e.target.type !== 'checkbox' && e.target.type !== 'radio') return;
  if (e.metaKey || e.ctrlKey) return;
  if (e.key === ' ') { e.preventDefault(); togglePlay(); return; }
  if (e.key === 'Home') { e.preventDefault(); rewind(); return; }
  if (e.key === '+' || e.key === '=') { zoom(1.5); return; }
  if (e.key === '-') { zoom(1 / 1.5); return; }
  if (e.key === 'Escape') { selectNote(null); }
});
window.addEventListener('resize', resize);

(async function init() {
  document.body.classList.add('nodata');
  resize();
  try { await loadOptions(); } catch (err) { status('演奏の一覧を読めませんでした: ' + err.message); return; }
  // URL の ?perf=...(読み込んだ演奏は URL に残る。再読み込み・共有で同じ演奏を開く)
  const u = new URLSearchParams(location.search), perf = u.get('perf') || '';
  if (perf.startsWith('pedb:')) {
    const i = perf.lastIndexOf(':');
    $('perf').value = perf.slice(0, i); $('how').value = perf.slice(i + 1);
  } else if (perf === 'file') {
    $('perf').value = 'file';
    $('file-midi').value = u.get('midi') || ''; $('file-score').value = u.get('score') || ''; $('file-audio').value = u.get('audio') || '';
  } else if (perf) $('perf').value = perf;
  if ($('perf').value) loadPerformance(); else updateHeader();
})();
