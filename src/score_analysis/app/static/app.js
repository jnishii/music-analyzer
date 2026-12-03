// 楽曲分析アプリ(T39): ページの楽譜(Verovio)の各段の下に、調・ローマ数字・機能の色・終止・句の頭の帯を重ねる。
// 帯は楽譜の位置(四分音符)に沿う: 楽譜の音の始まりは、その音符の符頭の横の位置。音のない所は小節の中で比例させる。
// 推定(人の修正・専門家・分析の TSV・自動・手法ごと)を切り替え、「比べる」で 2 つ目を下の段に並べて違う所を赤く示す
// (annotator の T36 と同じ考え方)。楽譜の音は合成音で鳴らす(選んだ和音・小節から)。帯で直すと分析の TSV に書く(T41)。
'use strict';
const $ = (id) => document.getElementById(id);
const S = { score: '', svgKey: '', R: null, geo: null, sel: -1, selCmp: -1, posQ: null, accuracy: null, undo: [], redo: [], busy: false };
const KIND_JA = { edited: '人の修正', expert: '専門家', file: '自動の出力', auto: '自動', method: '手法', error: '読めない' };
const KEY_H = 12, CH_H = 17, LANE_H = KEY_H + CH_H, GAP = 4;
const near = (a, b) => Math.abs(a - b) < 1e-6;
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

function status(s) { $('status').textContent = s; }

async function getJSON(url) {
  const r = await fetch(url);
  const j = await r.json();
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}

// ---- 楽譜の一覧と選択
async function init() {
  const o = await getJSON('/api/scores');
  S.browseDir = o.dir;
  const mark = (s) => (s.expert ? ' ★' : '') + (s.tsv === 'edited' ? '(修正あり)' : '');
  $('score-sel').innerHTML = '<option value="">(PEDB の楽譜)</option>' +
    o.pedb.map((s) => `<option value="${esc(s.id)}">${esc(s.name)}${mark(s)}</option>`).join('');
  $('score-sel').title = `★ は専門家の注釈のある楽譜。PEDB: ${o.data}`;
  const q = new URLSearchParams(location.search);
  const sc = q.get('score');
  if (sc) {
    if ([...$('score-sel').options].some((x) => x.value === sc)) $('score-sel').value = sc;
    else $('score-sel').insertAdjacentHTML('beforeend', `<option value="${esc(sc)}">${esc(sc.replace(/^file:/, ''))}</option>`), $('score-sel').value = sc;
    await openScore(sc, q.get('source'), q.get('compare'));
  }
}

async function openScore(score, source = null, compare = null) {
  if (!score) return;
  stop();
  status('楽譜の描画と分析の読み込み中…');
  S.score = score; S.sel = -1; S.selCmp = -1; S.posQ = null; S.accuracy = null; clearHistory();
  try {
    const [rend] = await Promise.all([getJSON(`/api/render?score=${encodeURIComponent(score)}`), loadAnalysis(source, compare, false)]);
    if (S.score !== score) return;
    $('svg').innerHTML = rend.svg;
    S.svgKey = score;
    $('sheet').scrollTop = 0;
    relayout();
    status(`${rend.score}(${rend.path})。描画 ${rend.seconds} 秒。帯か楽譜をクリックして和音・小節を選び、スペースで鳴らす`);
    loadAccuracy();
  } catch (e) { status('開けませんでした: ' + e.message); }
}

async function loadAnalysis(source = S.R && S.R.source, compare = S.R && S.R.compare, draw = true) {
  const q = new URLSearchParams({ score: S.score });
  if (source) q.set('source', source);
  if (compare) q.set('compare', compare);
  const r = await getJSON(`/api/analysis?${q}`);
  if (!S.R || r.source !== S.R.source) clearHistory();   // 表示する推定を変えたら、取り消しの履歴は捨てる
  return applyAnalysis(r, draw);
}

// 分析(GET /api/analysis か、直した後の POST の応答)を画面に当てはめる
function applyAnalysis(r, draw = true) {
  S.R = r;
  if (!r.compare_data) r.compare = '';
  const qs = new URLSearchParams({ score: S.score, source: r.source });
  if (r.compare) qs.set('compare', r.compare);
  history.replaceState(null, '', '?' + qs);
  const opt = (s) => `<option value="${esc(s.id)}" ${s.kind === 'error' ? 'disabled' : ''}>${esc(s.label)}</option>`;
  $('source-sel').innerHTML = r.sources.map(opt).join('');
  $('source-sel').value = r.source;
  $('compare-sel').innerHTML = '<option value="">なし</option>' + r.sources.filter((s) => s.id !== r.source).map(opt).join('');
  $('compare-sel').value = r.compare || '';
  const src = r.sources.find((s) => s.id === r.source) || {};
  $('source-kind').textContent = (KIND_JA[src.kind] || src.kind || '') +
    (r.data.phrase_source === 'auto' && r.source !== 'auto' ? '(句は自動)' : '') +
    (r.data.missing.length ? `(推定しない: ${r.data.missing.join('・')})` : '');
  $('source-kind').className = 'badge ' + (src.kind || '');
  $('source-kind').title = src.path || '';
  if (!S.tempoSet) $('tempo').value = Math.round(r.tempo || 80);
  if (S.sel >= r.data.segs.length) S.sel = -1;
  if (S.posQ !== null) S.sel = segAt(r.data.segs, S.posQ);
  S.selCmp = r.compare_data && S.sel >= 0 ? segAt(r.compare_data.segs, S.posQ !== null ? S.posQ : r.data.segs[S.sel].q) : -1;
  if (draw) { drawOverlay(); }
  renderSide();
  renderAccuracyHighlight();
  return r;
}

// ---- ページの楽譜の上の位置(四分音符 -> 段と横の位置)
function measureRect(m) {   // 小節の範囲: 五線の線だけから(小節をまたぐ記号を含めない)
  const lines = m.querySelectorAll(':scope > g.staff > path');
  if (!lines.length) return m.getBoundingClientRect();
  let l = Infinity, t = Infinity, r = -Infinity, b = -Infinity;
  for (const x of lines) { const q = x.getBoundingClientRect(); l = Math.min(l, q.left); t = Math.min(t, q.top); r = Math.max(r, q.right); b = Math.max(b, q.bottom); }
  return { left: l, top: t, right: r, bottom: b };
}

function layout() {
  const R = S.R, sheet = $('sheet');
  const els = [...$('svg').querySelectorAll('g.measure')];
  if (!R || !els.length) return null;
  const sr = sheet.getBoundingClientRect(), ox = -sr.left + sheet.scrollLeft, oy = -sr.top + sheet.scrollTop;
  const sysEls = [], systems = [], ms = [];
  els.forEach((el, i) => {
    const r = measureRect(el), sys = el.closest('g.system');
    let si = sysEls.indexOf(sys);
    if (si < 0) { si = sysEls.length; sysEls.push(sys); systems.push({ left: Infinity, right: -Infinity, top: Infinity, bottom: -Infinity }); }
    const s = systems[si];
    s.left = Math.min(s.left, r.left + ox); s.right = Math.max(s.right, r.right + ox);
    s.top = Math.min(s.top, r.top + oy); s.bottom = Math.max(s.bottom, r.bottom + oy);
    const mm = R.measures[i] || { q: i, len: 1 };
    ms.push({ sys: si, left: r.left + ox, right: r.right + ox, q0: mm.q, q1: mm.q + mm.len, pts: [] });
  });
  // 楽譜の音の始まり: その位置の音符の符頭の左端(いちばん左のもの)
  let mi = 0;
  for (const [q, ids] of R.onsets) {
    while (mi + 1 < ms.length && ms[mi + 1].q0 <= q + 1e-9) mi++;
    let x = Infinity;
    for (const id of ids) {
      const el = document.getElementById('n-' + id);
      if (!el) continue;
      const h = el.querySelector('.notehead') || el;
      x = Math.min(x, h.getBoundingClientRect().left + ox);
    }
    const m = ms[mi];
    if (m && Number.isFinite(x) && x >= m.left - 2 && x <= m.right + 2) m.pts.push([q, x]);
  }
  for (const m of ms) {
    // 小節の頭に音があれば、その音符の位置を小節の頭とする(なければ小節の左端)。位置も横の位置も増える点だけ残す
    const inner = m.pts.filter((p) => p[0] > m.q0 - 1e-6 && p[0] < m.q1 - 1e-6);
    const pts = [...(inner.length && near(inner[0][0], m.q0) ? [] : [[m.q0, m.left + 4]]), ...inner, [m.q1, m.right]];
    const out = [];
    for (const p of pts) {
      const last = out[out.length - 1];
      if (!last || (p[0] > last[0] + 1e-6 && p[1] > last[1])) out.push(p);
    }
    m.pts = out;
  }
  const lanes = R.compare_data ? 2 : 1;
  systems.forEach((s) => { s.band = s.bottom + 18; s.bandBottom = s.band + lanes * (LANE_H + GAP); });
  if (els.length !== R.measures.length) status(`注意: 楽譜の小節の数(${R.measures.length})と描画の小節の数(${els.length})が合いません`);
  return { systems, ms };
}

function measureOf(q, end = false) {
  const ms = S.geo.ms;
  let i = 0;
  while (i + 1 < ms.length && ms[i + 1].q0 <= q + 1e-9) i++;
  // 区間の終わりが段の最初の小節の頭なら、前の段の右端(同じ段の中なら次の小節の最初の音符まで伸ばす)
  if (end && i > 0 && near(ms[i].q0, q) && ms[i].sys !== ms[i - 1].sys) i--;
  return i;
}
// 位置 q の {sys, x}。end: 区間の終わりとして(段の頭なら前の段の右端に置く)
function qx(q, end = false) {
  const m = S.geo.ms[measureOf(q, end)], p = m.pts;
  if (q <= p[0][0]) return { sys: m.sys, x: p[0][1] };
  for (let k = 1; k < p.length; k++) {
    if (q <= p[k][0] + 1e-9) {
      const [qa, xa] = p[k - 1], [qb, xb] = p[k];
      return { sys: m.sys, x: xa + (xb - xa) * (q - qa) / ((qb - qa) || 1) };
    }
  }
  return { sys: m.sys, x: p[p.length - 1][1] };
}
// 区間 [a, b) を段ごとに分けた横の範囲 [{sys, x0, x1}]
function spans(a, b) {
  const A = qx(a), B = qx(b, true), sy = S.geo.systems, out = [];
  for (let s = A.sys; s <= B.sys; s++) {
    out.push({ sys: s, x0: s === A.sys ? A.x : sy[s].left, x1: s === B.sys ? B.x : sy[s].right });
  }
  return out;
}

function relayout() {
  S.geo = layout();
  drawOverlay();
}

// ---- 帯
const segAt = (segs, q) => { let i = -1; for (let k = 0; k < segs.length; k++) if (segs[k].q <= q + 1e-6) i = k; return Math.max(0, i); };
const marks = (d) => ({ cad: d.segs.filter((s) => s.cadence).map((s) => [s.q, s.cadence]), ph: d.phrases });

// 比べる: 調・ローマ数字が違う範囲(片方が推定しないものは比べない)
function diffRanges() {
  const R = S.R, a = R.data.segs, b = R.compare_data.segs, out = [];
  if (!a.length || !b.length) return out;
  const harm = !R.data.missing.includes('調・和声') && !R.compare_data.missing.includes('調・和声');
  if (!harm) return out;
  const qs = [...new Set([...a, ...b].flatMap((s) => [s.q, s.end]))].sort((x, y) => x - y);
  for (let i = 0; i + 1 < qs.length; i++) {
    const x = (qs[i] + qs[i + 1]) / 2, sa = a[segAt(a, x)], sb = b[segAt(b, x)];
    const key = sa.key !== sb.key, roman = sa.roman !== sb.roman;
    if (!(key || roman)) continue;
    const last = out[out.length - 1];
    if (last && near(last.q1, qs[i]) && last.key === key && last.roman === roman) last.q1 = qs[i + 1];
    else out.push({ q0: qs[i], q1: qs[i + 1], key, roman, a: sa, b: sb });
  }
  return out;
}

function diffSummary() {
  const R = S.R, segs = R.data.segs, total = segs.length ? segs[segs.length - 1].end - segs[0].q : 0;
  const r = diffRanges();
  const len = (k) => r.filter((x) => x[k]).reduce((s, x) => s + x.q1 - x.q0, 0);
  const A = marks(R.data), B = marks(R.compare_data);
  const pct = (x) => total ? Math.round(100 * x / total) + '%' : '-';
  const parts = [];
  const miss = (k) => R.data.missing.includes(k) || R.compare_data.missing.includes(k);
  parts.push(miss('調・和声') ? '調・和声: 片方が推定しない' : `違う所(長さの割合): 調 ${pct(len('key'))}・ローマ数字 ${pct(len('roman'))}`);
  if (!miss('終止')) {
    const same = A.cad.filter(([q, k]) => B.cad.some(([p, j]) => near(p, q) && j === k)).length;
    parts.push(`終止 同じ ${same}(${A.cad.length} と ${B.cad.length})`);
  }
  if (!miss('句')) {
    const same = A.ph.filter((q) => B.ph.some((p) => near(p, q))).length;
    parts.push(`句の頭 同じ ${same}(${A.ph.length} と ${B.ph.length})`);
  }
  return '比べる: ' + parts.join(' / ');
}

function div(cls, x, y, w, h, text = '') {
  const d = document.createElement('div');
  d.className = cls;
  d.style.left = x + 'px'; d.style.top = y + 'px';
  if (w !== null) d.style.width = Math.max(0, w) + 'px';
  if (h !== null) d.style.height = h + 'px';
  if (text) d.textContent = text;
  return d;
}

function drawOverlay() {
  const ov = $('overlay');
  ov.innerHTML = '';
  const R = S.R;
  if (!R || !S.geo || S.svgKey !== S.score) return;
  // 比べる推定の有無で帯の段の数が変わるので、段の位置を決め直す
  const lanes = R.compare_data ? 2 : 1;
  S.geo.systems.forEach((s) => { s.bandBottom = s.band + lanes * (LANE_H + GAP); });
  const frag = document.createDocumentFragment();
  if (R.compare_data) {
    for (const r of diffRanges()) {
      for (const p of spans(r.q0, r.q1)) {
        const s = S.geo.systems[p.sys];
        frag.appendChild(div('dif', p.x0, s.band - 1, p.x1 - p.x0, lanes * (LANE_H + GAP)));
      }
    }
  }
  lane(frag, R.data, 0, R.compare_data, 'main');
  if (R.compare_data) lane(frag, R.compare_data, 1, R.data, 'cmp');
  // 段の左の名前
  for (const s of S.geo.systems) {
    frag.appendChild(div('lanelbl', 0, s.band + KEY_H, s.left - 8, CH_H, R.compare_data ? '表示' : ''));
    if (R.compare_data) frag.appendChild(div('lanelbl', 0, s.band + LANE_H + GAP + KEY_H, s.left - 8, CH_H, '比べる'));
  }
  ov.appendChild(frag);
  drawCursor();
  $('diff-summary').textContent = R.compare_data ? diffSummary() : '';
}

// 1 つの推定の段: 上に調(変わる所と段の頭に名前)、下に和音(機能で色分け、ローマ数字)、終止(到着の位置の左に赤い札)、
// 句の頭(段の上から帯の下までの線と {)。other があれば、相手にない終止・句の頭を赤くする
function lane(frag, d, k, other, which) {
  const sy = S.geo.systems, y = (s) => sy[s].band + k * (LANE_H + GAP);
  const om = other ? marks(other) : null;
  const harmMissing = d.missing.includes('調・和声');
  let lastKey = null;
  const seenSys = new Set();
  d.segs.forEach((s, i) => {
    for (const p of spans(s.q, s.end)) {
      const w = p.x1 - p.x0, top = y(p.sys);
      if (harmMissing) {
        frag.appendChild(div('k none', p.x0, top, w, KEY_H));
        const c = div('c fn-', p.x0, top + KEY_H, w, CH_H);
        c.style.borderLeft = '0';
        frag.appendChild(c);
        continue;
      }
      const firstInSys = !seenSys.has(p.sys);
      seenSys.add(p.sys);
      const change = s.key !== lastKey;
      const kd = div('k ' + (!s.key ? 'none' : /^[a-g]/.test(s.key) ? 'minor' : 'major') + (change ? ' change' : ''), p.x0, top, w, KEY_H,
                     change || firstInSys ? (s.key || '?') : '');
      frag.appendChild(kd);
      const sel = which === 'main' ? S.sel === i : S.selCmp === i;
      const c = div(`c fn-${s.function || ''}${sel ? ' sel' : ''}`, p.x0, top + KEY_H, w, CH_H, w > 12 ? s.roman : '');
      c.title = `${s.bar} 小節 ${+s.beat.toFixed(2)} 拍: ${s.key} ${s.roman} ${s.function}${s.cadence ? ' ' + s.cadence : ''}`;
      c.onclick = (e) => { e.stopPropagation(); selectSeg(which, i, false, bandQ(p.sys, e)); };
      frag.appendChild(c);
    }
    lastKey = s.key;
    if (s.cadence) {
      const p = qx(s.q), only = om && !other.missing.includes('終止') && !om.cad.some(([q, kk]) => near(q, s.q) && kk === s.cadence);
      const el = div('cad' + (only ? ' only' : ''), 0, y(p.sys) + KEY_H + CH_H - 2, null, null, s.cadence);
      el.style.left = p.x + 'px'; el.style.transform = 'translateX(-100%)';
      frag.appendChild(el);
    }
  });
  for (const q of d.phrases) {
    const p = qx(q), s = sy[p.sys];
    const only = om && !other.missing.includes('句') && !om.ph.some((x) => near(x, q));
    const top = k === 0 ? s.top - 6 : y(p.sys);
    frag.appendChild(div('ph' + (only ? ' only' : ''), p.x - 1, top, null, y(p.sys) + LANE_H - top));
    frag.appendChild(div('phl' + (only ? ' only' : ''), p.x + 3, k === 0 ? s.top - 20 : y(p.sys) - 2, null, null, '{'));
  }
}

// ---- 選ぶ
// q: 和音の中の選んだ位置(帯をクリックした所。省くと和音の頭)。区切るときはこの位置で区切る
function selectSeg(which, i, scroll = false, q = null) {
  const R = S.R, d = which === 'main' ? R.data : R.compare_data;
  const s = d.segs[i];
  if (!s) return;
  S.posQ = q !== null && q > s.q - 1e-6 && q < s.end - 1e-6 ? q : s.q;
  S.sel = which === 'main' ? i : segAt(R.data.segs, S.posQ);
  S.selCmp = R.compare_data ? (which === 'cmp' ? i : segAt(R.compare_data.segs, S.posQ)) : -1;
  drawOverlay();
  renderSelInfo();
  if (scroll) reveal(s.q);
}

// 段 sys の横の位置(クリックした所)に最も近い楽譜の位置(音の始まりか小節の頭)
function nearestQ(sys, x) {
  let best = null, d = Infinity;
  for (const m of S.geo.ms) {
    if (m.sys !== sys || x < m.left - 2 || x > m.right + 2) continue;
    for (const p of m.pts.slice(0, -1)) if (Math.abs(p[1] - x) < d) { d = Math.abs(p[1] - x); best = p[0]; }
  }
  return best;
}
function bandQ(sys, e) {
  const sr = $('sheet').getBoundingClientRect();
  return nearestQ(sys, e.clientX - sr.left + $('sheet').scrollLeft);
}

function reveal(q) {
  const p = qx(q), s = S.geo.systems[p.sys], sheet = $('sheet');
  if (s.top - 30 < sheet.scrollTop || s.bandBottom + 10 > sheet.scrollTop + sheet.clientHeight) sheet.scrollTop = s.top - 60;
}

// 楽譜をクリック: その小節の中で最も近い音の始まりを選ぶ(和音も選ぶ)
$('svg').addEventListener('click', (e) => {
  if (!S.geo) return;
  const m = e.target.closest('g.measure');
  if (!m) return;
  const i = [...$('svg').querySelectorAll('g.measure')].indexOf(m);
  const g = S.geo.ms[i];
  if (!g) return;
  const sr = $('sheet').getBoundingClientRect(), x = e.clientX - sr.left + $('sheet').scrollLeft;
  let best = g.pts[0];
  for (const p of g.pts.slice(0, -1)) if (Math.abs(p[1] - x) < Math.abs(best[1] - x)) best = p;
  S.posQ = best[0];
  S.sel = segAt(S.R.data.segs, best[0]);
  S.selCmp = S.R.compare_data ? segAt(S.R.compare_data.segs, best[0]) : -1;
  drawOverlay();
  renderSelInfo();
});

// ---- 右の欄
function renderSide() {
  renderSelInfo();
  const R = S.R, d = R.data;
  const cads = d.segs.map((s, i) => [s, i]).filter(([s]) => s.cadence);
  $('cad-count').textContent = d.missing.includes('終止') ? '(この推定は終止を推定しない)' : `${cads.length} 個・句の頭 ${d.phrases.length}`;
  $('cad-list').innerHTML = '';
  for (const [s, i] of cads) {
    const li = document.createElement('li');
    li.textContent = `${s.bar} 小節 ${+s.beat.toFixed(2)} 拍  ${s.cadence}(${s.key} ${s.roman})`;
    li.onclick = () => selectSeg('main', i, true);
    $('cad-list').appendChild(li);
  }
  const on = !!R.compare_data;
  $('diff-head').hidden = $('diff-list').hidden = !on;
  $('diff-list').innerHTML = '';
  if (!on) return;
  const items = diffRanges().map((r) => ({ q: r.q0, html: `${r.a.bar} 小節 ${+r.a.beat.toFixed(2)} 拍  ` +
    (r.key ? `調 <span class="red">${esc(r.a.key)} / ${esc(r.b.key)}</span> ` : '') + `${esc(r.a.roman)} / ${esc(r.b.roman)}` }));
  const A = marks(d), B = marks(R.compare_data);
  const segPos = (q) => { const s = d.segs[segAt(d.segs, q)]; return `${s.bar} 小節`; };
  if (!d.missing.includes('終止') && !R.compare_data.missing.includes('終止')) {
    for (const [q, k] of A.cad) if (!B.cad.some(([p, j]) => near(p, q) && j === k)) items.push({ q, html: `${segPos(q)} 終止 <span class="red">${k}</span> は表示だけ` });
    for (const [q, k] of B.cad) if (!A.cad.some(([p, j]) => near(p, q) && j === k)) items.push({ q, html: `${segPos(q)} 終止 <span class="red">${k}</span> は比べる方だけ` });
  }
  if (!d.missing.includes('句') && !R.compare_data.missing.includes('句')) {
    for (const q of A.ph) if (!B.ph.some((p) => near(p, q))) items.push({ q, html: `${segPos(q)} 句の頭 { は表示だけ` });
    for (const q of B.ph) if (!A.ph.some((p) => near(p, q))) items.push({ q, html: `${segPos(q)} 句の頭 { は比べる方だけ` });
  }
  items.sort((a, b) => a.q - b.q);
  $('diff-head').textContent = `違う所 ${items.length} か所`;
  for (const it of items) {
    const li = document.createElement('li');
    li.innerHTML = it.html;
    li.onclick = () => { selectSeg('main', segAt(d.segs, it.q), true); S.posQ = it.q; };
    $('diff-list').appendChild(li);
  }
}

function renderSelInfo() {
  const R = S.R;
  renderEdit();
  if (!R || S.sel < 0) { $('sel-info').textContent = '和音の帯か楽譜をクリックすると選べます。'; return; }
  const s = R.data.segs[S.sel], c = R.compare_data && S.selCmp >= 0 ? R.compare_data.segs[S.selCmp] : null;
  const row = (name, a, b) => `<tr><th>${name}</th><td>${esc(a || '-')}</td>${c ? `<td class="${a !== b ? 'red' : ''}">${esc(b || '-')}</td>` : ''}</tr>`;
  const pos = S.posQ !== null ? S.posQ : s.q;
  const m = R.measures[measureOf(pos)];
  $('sel-info').innerHTML = `<table>${c ? '<tr><th></th><td class="muted">表示</td><td class="muted">比べる</td></tr>' : ''}` +
    `<tr><th>位置</th><td colspan="2">${esc(m ? m.n : '')} 小節 ${m ? +(pos - m.q + 1).toFixed(2) : ''} 拍(和音は ${esc(s.bar)} 小節 ${+s.beat.toFixed(2)} 拍から ${+(s.end - s.q).toFixed(2)} 拍)</td></tr>` +
    row('調', s.key, c && c.key) + row('ローマ数字', s.roman, c && c.roman) + row('機能', s.function, c && c.function) +
    row('終止', s.cadence, c && c.cadence) + row('句の頭', s.phrase ? '{' : '', c && (c.phrase ? '{' : '')) + '</table>';
}

// ---- 直す(T41)
// 選んだ和音の調・ローマ数字・機能・終止・句の頭を直す、区切りを足す・消す。直すたびに、表示している推定の行の並び
// (segs の q・key・roman・function・cadence・phrase)を直して送り、サーバーが楽譜ごとの分析の TSV に人が直したファイルとして書く
// (POST /api/analysis)。人の修正がない楽譜では、表示している推定(専門家・手法など)を元に作る。
// 取り消し・やり直しは画面を開いている間だけ(前の行の並びを送り直す)。値はサーバーが確かめ、読めなければ知らせる
const rowOf = (s) => ({ q: s.q, key: s.key, roman: s.roman, function: s.function, cadence: s.cadence, phrase: !!s.phrase });
const posText = (q) => { const m = S.R.measures[measureOf(q)]; return m ? `${m.n} 小節 ${+(q - m.q + 1).toFixed(2)} 拍` : ''; };

function clearHistory() { S.undo = []; S.redo = []; renderHistory(); }
function renderHistory() {
  $('btn-undo').disabled = !S.undo.length || S.busy;
  $('btn-redo').disabled = !S.redo.length || S.busy;
}

function renderEdit() {
  const R = S.R, s = R && S.sel >= 0 ? R.data.segs[S.sel] : null;
  const noHarm = !!R && R.data.missing.includes('調・和声');
  const can = !!s && !noHarm && !S.busy;
  for (const id of ['ed-key', 'ed-roman', 'ed-function', 'ed-cadence', 'ed-phrase']) $(id).disabled = !can;
  $('ed-key').classList.remove('bad'); $('ed-roman').classList.remove('bad');
  $('edit-msg').textContent = '';
  renderHistory();
  if (!R) { $('edit-note').textContent = ''; return; }
  const src = R.sources.find((x) => x.id === R.source) || {}, file = R.sources.find((x) => x.id === 'file');
  $('edit-note').textContent = noHarm ? 'この推定は調・和声を推定しないので、修正の元にできません。' :
    R.source === 'file' && src.kind === 'edited' ? `人の修正を直します(書くたびに前のものを .bak に残します): ${R.shared_path}` :
    `直すと「${src.label}」を元に人の修正を作り、${R.shared_path} に書きます` +
    (file && R.source !== 'file' ? '(今ある TSV は確かめてから置き換え、.bak に残します)' : '');
  if (!s) {
    for (const id of ['ed-key', 'ed-roman']) $(id).value = '';
    $('ed-function').value = ''; $('ed-cadence').value = ''; $('ed-phrase').checked = false;
    $('ed-pos').textContent = '和音を選ぶと直せます';
    $('ed-split').disabled = $('ed-split-phrase').disabled = $('ed-merge').disabled = true;
    return;
  }
  $('ed-pos').textContent = `${s.bar} 小節 ${+s.beat.toFixed(2)} 拍から`;
  $('ed-key').value = s.key; $('ed-roman').value = s.roman; $('ed-function').value = s.function;
  $('ed-cadence').value = s.cadence; $('ed-phrase').checked = !!s.phrase;
  const inside = S.posQ !== null && S.posQ > s.q + 1e-6 && S.posQ < s.end - 1e-6;
  $('ed-split').disabled = $('ed-split-phrase').disabled = !can || !inside;
  const at = inside ? posText(S.posQ) : '';
  $('ed-split').title = inside ? `${at}で区切る` : '帯か楽譜の、この和音の途中をクリックしてから';
  $('ed-split-phrase').title = inside ? `${at}で区切り、そこから句を始める` : '帯か楽譜の、この和音の途中をクリックしてから';
  $('ed-merge').disabled = !can || S.sel === 0;
}

// 直して送る。fn(rows) が行の並びを書き換える(false を返せば何もしない)。送れたら true
async function edit(fn, what) {
  const R = S.R;
  if (!R || S.busy) return false;
  const before = R.data.segs.map(rowOf), rows = before.map((r) => ({ ...r }));
  if (fn(rows) === false) return false;
  const ok = await send(rows, R.source);
  if (ok) {
    S.undo.push(before); S.redo = []; renderHistory();
    status(`直しました(${what})。${S.R.shared_path} に書きました。`);
  }
  return ok;
}

function post(body) {
  return fetch('/api/analysis', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
}

// 行の並びを送る。source は元にした推定。比べる推定がなく、ほかの推定を元に直し始めたときは、その推定と比べる
async function send(rows, source) {
  const R = S.R, score = S.score;
  const body = { score, rows, source, compare: R.compare || (source !== 'file' ? source : ''), base_mtime: R.file_mtime };
  S.busy = true; renderHistory();
  try {
    let res = await post(body);
    if (res.status === 409) {
      const info = await res.json();
      const ex = info.exists || {};
      const go = await askChoice(info.error, ex.path ? `${ex.path}(${new Date(ex.mtime * 1000).toLocaleString()} 更新)` : '',
                                 '置き換える(前のものは .bak に)');
      if (!go) {
        status('書きませんでした。今の分析の TSV を読み直します。');
        if (score === S.score) await loadAnalysis().catch(() => {});
        return false;
      }
      res = await post({ ...body, overwrite: true });
    }
    const j = await res.json();
    if (!res.ok) throw new Error(j.error || res.statusText);
    if (score !== S.score) return false;
    S.busy = false;
    applyAnalysis(j);
    const o = [...$('score-sel').options].find((x) => x.value === score);
    if (o && !o.textContent.includes('(修正あり)')) o.textContent += '(修正あり)';
    loadAccuracy();
    return true;
  } catch (e) {
    S.busy = false;
    renderEdit();
    $('edit-msg').textContent = e.message;
    status('直せませんでした: ' + e.message);
    return false;
  } finally {
    S.busy = false; renderHistory();
  }
}

async function editField(field, value) {
  const i = S.sel;
  const ok = await edit((rows) => {
    const r = rows[i];
    if (!r || r[field] === value) return false;
    r[field] = value;
    if (field === 'roman' || field === 'key') r.function = '';   // 機能は和音と調から決め直す
  }, { key: '調', roman: '和音', function: '機能', cadence: '終止', phrase: '句の頭' }[field]);
  if (!ok && (field === 'key' || field === 'roman') && $('edit-msg').textContent) {   // 読めない値: 入れた値を残して印を付ける
    $('ed-' + field).value = value; $('ed-' + field).classList.add('bad'); $('ed-' + field).focus();
  }
}
function split(phrase) {
  const i = S.sel, q = S.posQ;
  edit((rows) => {
    const r = rows[i];
    if (!r || q === null || q <= r.q + 1e-6 || (rows[i + 1] && q >= rows[i + 1].q - 1e-6)) return false;
    rows.splice(i + 1, 0, { ...r, q, cadence: '', phrase: !!phrase });
  }, phrase ? '句の頭を足した' : '区切りを足した');
}
function merge() {
  const i = S.sel;
  if (i <= 0) return;
  const prevQ = S.R.data.segs[i - 1].q;
  edit((rows) => { rows.splice(i, 1); S.posQ = prevQ; }, '区切りを消した');
}
async function undoRedo(redo) {
  const from = redo ? S.redo : S.undo, to = redo ? S.undo : S.redo;
  if (!from.length || S.busy || !S.R) return;
  if (S.R.source !== 'file') { status('取り消し・やり直しは、分析の TSV(人の修正)を表示しているときだけです。'); return; }
  const rows = from.pop(), cur = S.R.data.segs.map(rowOf);
  if (await send(rows, 'file')) { to.push(cur); status(redo ? '1 つやり直しました。' : '1 つ取り消しました。'); } else from.push(rows);
  renderHistory();
}

function askChoice(msg, detail, okLabel) {
  return new Promise((resolve) => {
    const dlg = $('confirm');
    $('confirm-msg').textContent = msg; $('confirm-detail').textContent = detail || ''; $('confirm-ok').textContent = okLabel;
    const done = (v) => { dlg.close(); resolve(v); };
    $('confirm-ok').onclick = () => done(true);
    $('confirm-cancel').onclick = () => done(false);
    dlg.oncancel = (e) => { e.preventDefault(); done(false); };
    dlg.showModal();
  });
}

// ---- 専門家の注釈との一致(compare_methods と同じ数え方)
async function loadAccuracy() {
  const score = S.score;
  $('accuracy').textContent = '計算中…';
  try {
    const a = await getJSON(`/api/accuracy?score=${encodeURIComponent(score)}`);
    if (score !== S.score) return;
    S.accuracy = a;
    if (!a.available) { $('accuracy').textContent = a.reason; return; }
    const head = ['推定', ...a.head];
    $('accuracy').innerHTML = `<div class="muted">${esc(a.title)}(${esc(a.piece)})${a.dev ? '。この曲は手法の調整に使った(DEV)' : ''}。` +
      '調・根音・ローマ数字は時間の割合。終止は位置の差 1.5 拍以内、句の頭は 1 拍以内で一致</div>' +
      `<table><tr>${head.map((h) => `<th>${esc(h)}</th>`).join('')}</tr>` +
      a.rows.map((r) => `<tr data-id="${esc(r.id)}"><td title="${esc(labelOf(r.id))}">${esc(labelOf(r.id))}</td>${r.cells.map((x) => `<td>${esc(x)}</td>`).join('')}</tr>`).join('') +
      '</table>';
    renderAccuracyHighlight();
  } catch (e) { $('accuracy').textContent = '計算できませんでした: ' + e.message; }
}
function labelOf(id) { const s = S.R && S.R.sources.find((x) => x.id === id); return s ? s.label : id; }
function renderAccuracyHighlight() {
  for (const tr of $('accuracy').querySelectorAll('tr[data-id]')) {
    tr.classList.toggle('cur', !!S.R && (tr.dataset.id === S.R.source || tr.dataset.id === S.R.compare));
  }
}

// ---- 鳴らす(合成音。四分音符の位置をテンポで秒にする)
let actx = null, master = null;
function ensureAudio() {
  if (!actx) {
    actx = new AudioContext();
    const comp = actx.createDynamicsCompressor(); comp.connect(actx.destination);
    master = actx.createGain(); master.gain.value = +$('vol').value; master.connect(comp);
  }
  if (actx.state === 'suspended') actx.resume();
}
function voice(when, dur, pitch) {
  const f = 440 * Math.pow(2, (pitch - 69) / 12), peak = 0.12;
  const tau = 0.4 + 2.2 * Math.max(0, Math.min(1, (108 - pitch) / 87));   // 低い音ほど長く響く
  const g = actx.createGain(), lp = actx.createBiquadFilter();
  lp.type = 'lowpass'; lp.frequency.value = Math.min(9000, f * 8);
  const o1 = actx.createOscillator(), o2 = actx.createOscillator(), g2 = actx.createGain();
  o1.type = 'triangle'; o1.frequency.value = f; o2.type = 'sine'; o2.frequency.value = 2 * f; g2.gain.value = 0.3;
  o1.connect(g); o2.connect(g2); g2.connect(g); g.connect(lp); lp.connect(master);
  g.gain.setValueAtTime(0, when);
  g.gain.linearRampToValueAtTime(peak, when + 0.004);
  g.gain.setTargetAtTime(0, when + 0.004, tau);
  g.gain.setTargetAtTime(0, when + Math.max(0.03, dur), 0.04);
  const end = when + Math.max(0.03, dur) + 0.3;
  o1.start(when); o2.start(when); o1.stop(end); o2.stop(end);
  return { o1, o2 };
}
const player = { playing: false, from: 0, until: null, t0: 0, spq: 0.75, next: 0, voices: [], timer: null, raf: null };

// from から(until があればそこまで)鳴らす。音は 1 秒先まで少しずつ予約する
function play(from, until = null) {
  if (!S.R) return;
  ensureAudio();
  stop();
  const notes = S.R.notes;
  Object.assign(player, { playing: true, from, until, t0: actx.currentTime + 0.08, spq: 60 / (+$('tempo').value || 80), voices: [] });
  player.next = notes.findIndex((n) => n[0] >= from - 1e-6);
  if (player.next < 0) player.next = notes.length;
  const pump = () => {
    const horizon = actx.currentTime + 1.0;
    while (player.next < notes.length) {
      const [q, d, p] = notes[player.next];
      if (until !== null && q >= until - 1e-6) { player.next = notes.length; break; }
      const when = player.t0 + (q - from) * player.spq;
      if (when > horizon) break;
      const dd = (until !== null ? Math.min(d, until - q) : d) * player.spq;
      player.voices.push(voice(Math.max(when, actx.currentTime), dd, p));
      player.next++;
    }
    player.voices = player.voices.slice(-400);
  };
  pump();
  player.timer = setInterval(pump, 250);
  const lastQ = until !== null ? until : notes.length ? Math.max(...notes.map((n) => n[0] + n[1])) : from;
  const tick = () => {
    if (!player.playing) return;
    const q = from + (actx.currentTime - player.t0) / player.spq;
    if (q >= lastQ) { stop(); return; }
    S.cursorQ = Math.max(from, q);
    drawCursor(true);
    player.raf = requestAnimationFrame(tick);
  };
  player.raf = requestAnimationFrame(tick);
  $('btn-play').textContent = '■ 止める';
}
function stop() {
  if (player.timer) clearInterval(player.timer);
  if (player.raf) cancelAnimationFrame(player.raf);
  if (actx) for (const v of player.voices) { try { v.o1.stop(); v.o2.stop(); } catch (e) { /* 終わっている */ } }
  player.voices = []; player.playing = false; player.timer = null;
  S.cursorQ = null;
  drawCursor();
  $('btn-play').textContent = '▶ 鳴らす';
}
let cursorEl = null;
function drawCursor(follow = false) {
  if (cursorEl) { cursorEl.remove(); cursorEl = null; }
  if (S.cursorQ === null || S.cursorQ === undefined || !S.geo) return;
  const p = qx(S.cursorQ), s = S.geo.systems[p.sys];
  cursorEl = div('cursor', p.x - 1, s.top - 8, null, s.bandBottom - s.top + 8);
  $('overlay').appendChild(cursorEl);
  if (follow) reveal(S.cursorQ);
}
function playFromSel() {
  if (player.playing) { stop(); return; }
  const R = S.R;
  if (!R) return;
  const from = S.posQ !== null ? S.posQ : S.sel >= 0 ? R.data.segs[S.sel].q : (R.measures[0] ? R.measures[0].q : 0);
  play(from);
}
function playChord() {
  const R = S.R;
  if (!R || S.sel < 0) { status('鳴らす和音を選んでください'); return; }
  const s = R.data.segs[S.sel];
  play(s.q, s.end);
}

// ---- 楽譜を選ぶ(--dir から)
async function browse(dir) {
  try {
    const r = await getJSON('/api/browse' + (dir ? `?dir=${encodeURIComponent(dir)}` : ''));
    S.browseDir = r.dir;
    $('browse-dir').textContent = r.dir;
    const ul = $('browse-list');
    ul.innerHTML = '';
    const add = (cls, text, fn) => { const li = document.createElement('li'); li.className = cls; li.textContent = text; li.onclick = fn; ul.appendChild(li); };
    if (r.parent) add('dir up', '..', () => browse(r.parent));
    for (const d of r.dirs) add('dir', d, () => browse(r.dir + '/' + d));
    for (const f of r.files) add('file', f.name, () => openFile(r.dir + '/' + f.name));
    if (!r.dirs.length && !r.files.length) add('muted', '(楽譜もフォルダもありません)', () => {});
  } catch (e) { $('browse-dir').textContent = e.message; }
}
function openFile(path) {
  $('browse').close();
  const id = 'file:' + path, sel = $('score-sel');
  if (![...sel.options].some((o) => o.value === id)) sel.insertAdjacentHTML('beforeend', `<option value="${esc(id)}">${esc(path)}</option>`);
  sel.value = id;
  openScore(id);
}

// ---- 操作
$('score-sel').onchange = (e) => openScore(e.target.value);
$('source-sel').onchange = (e) => {
  const cmp = S.R.compare === e.target.value ? '' : S.R.compare;
  loadAnalysis(e.target.value, cmp).catch((err) => status('読めませんでした: ' + err.message));
};
$('compare-sel').onchange = (e) => loadAnalysis(S.R.source, e.target.value).then(() => relayout())
  .catch((err) => status('読めませんでした: ' + err.message));
$('btn-play').onclick = playFromSel;
$('btn-chord').onclick = playChord;
$('btn-stop').onclick = stop;
$('btn-undo').onclick = () => undoRedo(false);
$('btn-redo').onclick = () => undoRedo(true);
$('ed-key').onchange = (e) => editField('key', e.target.value.trim());
$('ed-roman').onchange = (e) => editField('roman', e.target.value.trim());
$('ed-function').onchange = (e) => editField('function', e.target.value);
$('ed-cadence').onchange = (e) => editField('cadence', e.target.value);
$('ed-phrase').onchange = (e) => editField('phrase', e.target.checked);
$('ed-split').onclick = () => split(false);
$('ed-split-phrase').onclick = () => split(true);
$('ed-merge').onclick = merge;
$('tempo').onchange = () => { S.tempoSet = true; };
$('vol').oninput = (e) => { if (master) master.gain.value = +e.target.value; };
$('btn-browse').onclick = () => { $('browse').showModal(); browse(S.browseDir); };
$('browse-close').onclick = () => $('browse').close();
$('browse-open').onclick = () => { const p = $('browse-path').value.trim(); if (p) openFile(p); };
document.addEventListener('keydown', (e) => {
  if (e.target.closest('input, select, textarea, dialog')) return;
  if ((e.metaKey || e.ctrlKey) && (e.key === 'z' || e.key === 'Z' || e.key === 'y')) {   // 取り消し ⌘Z・やり直し ⌘⇧Z / Ctrl+Y
    e.preventDefault(); undoRedo(e.shiftKey || e.key === 'y'); return;
  }
  if (e.key === ' ') { e.preventDefault(); playFromSel(); }
  else if (e.key === 'Enter') { e.preventDefault(); playChord(); }
  else if (e.key === 'Escape') stop();
  else if ((e.key === 'ArrowRight' || e.key === 'ArrowLeft') && S.R) {
    e.preventDefault();
    const n = S.R.data.segs.length, i = S.sel < 0 ? 0 : Math.max(0, Math.min(n - 1, S.sel + (e.key === 'ArrowRight' ? 1 : -1)));
    selectSeg('main', i, true);
  }
});
let resizeTimer = null;
window.addEventListener('resize', () => { clearTimeout(resizeTimer); resizeTimer = setTimeout(relayout, 150); });
init().catch((e) => status('サーバーに接続できません: ' + e.message));
