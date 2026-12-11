// 楽曲分析アプリ(T39・T41・T56): ページの楽譜(Verovio)の各段の下に、和音(ローマ数字・機能の色)・調・終止・句の頭の帯を重ねる。
// 帯は楽譜の位置(四分音符)に沿う: 楽譜の音の始まりは、その音符の符頭の横の位置。音のない所は小節の中で比例させる。
// タブ(T56): (a) 和声(和音・調・機能・終止を直す)、(b) 句(句の頭を置く・消す・動かす。旋律の線)、(c) IDyOM(T50: 流れごとの IC の線の段・音符の色分け・位置ごとの IC の平均)。
// 楽譜の選択・楽譜の表示・再生・取り消し/やり直し・テンポ・音量・状態の行はタブの外(共通)。タブを替えても曲・位置は変わらない。
// 帯はどのタブでも 和音・調・終止・句 の順に出し、今のタブで直す帯は太く、ほかは薄く読むだけ。タブは URL の # に入れる。
// 推定は和声と句で別々に選べる(和声: source / compare、句: psource / pcompare)。直すと楽譜ごとの分析の TSV に、
// 表示している和音と句の頭を人が直したファイルとして書く(T41。句の頭は和音と別に持つので、句の頭を置いても和音は分かれない)。
// 取り消し・やり直しは全体で 1 本の履歴。項目にどのタブの修正かを持ち、別のタブの修正を戻すときはそのタブに切り替えて見せる。
// 判定の単位(T55): 和声のタブで (b') ha_direct の単位(小節・半小節・拍・切り口)とまとめ方を、全曲か範囲(小節単位)ごとに変える。
// 範囲は和音をクリックするとその和音の小節、Shift+クリックで広げる。区間は帯の一番上の「単位」の段に出す。変更は履歴に〔和声〕で入る。
// (d) リズムのタブ(T44): 拍節の強さ・IMA・シンコペーションの段を帯の下に出す(読むだけ)。(e) 手法のタブ(T44): 手法の一覧・作る・消す・
// 注釈との一致。どちらも和声・句の帯は読むだけ(押すとそのタブに移る)。
'use strict';
const $ = (id) => document.getElementById(id);
const S = { score: '', svgKey: '', R: null, geo: null, sel: -1, selCmp: -1, posQ: null, accuracy: null, undo: [], redo: [],
            busy: false, tab: 'harmony', moving: null, idyom: null, range: null, anchor: null, rhythm: null, me: null, meSel: null, job: null };
const TABS = ['harmony', 'phrase', 'idyom', 'rhythm', 'methods'];
const TAB_JA = { harmony: '和声', phrase: '句', idyom: 'IDyOM', rhythm: 'リズム', methods: '手法' };
const RO_TABS = ['idyom', 'rhythm', 'methods'];   // 和声・句の帯を読むだけで出すタブ(押すとそのタブに移る)
const KIND_JA = { edited: '人の修正', expert: '専門家', file: '自動の出力', auto: '自動', ha: "(b') 単位の指定", method: '手法', error: '読めない' };
const GAP = 4, BAND_TOP = 18;
const near = (a, b) => Math.abs(a - b) < 1e-6;
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

function status(s) { $('status').textContent = s; }

async function getJSON(url) {
  const r = await fetch(url);
  const j = await r.json();
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}

// ---- タブ(URL の # に入れる)
function tabFromHash() { const t = location.hash.replace('#', ''); return TABS.includes(t) ? t : 'harmony'; }
function setTab(tab, push = true) {
  if (!TABS.includes(tab)) tab = 'harmony';
  const changed = tab !== S.tab;
  S.tab = tab;
  document.body.dataset.tab = tab;
  for (const b of document.querySelectorAll('#tabbar .tab')) b.classList.toggle('on', b.dataset.tab === tab);
  if (push && location.hash !== '#' + tab) history.replaceState(null, '', location.pathname + location.search + '#' + tab);
  if (tab !== 'phrase') S.moving = null;
  $('btn-chord').textContent = tab === 'phrase' ? '♪ 句だけ' : '♪ 和音だけ';
  if (changed || !S.geo) { drawOverlay(); renderSide(); renderAccuracy(); }
  if (tab === 'idyom') loadIdyom();
  if (tab === 'rhythm') loadRhythm();
  if (tab === 'methods') loadMethods();
}

// ---- 楽譜の一覧と選択
async function init() {
  setTab(tabFromHash(), false);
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
    await openScore(sc, { source: q.get('source'), compare: q.get('compare'), psource: q.get('psource'), pcompare: q.get('pcompare') });
  }
}

async function openScore(score, sel = {}) {
  if (!score) return;
  stop();
  status('楽譜の描画と分析の読み込み中…');
  S.score = score; S.sel = -1; S.selCmp = -1; S.posQ = null; S.accuracy = null; S.idyom = null; S.moving = null; S.range = null; S.anchor = null;
  S.rhythm = null;
  clearHistory();
  try {
    const [rend] = await Promise.all([getJSON(`/api/render?score=${encodeURIComponent(score)}`), loadAnalysis(sel, false)]);
    if (S.score !== score) return;
    $('svg').innerHTML = rend.svg;
    S.svgKey = score;
    $('sheet').scrollTop = 0;
    relayout();
    status(`${rend.score}(${rend.path})。描画 ${rend.seconds} 秒。帯か楽譜をクリックして位置を選び、スペースで鳴らす`);
    loadAccuracy();
    if (S.tab === 'idyom') loadIdyom();
    if (S.tab === 'rhythm') loadRhythm();
    if (S.tab === 'methods') loadMethods();
  } catch (e) { status('開けませんでした: ' + e.message); }
}

// 今の選び(省いたものは今のまま)
function curSel() {
  const R = S.R;
  return R ? { source: R.source, compare: R.compare || '', psource: R.phrase.source || '', pcompare: R.phrase.compare || '' } : {};
}

async function loadAnalysis(sel = {}, draw = true) {
  const s = { ...curSel(), ...sel };
  const q = new URLSearchParams({ score: S.score });
  for (const k of ['source', 'compare', 'psource', 'pcompare']) if (s[k]) q.set(k, s[k]);
  const r = await getJSON(`/api/analysis?${q}`);
  // 表示する推定(和声か句)を変えたら、取り消しの履歴は捨てる(履歴は表示している推定の上の修正なので)
  if (!S.R || r.source !== S.R.source || r.phrase.source !== S.R.phrase.source) clearHistory();
  return applyAnalysis(r, draw);
}

// 分析(GET /api/analysis か、直した後の POST の応答)を画面に当てはめる
function applyAnalysis(r, draw = true) {
  S.R = r;
  if (!r.compare_data) r.compare = '';
  if (!r.phrase.compare_data) r.phrase.compare = '';
  const qs = new URLSearchParams({ score: S.score, source: r.source });
  if (r.compare) qs.set('compare', r.compare);
  if (r.phrase.source) qs.set('psource', r.phrase.source);
  if (r.phrase.compare) qs.set('pcompare', r.phrase.compare);
  history.replaceState(null, '', '?' + qs + '#' + S.tab);
  const opt = (s, label) => `<option value="${esc(s.id)}" ${s.kind === 'error' ? 'disabled' : ''}>${esc(label || s.label)}</option>`;
  $('source-sel').innerHTML = r.sources.map((s) => opt(s)).join('');
  $('source-sel').value = r.source;
  $('compare-sel').innerHTML = '<option value="">なし</option>' + r.sources.filter((s) => s.id !== r.source).map((s) => opt(s)).join('');
  $('compare-sel').value = r.compare || '';
  // 句の推定: 句を推定するものだけ(自作の自動分析は phrase.py)
  const plabel = (s) => s.id === 'auto' ? '自動(自作の規則、phrase.py)' : s.label;
  const psrcs = r.sources.filter((s) => !s.missing.includes('句'));
  $('psource-sel').innerHTML = psrcs.map((s) => opt(s, plabel(s))).join('');
  $('psource-sel').value = r.phrase.source || '';
  $('pcompare-sel').innerHTML = '<option value="">なし</option>' + psrcs.filter((s) => s.id !== r.phrase.source).map((s) => opt(s, plabel(s))).join('');
  $('pcompare-sel').value = r.phrase.compare || '';
  const badge = (el, sid, extra) => {
    const src = r.sources.find((s) => s.id === sid) || {};
    el.textContent = (KIND_JA[src.kind] || src.kind || '') + extra;
    el.className = 'badge ' + (src.kind || '');
    el.title = src.path || '';
  };
  badge($('source-kind'), r.source, r.data.missing.length ? `(推定しない: ${r.data.missing.join('・')})` : '');
  const pd = r.phrase.data;
  badge($('psource-kind'), r.phrase.source, pd && pd.phrase_source === 'auto' && r.phrase.source !== 'auto' ? '(句は自動で補った)' : '');
  if (!S.tempoSet) $('tempo').value = Math.round(r.tempo || 80);
  if (S.sel >= r.data.segs.length) S.sel = -1;
  if (S.posQ !== null) S.sel = segAt(r.data.segs, S.posQ);
  S.selCmp = r.compare_data && S.sel >= 0 ? segAt(r.compare_data.segs, S.posQ !== null ? S.posQ : r.data.segs[S.sel].q) : -1;
  if (draw) drawOverlay();
  renderSide();
  renderAccuracy();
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
  systems.forEach((s) => { s.band = s.bottom + BAND_TOP; });
  if (els.length !== R.measures.length) status(`注意: 楽譜の小節の数(${R.measures.length})と描画の小節の数(${els.length})が合いません`);
  return { systems, ms, ox, oy };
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

// ---- 帯の並び(どのタブでも 和音・調・終止・句 の順。今のタブで直すものは太く、ほかは薄く読むだけ)
// 返す値: {main: [{k, y(帯の頭からの位置), h, thick}], cmp: [...] (比べる推定の段。なければ空), height}
function bandRows() {
  const R = S.R, t = S.tab;
  const size = { harmony: { un: 12, ch: 17, key: 12, cad: 13, ph: 9 }, phrase: { ch: 10, key: 7, cad: 9, ph: 18 },
                 idyom: { ch: 11, key: 7, cad: 8, ph: 9 }, rhythm: { ch: 11, key: 7, cad: 8, ph: 9 },
                 methods: { ch: 14, key: 9, cad: 10, ph: 9 } }[t];
  const thick = (k) => (t === 'harmony' && k !== 'ph') || (t === 'phrase' && k === 'ph');
  const main = [], cmp = [];
  let y = 0;
  // 判定の単位の段(T55): 和声のタブで (b') が使えるときだけ、和音の段の上に
  const kinds = (t === 'harmony' && R && R.units && R.units.enabled ? ['un'] : []).concat(['ch', 'key', 'cad', 'ph']);
  for (const k of kinds) { main.push({ k, y, h: size[k], thick: thick(k) }); y += size[k]; }
  // IDyOM のタブ(T50): 帯の下に流れごとの IC の線の段
  const shown = t === 'idyom' ? idyomShown() : [];
  if (shown.length) {
    y += 3;
    const h = laneHeight(shown.length, y);
    for (const st of shown) { main.push({ k: 'ic:' + st, y, h, thick: true }); y += h; }
  }
  // リズムのタブ(T44): 拍節の強さ・IMA・シンコペーションの段
  const rl = t === 'rhythm' ? rhythmShown() : [];
  if (rl.length) {
    y += 3;
    const h = laneHeight(rl.length, y);
    for (const k of rl) { const hh = k === 'sync' ? Math.min(h, 16) : h; main.push({ k: 'rh:' + k, y, h: hh, thick: true }); y += hh; }
  }
  const cmpKinds = t === 'harmony' && R && R.compare_data ? ['ch', 'key', 'cad'] : t === 'phrase' && R && R.phrase.compare_data ? ['ph'] : [];
  if (cmpKinds.length) {
    y += GAP;
    for (const k of cmpKinds) { cmp.push({ k, y, h: size[k], thick: true }); y += size[k]; }
  }
  return { main, cmp, height: y };
}

const segAt = (segs, q) => { let i = -1; for (let k = 0; k < segs.length; k++) if (segs[k].q <= q + 1e-6) i = k; return Math.max(0, i); };
const cadsOf = (d) => d.segs.filter((s) => s.cadence).map((s) => [s.q, s.cadence]);
const phrasesOf = (pd) => (pd ? pd.phrases : []);
const scoreEnd = () => { const m = S.R.measures[S.R.measures.length - 1]; return m ? m.q + m.len : 0; };
// 位置 q を含む句の番号(0 から。最初の句の頭より前なら -1)
const phraseAt = (ph, q) => { let i = -1; for (let k = 0; k < ph.length; k++) if (ph[k] <= q + 1e-6) i = k; return i; };

// 比べる(和声): 調・ローマ数字が違う範囲(片方が推定しないものは比べない)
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
  const R = S.R;
  if (S.tab === 'harmony' && R.compare_data) {
    const segs = R.data.segs, total = segs.length ? segs[segs.length - 1].end - segs[0].q : 0;
    const r = diffRanges();
    const len = (k) => r.filter((x) => x[k]).reduce((s, x) => s + x.q1 - x.q0, 0);
    const pct = (x) => total ? Math.round(100 * x / total) + '%' : '-';
    const miss = (k) => R.data.missing.includes(k) || R.compare_data.missing.includes(k);
    const parts = [miss('調・和声') ? '調・和声: 片方が推定しない' : `違う所(長さの割合): 調 ${pct(len('key'))}・ローマ数字 ${pct(len('roman'))}`];
    if (!miss('終止')) {
      const A = cadsOf(R.data), B = cadsOf(R.compare_data);
      const same = A.filter(([q, k]) => B.some(([p, j]) => near(p, q) && j === k)).length;
      parts.push(`終止 同じ ${same}(${A.length} と ${B.length})`);
    }
    return '比べる(和声): ' + parts.join(' / ');
  }
  if (S.tab === 'phrase' && R.phrase.compare_data && R.phrase.data) {
    const A = R.phrase.data.phrases, B = R.phrase.compare_data.phrases;
    const same = A.filter((q) => B.some((p) => near(p, q))).length;
    return `比べる(句): 句の頭 同じ ${same}(${A.length} と ${B.length})`;
  }
  return '';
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
  cursorEl = null;
  const R = S.R;
  if (!R || !S.geo || S.svgKey !== S.score) { $('diff-summary').textContent = ''; return; }
  const rows = bandRows();
  S.geo.systems.forEach((s) => { s.bandBottom = s.band + rows.height; });
  const frag = document.createDocumentFragment();
  const rowOf = (lane, k) => lane.find((r) => r.k === k);
  // 比べる(和声): 違う範囲を和音・調の段に赤い背景
  if (S.tab === 'harmony' && R.compare_data) {
    const m0 = rowOf(rows.main, 'ch'), c0 = rowOf(rows.cmp, 'ch');
    const hh = m0.h + rowOf(rows.main, 'key').h;
    for (const r of diffRanges()) {
      for (const p of spans(r.q0, r.q1)) {
        const s = S.geo.systems[p.sys];
        frag.appendChild(div('dif', p.x0, s.band + m0.y - 1, p.x1 - p.x0, hh + 1));
        frag.appendChild(div('dif', p.x0, s.band + c0.y - 1, p.x1 - p.x0, hh + 1));
      }
    }
  }
  const pmain = R.phrase.data, pcmp = R.phrase.compare_data;
  harmonyRows(frag, R.data, rows.main, 'main', S.tab === 'harmony' ? R.compare_data : null);
  phraseRow(frag, pmain, rowOf(rows.main, 'ph'), 'main', S.tab === 'phrase' ? pcmp : null);
  if (rows.cmp.length && S.tab === 'harmony') harmonyRows(frag, R.compare_data, rows.cmp, 'cmp', R.data);
  if (rows.cmp.length && S.tab === 'phrase') phraseRow(frag, pcmp, rowOf(rows.cmp, 'ph'), 'cmp', pmain);
  unitsRow(frag, rowOf(rows.main, 'un'));
  idyomLanes(frag, rows);
  rhythmLanes(frag, rows);
  // 選んだ範囲(判定の単位を変える範囲。和声のタブ)
  const rg = S.tab === 'harmony' && R.units && R.units.enabled ? rangeSel() : null;
  if (rg) {
    for (const p of spans(rg.q0, rg.q1)) {
      const s = S.geo.systems[p.sys];
      frag.appendChild(div('rng', p.x0 - 1, s.band - 2, p.x1 - p.x0 + 2, (rows.cmp.length ? rows.cmp[0].y - GAP : rows.height) + 4));
    }
  }
  // 段の左の名前
  const NAME = { un: '単位', ch: '和音', key: '調', cad: '終止', ph: '句' };
  for (const s of S.geo.systems) {
    for (const r of rows.main) if (r.h >= 9) frag.appendChild(div('rowlbl' + (r.thick ? '' : ' thin'), 0, s.band + r.y + (r.h - 9) / 2, s.left - 6, 9, NAME[r.k] || RH_SHORT[r.k] || STREAM_SHORT[r.k.slice(3)] || ''));
    if (rows.cmp.length) {
      const r = rows.cmp[0];
      frag.appendChild(div('rowlbl', 0, s.band + r.y + (r.h - 9) / 2, s.left - 6, 9, '比べる'));
      frag.appendChild(div('lane2', s.left, s.band + r.y - GAP / 2, s.right - s.left, 0));
    }
  }
  ov.appendChild(frag);
  drawMelody();
  applyNoteColors();
  drawCursor();
  $('diff-summary').textContent = diffSummary();
}

// 和音・調・終止の段(lane の行のうち ch・key・cad)。other があれば、相手にない終止を赤くする
function harmonyRows(frag, d, lane, which, other) {
  const sy = S.geo.systems;
  const row = (k) => lane.find((r) => r.k === k);
  const rc = row('ch'), rk = row('key'), rd = row('cad');
  const ro = RO_TABS.includes(S.tab);   // IDyOM・リズム・手法のタブ: 読むだけ(押すと和声のタブへ)
  const harmMissing = d.missing.includes('調・和声');
  const oc = other && !other.missing.includes('終止') ? cadsOf(other) : null;
  let lastKey = null;
  const seenSys = new Set();
  d.segs.forEach((s, i) => {
    for (const p of spans(s.q, s.end)) {
      const w = p.x1 - p.x0, base = sy[p.sys].band;
      if (rk) {
        const firstInSys = !seenSys.has(p.sys);
        const change = s.key !== lastKey;
        const cls = harmMissing ? 'k none' : 'k ' + (!s.key ? 'none' : /^[a-g]/.test(s.key) ? 'minor' : 'major') + (change ? ' change' : '');
        const kd = div(cls + (rk.thick ? '' : ' thin') + (rk.h < 10 ? ' small' : ''), p.x0, base + rk.y, w, rk.h,
                       !harmMissing && rk.h >= 7 && (change || firstInSys) ? (s.key || '?') : '');
        frag.appendChild(kd);
      }
      seenSys.add(p.sys);
      if (rc) {
        const sel = which === 'main' ? S.sel === i : S.selCmp === i;
        const cls = harmMissing ? 'c fn-' : `c fn-${s.function || ''}${sel && S.tab === 'harmony' ? ' sel' : ''}`;
        const txt = !harmMissing && w > 12 && rc.h >= 10 ? s.roman : '';
        const c = div(cls + (rc.thick ? '' : (ro ? ' ro' : ' thin')) + (rc.h < 14 ? ' small' : ''), p.x0, base + rc.y, w, rc.h, txt);
        if (harmMissing) c.style.borderLeft = '0';
        c.style.lineHeight = rc.h + 'px';
        c.title = `${s.bar} 小節 ${+s.beat.toFixed(2)} 拍: ${s.key} ${s.roman} ${s.function}${s.cadence ? ' ' + s.cadence : ''}`;
        if (rc.thick) c.onclick = (e) => {
          e.stopPropagation();
          if (e.shiftKey && which === 'main') { extendRange(bandQ(p.sys, e) ?? s.q); return; }   // 判定の単位を変える範囲を広げる(T55)
          selectSeg(which, i, false, bandQ(p.sys, e));
        };
        else if (ro) c.onclick = (e) => { e.stopPropagation(); jumpTo('harmony', bandQ(p.sys, e) ?? s.q); };
        frag.appendChild(c);
      }
    }
    lastKey = s.key;
    if (s.cadence && rd && !d.missing.includes('終止')) {
      const p = qx(s.q), only = oc && !oc.some(([q, kk]) => near(q, s.q) && kk === s.cadence);
      const el = div('cad cadrow' + (only ? ' only' : '') + (rd.thick ? '' : ' thin') + (rd.h < 12 ? ' small' : ''), 0, sy[p.sys].band + rd.y, null, null, s.cadence);
      el.style.left = p.x + 'px'; el.style.transform = 'translateX(-100%)';
      frag.appendChild(el);
    }
  });
}

// 判定の単位の段(T55): 区間ごとに単位・まとめ方を出す(色を交互に。区間の頭に境目の線)。押すとその区間を選ぶ
function unitsRow(frag, r) {
  if (!r) return;
  const U = S.R.units, sy = S.geo.systems, rg = rangeSel();
  U.spec.forEach((it, i) => {
    let first = true;
    const sel = rg && near(rg.q0, it.q) && near(rg.q1, it.end);
    for (const p of spans(it.q, it.end)) {
      const el = div(`un ${i % 2 ? 'b' : 'a'}${sel ? ' sel' : ''}`, p.x0, sy[p.sys].band + r.y, p.x1 - p.x0, r.h,
                     (first || p.x1 - p.x0 > 60) ? unitText(it) : '');
      el.title = `${it.bar}〜${it.last} 小節: ${unitText(it, true)}(押すとこの区間を選ぶ)`;
      el.onclick = (e) => { e.stopPropagation(); S.range = { a: it.mi, b: nextMi(it) }; S.anchor = it.mi; drawOverlay(); renderUnits(); };
      frag.appendChild(el);
      first = false;
    }
  });
}

// 句の段: 句ごとの範囲(色を交互に)と、句の頭({ と番号)。太いとき(句のタブ)は句の頭の線を段の上から引く。
// other があれば、相手にない句の頭を赤くする
function phraseRow(frag, pd, r, which, other) {
  if (!r || !pd) return;
  const sy = S.geo.systems, ph = pd.phrases, end = scoreEnd();
  const ro = RO_TABS.includes(S.tab);
  const selI = S.posQ !== null ? phraseAt(ph, S.posQ) : -1;
  const thin = r.thick ? '' : (ro ? ' ro' : ' thin');
  const click = (p) => (e) => {
    e.stopPropagation();
    const q = bandQ(p.sys, e);
    if (ro) jumpTo('phrase', q);
    else if (q !== null) pickPhrasePos(q);
  };
  // 最初の句の頭より前(弱起などで句の外)
  if (ph.length && ph[0] > 1e-6) {
    for (const p of spans(0, ph[0])) {
      const el = div('phs lead' + thin, p.x0, sy[p.sys].band + r.y, p.x1 - p.x0, r.h);
      if (r.thick || ro) el.onclick = click(p);
      frag.appendChild(el);
    }
  }
  ph.forEach((a, i) => {
    const b = i + 1 < ph.length ? ph[i + 1] : end;
    const only = other && !other.phrases.some((x) => near(x, a));
    let first = true;
    for (const p of spans(a, b)) {
      const el = div(`phs ${i % 2 ? 'b' : 'a'}${only && first ? ' only' : ''}${which === 'main' && i === selI && S.tab === 'phrase' ? ' sel' : ''}${thin}${r.h < 12 ? ' small' : ''}`,
                     p.x0, sy[p.sys].band + r.y, p.x1 - p.x0, r.h, first && r.h >= 7 ? `{${i + 1}` : '');
      el.style.lineHeight = r.h + 'px';
      el.title = `句 ${i + 1}: ${posText(a)} から ${+(b - a).toFixed(2)} 拍`;
      if (r.thick || ro) el.onclick = click(p);
      frag.appendChild(el);
      first = false;
    }
    const p = qx(a), s = sy[p.sys];
    const top = r.thick && which === 'main' ? s.top - 6 : s.band + r.y;
    const moving = S.moving !== null && near(S.moving, a) && which === 'main';
    frag.appendChild(div('ph' + (only ? ' only' : '') + (moving ? ' moving' : '') + (r.thick ? '' : ' thin'), p.x - 1, top, null, s.band + r.y + r.h - top));
  });
}

// 旋律の線(句のタブだけ): 旋律の音の符頭に丸を付け、段ごとに線で結ぶ
function drawMelody() {
  const old = $('melody');
  if (old) old.remove();
  if (S.tab !== 'phrase' || !$('show-melody').checked || !S.R || !S.R.melody || !S.geo) return;
  const sheet = $('sheet'), sr = sheet.getBoundingClientRect(), ox = -sr.left + sheet.scrollLeft, oy = -sr.top + sheet.scrollTop;
  const svgNS = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(svgNS, 'svg');
  svg.id = 'melody';
  svg.setAttribute('width', sheet.scrollWidth); svg.setAttribute('height', sheet.scrollHeight);
  let line = [], lastSys = -1;
  const flush = () => {
    if (line.length > 1) {
      const pl = document.createElementNS(svgNS, 'polyline');
      pl.setAttribute('points', line.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(' '));
      svg.appendChild(pl);
    }
    line = [];
  };
  for (const [q, , , ids] of S.R.melody) {
    const el = ids.map((id) => document.getElementById('n-' + id)).find((x) => x);
    if (!el) continue;
    const h = (el.querySelector('.notehead') || el).getBoundingClientRect();
    const x = (h.left + h.right) / 2 + ox, y = (h.top + h.bottom) / 2 + oy, sys = measureOf(q) >= 0 ? S.geo.ms[measureOf(q)].sys : -1;
    if (sys !== lastSys) flush();
    lastSys = sys;
    line.push([x, y]);
    const c = document.createElementNS(svgNS, 'circle');
    c.setAttribute('cx', x.toFixed(1)); c.setAttribute('cy', y.toFixed(1)); c.setAttribute('r', Math.max(4, (h.width || 8) * 0.75).toFixed(1));
    svg.appendChild(c);
  }
  flush();
  $('overlay').appendChild(svg);
}

// ---- 選ぶ
// q: 和音の中の選んだ位置(帯をクリックした所。省くと和音の頭)。区切るときはこの位置で区切る
function selectSeg(which, i, scroll = false, q = null) {
  const R = S.R, d = which === 'main' ? R.data : R.compare_data;
  const s = d.segs[i];
  if (!s) return;
  S.posQ = q !== null && q > s.q - 1e-6 && q < s.end - 1e-6 ? q : s.q;
  S.sel = which === 'main' ? i : segAt(R.data.segs, S.posQ);
  S.range = null; S.anchor = measureOfQ(S.posQ);
  S.selCmp = R.compare_data ? (which === 'cmp' ? i : segAt(R.compare_data.segs, S.posQ)) : -1;
  drawOverlay();
  renderSelInfo();
  if (scroll) reveal(s.q);
}

// 位置 q を選ぶ(句のタブ・楽譜のクリック)。句の頭を動かしている途中なら、そこへ動かす
function selectPos(q, scroll = false) {
  const R = S.R;
  S.posQ = q;
  S.sel = segAt(R.data.segs, q);
  S.range = null; S.anchor = measureOfQ(q);
  S.selCmp = R.compare_data ? segAt(R.compare_data.segs, q) : -1;
  drawOverlay();
  renderSide(false);
  if (scroll) reveal(q);
}
function pickPhrasePos(q) {
  if (S.moving !== null) { const from = S.moving; S.moving = null; movePhrase(from, q); return; }
  selectPos(q);
}

// IDyOM のタブで帯を押したとき: そのタブに移って、その位置を選ぶ
function jumpTo(tab, q) {
  setTab(tab);
  if (q !== null && q !== undefined) selectPos(q, true);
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

// 楽譜をクリック: その小節の中で最も近い音の始まりを選ぶ(和音・句も選ぶ)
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
  if (S.tab === 'phrase') pickPhrasePos(best[0]);
  else if (S.tab === 'harmony' && e.shiftKey) extendRange(best[0]);
  else selectPos(best[0]);
});

// ---- 右の欄
const posText = (q) => { const m = S.R.measures[measureOfQ(q)]; return m ? `${m.n} 小節 ${+(q - m.q + 1).toFixed(2)} 拍` : ''; };
// 小節の添字(描画がなくても求められるように R.measures から)
function measureOfQ(q) { const ms = S.R.measures; let i = 0; while (i + 1 < ms.length && ms[i + 1].q <= q + 1e-9) i++; return i; }

function renderSide(lists = true) {
  if (!S.R) return;
  renderSelInfo();
  renderPhraseInfo();
  if (S.tab === 'idyom') renderIdyom();
  if (S.tab === 'rhythm') renderRhythmSel();
  if (!lists) { markPhraseList(); return; }
  renderCadenceList();
  renderPhraseList();
}

function renderCadenceList() {
  const R = S.R, d = R.data;
  const cads = d.segs.map((s, i) => [s, i]).filter(([s]) => s.cadence);
  $('cad-count').textContent = d.missing.includes('終止') ? '(この推定は終止を推定しない)' : `${cads.length} 個`;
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
  if (!d.missing.includes('終止') && !R.compare_data.missing.includes('終止')) {
    const A = cadsOf(d), B = cadsOf(R.compare_data);
    for (const [q, k] of A) if (!B.some(([p, j]) => near(p, q) && j === k)) items.push({ q, html: `${posText(q)} 終止 <span class="red">${k}</span> は表示だけ` });
    for (const [q, k] of B) if (!A.some(([p, j]) => near(p, q) && j === k)) items.push({ q, html: `${posText(q)} 終止 <span class="red">${k}</span> は比べる方だけ` });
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

// 句の一覧: 番号・頭の位置・長さ(拍と小節)・終わりの終止(句の中で最後の終止。次の句の頭に到着する終止も含める)
function phraseItems(pd) {
  const R = S.R, ph = pd ? pd.phrases : [], end = scoreEnd();
  const cads = R.data.missing.includes('終止') ? [] : cadsOf(R.data);
  return ph.map((a, i) => {
    const b = i + 1 < ph.length ? ph[i + 1] : end;
    const inside = cads.filter(([q]) => q > a + 1e-6 && q <= b + 1e-6);
    const last = inside.length ? inside[inside.length - 1] : null;
    const bars = measureOfQ(Math.max(a, b - 1e-6)) - measureOfQ(a) + 1;
    return { i, a, b, beats: b - a, bars, cad: last ? last[1] : '', cadAtNext: last ? near(last[0], b) : false };
  });
}
function renderPhraseList() {
  const R = S.R, pd = R.phrase.data;
  const items = phraseItems(pd);
  $('ph-count').textContent = pd ? `${items.length} 個` + (pd.phrase_source === 'auto' && R.phrase.source !== 'auto' ? '(句は自動で補った)' : '') : '(句を推定する推定がありません)';
  $('ph-list').innerHTML = '';
  for (const it of items) {
    const li = document.createElement('li');
    li.innerHTML = `{${it.i + 1}  ${esc(posText(it.a))}  ${+it.beats.toFixed(2)} 拍(${it.bars} 小節)  ` +
      (it.cad ? `終わりの終止 <b>${esc(it.cad)}</b>${it.cadAtNext ? '(次の句の頭)' : ''}` : '<span class="muted">終止なし</span>');
    li.dataset.q = it.a;
    li.onclick = () => selectPos(it.a, true);
    $('ph-list').appendChild(li);
  }
  markPhraseList();
  const on = !!(R.phrase.compare_data && pd);
  $('pdiff-head').hidden = $('pdiff-list').hidden = !on;
  $('pdiff-list').innerHTML = '';
  if (!on) return;
  const A = pd.phrases, B = R.phrase.compare_data.phrases, out = [];
  for (const q of A) if (!B.some((p) => near(p, q))) out.push({ q, html: `${posText(q)} 句の頭 <span class="red">{</span> は表示だけ` });
  for (const q of B) if (!A.some((p) => near(p, q))) out.push({ q, html: `${posText(q)} 句の頭 <span class="red">{</span> は比べる方だけ` });
  out.sort((a, b) => a.q - b.q);
  $('pdiff-head').textContent = `違う所 ${out.length} か所`;
  for (const it of out) {
    const li = document.createElement('li');
    li.innerHTML = it.html;
    li.onclick = () => selectPos(it.q, true);
    $('pdiff-list').appendChild(li);
  }
}
function markPhraseList() {
  const pd = S.R && S.R.phrase.data, i = pd && S.posQ !== null ? phraseAt(pd.phrases, S.posQ) : -1;
  [...$('ph-list').children].forEach((li, k) => li.classList.toggle('active', k === i));
}

function renderSelInfo() {
  const R = S.R;
  renderEdit();
  renderUnits();
  if (!R || S.sel < 0) { $('sel-info').textContent = '和音の帯か楽譜をクリックすると選べます。'; return; }
  const s = R.data.segs[S.sel], c = R.compare_data && S.selCmp >= 0 ? R.compare_data.segs[S.selCmp] : null;
  const row = (name, a, b) => `<tr><th>${name}</th><td>${esc(a || '-')}</td>${c ? `<td class="${a !== b ? 'red' : ''}">${esc(b || '-')}</td>` : ''}</tr>`;
  const pos = S.posQ !== null ? S.posQ : s.q;
  const pd = R.phrase.data, pi = pd ? phraseAt(pd.phrases, pos) : -1;
  $('sel-info').innerHTML = `<table>${c ? '<tr><th></th><td class="muted">表示</td><td class="muted">比べる</td></tr>' : ''}` +
    `<tr><th>位置</th><td colspan="2">${esc(posText(pos))}(和音は ${esc(s.bar)} 小節 ${+s.beat.toFixed(2)} 拍から ${+(s.end - s.q).toFixed(2)} 拍)</td></tr>` +
    row('調', s.key, c && c.key) + row('ローマ数字', s.roman, c && c.roman) + row('機能', s.function, c && c.function) +
    row('終止', s.cadence, c && c.cadence) +
    `<tr><th>句</th><td colspan="2" class="muted">${pi >= 0 ? `{${pi + 1}(句のタブの推定)` : '-'}</td></tr></table>`;
}

function renderPhraseInfo() {
  const R = S.R;
  renderPhraseEdit();
  const pd = R && R.phrase.data;
  if (!R || !pd || S.posQ === null) { $('psel-info').textContent = '句の帯か楽譜をクリックすると選べます。'; return; }
  const items = phraseItems(pd), i = phraseAt(pd.phrases, S.posQ);
  const head = `<tr><th>位置</th><td>${esc(posText(S.posQ))}${pd.phrases.some((p) => near(p, S.posQ)) ? '(句の頭)' : ''}</td></tr>`;
  if (i < 0) { $('psel-info').innerHTML = `<table>${head}<tr><th>句</th><td class="muted">最初の句の頭より前</td></tr></table>`; return; }
  const it = items[i];
  const cmp = R.phrase.compare_data;
  const ci = cmp ? phraseAt(cmp.phrases, S.posQ) : -1;
  $('psel-info').innerHTML = `<table>${head}<tr><th>句</th><td>{${i + 1}: ${esc(posText(it.a))} から ${+it.beats.toFixed(2)} 拍(${it.bars} 小節)</td></tr>` +
    `<tr><th>終わりの終止</th><td>${it.cad ? esc(it.cad) + '(和声のタブの推定)' : '<span class="muted">なし</span>'}</td></tr>` +
    (cmp ? `<tr><th>比べる</th><td>${ci >= 0 ? `{${ci + 1}: ${esc(posText(cmp.phrases[ci]))} から` : '最初の句の頭より前'}</td></tr>` : '') + '</table>';
}

// ---- 直す(T41・T56)
// 和声のタブ: 選んだ和音の調・ローマ数字・機能・終止を直す、区切りを足す・消す。句のタブ: 句の頭を置く・消す・動かす。
// 直すたびに、表示している和声の推定の和音の行(segs の q・key・roman・function・cadence)と、表示している句の推定の句の頭を送り、
// サーバーが楽譜ごとの分析の TSV に人が直したファイルとして書く(POST /api/analysis)。人の修正がない楽譜では、表示している推定を元に作る。
// 取り消し・やり直しは画面を開いている間だけで、全体で 1 本(前の和音の行と句の頭を送り直す。項目にどのタブの修正かを持つ)
const rowOf = (s) => ({ q: s.q, key: s.key, roman: s.roman, function: s.function, cadence: s.cadence });
const curState = () => ({ rows: S.R.data.segs.map(rowOf), phrases: [...phrasesOf(S.R.phrase.data)] });

function clearHistory() { S.undo = []; S.redo = []; renderHistory(); }
function renderHistory() {
  const u = S.undo[S.undo.length - 1], r = S.redo[S.redo.length - 1];
  $('btn-undo').disabled = !u || S.busy;
  $('btn-redo').disabled = !r || S.busy;
  $('btn-undo').title = u ? `取り消す: 〔${TAB_JA[u.tab]}〕${u.what}(⌘Z)` : '修正を取り消す(⌘Z)';
  $('btn-redo').title = r ? `やり直す: 〔${TAB_JA[r.tab]}〕${r.what}(⌘⇧Z)` : '取り消した修正をやり直す(⌘⇧Z)';
}

function editNote() {
  const R = S.R;
  const src = R.sources.find((x) => x.id === R.source) || {}, psrc = R.sources.find((x) => x.id === R.phrase.source) || {};
  const file = R.sources.find((x) => x.id === 'file');
  if (R.source === 'file' && R.phrase.source === 'file' && src.kind === 'edited') return `人の修正を直します(書くたびに前のものを .bak に残します): ${R.shared_path}`;
  const what = R.source === R.phrase.source ? `「${src.label}」` : `和声は「${src.label}」、句は「${psrc.label}」`;
  return `直すと${what}を元に人の修正を作り、${R.shared_path} に書きます` + (file && (R.source !== 'file' || R.phrase.source !== 'file') ? '(今ある TSV は確かめてから置き換え、.bak に残します)' : '');
}

function renderEdit() {
  const R = S.R, s = R && S.sel >= 0 ? R.data.segs[S.sel] : null;
  const noHarm = !!R && R.data.missing.includes('調・和声');
  const can = !!s && !noHarm && !S.busy;
  for (const id of ['ed-key', 'ed-roman', 'ed-function', 'ed-cadence']) $(id).disabled = !can;
  $('ed-key').classList.remove('bad'); $('ed-roman').classList.remove('bad');
  $('edit-msg').textContent = '';
  renderHistory();
  if (!R) { $('edit-note').textContent = ''; return; }
  $('edit-note').textContent = noHarm ? 'この推定は調・和声を推定しないので、修正の元にできません。' : editNote();
  if (!s) {
    for (const id of ['ed-key', 'ed-roman']) $(id).value = '';
    $('ed-function').value = ''; $('ed-cadence').value = '';
    $('ed-pos').textContent = '和音を選ぶと直せます';
    $('ed-split').disabled = $('ed-merge').disabled = true;
    return;
  }
  $('ed-pos').textContent = `${s.bar} 小節 ${+s.beat.toFixed(2)} 拍から`;
  $('ed-key').value = s.key; $('ed-roman').value = s.roman; $('ed-function').value = s.function;
  $('ed-cadence').value = s.cadence;
  const inside = S.posQ !== null && S.posQ > s.q + 1e-6 && S.posQ < s.end - 1e-6;
  $('ed-split').disabled = !can || !inside;
  $('ed-split').title = inside ? `${posText(S.posQ)}で区切る` : '帯か楽譜の、この和音の途中をクリックしてから';
  $('ed-merge').disabled = !can || S.sel === 0;
}

function renderPhraseEdit() {
  const R = S.R, pd = R && R.phrase.data;
  const noHarm = !!R && R.data.missing.includes('調・和声');
  const can = !!pd && !noHarm && !S.busy;
  const pos = S.posQ, isHead = pd && pos !== null && pd.phrases.some((p) => near(p, pos));
  const i = pd && pos !== null ? phraseAt(pd.phrases, pos) : -1;
  $('ped-add').disabled = !can || pos === null || isHead;
  $('ped-del').disabled = !can || i < 0;
  $('ped-move').disabled = !can || i < 0;
  $('ped-add').title = pos !== null ? `${posText(pos)}から句を始める(和音は分かれない)` : '帯か楽譜をクリックして位置を選んでから';
  $('ped-del').title = i >= 0 ? `句 {${i + 1}(${posText(pd.phrases[i])})の頭を消して、前の句とつなぐ` : '句を選んでから';
  $('ped-move').textContent = S.moving !== null ? '動かす先をクリック…(Esc でやめる)' : '句の頭を動かす…';
  $('ped-move').title = i >= 0 ? `句 {${i + 1}(${posText(pd.phrases[i])})の頭を、次にクリックした位置へ動かす` : '句を選んでから';
  $('ped-pos').textContent = pos !== null ? posText(pos) : '位置を選ぶと直せます';
  $('pedit-msg').textContent = '';
  if (!R) { $('pedit-note').textContent = ''; return; }
  $('pedit-note').textContent = noHarm ? '和声のタブの「表示」が調・和声を推定しないので、直せません(和声のタブで表示を変えてください)。' :
    !pd ? '句を推定する推定がありません。' : editNote();
}

// 直して送る。fn(state) が {rows, phrases} を書き換える(false を返せば何もしない)。送れたら true
async function edit(fn, what, tab) {
  const R = S.R;
  if (!R || S.busy) return false;
  const before = curState(), st = curState();
  if (fn(st) === false) return false;
  const q = S.posQ;
  const ok = await send(st, R.source, R.phrase.source);
  if (ok) {
    S.undo.push({ ...before, tab, what: what + (q !== null ? `(${posText(q)})` : ''), q }); S.redo = []; renderHistory();
    status(`直しました(〔${TAB_JA[tab]}〕${what})。${S.R.shared_path} に書きました。`);
  }
  return ok;
}

function post(body) {
  return fetch('/api/analysis', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
}

// 和音の行と句の頭を送る。source・psource は元にした推定。比べる推定がなく、ほかの推定を元に直し始めたときは、その推定と比べる
async function send(st, source, psource) {
  const R = S.R, score = S.score;
  const body = { score, rows: st.rows, phrases: st.phrases, source, psource,
                 compare: R.compare || (source !== 'file' ? source : ''),
                 pcompare: R.phrase.compare || (psource !== 'file' ? psource : ''), base_mtime: R.file_mtime };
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
    renderEdit(); renderPhraseEdit();
    $(S.tab === 'phrase' ? 'pedit-msg' : 'edit-msg').textContent = e.message;
    status('直せませんでした: ' + e.message);
    return false;
  } finally {
    S.busy = false; renderHistory();
  }
}

async function editField(field, value) {
  const i = S.sel;
  const ok = await edit((st) => {
    const r = st.rows[i];
    if (!r || r[field] === value) return false;
    r[field] = value;
    if (field === 'roman' || field === 'key') r.function = '';   // 機能は和音と調から決め直す
  }, { key: '調', roman: '和音', function: '機能', cadence: '終止' }[field] + 'を直した', 'harmony');
  if (!ok && (field === 'key' || field === 'roman') && $('edit-msg').textContent) {   // 読めない値: 入れた値を残して印を付ける
    $('ed-' + field).value = value; $('ed-' + field).classList.add('bad'); $('ed-' + field).focus();
  }
}
function split() {
  const i = S.sel, q = S.posQ;
  edit((st) => {
    const r = st.rows[i];
    if (!r || q === null || q <= r.q + 1e-6 || (st.rows[i + 1] && q >= st.rows[i + 1].q - 1e-6)) return false;
    st.rows.splice(i + 1, 0, { ...r, q, cadence: '' });
  }, '区切りを足した', 'harmony');
}
function merge() {
  const i = S.sel;
  if (i <= 0) return;
  const prevQ = S.R.data.segs[i - 1].q;
  edit((st) => { st.rows.splice(i, 1); S.posQ = prevQ; }, '区切りを消した', 'harmony');
}
// 句の頭(和音は変えない)
function addPhrase() {
  const q = S.posQ;
  if (q === null) return;
  edit((st) => {
    if (st.phrases.some((p) => near(p, q))) return false;
    st.phrases.push(q); st.phrases.sort((a, b) => a - b);
  }, '句の頭を置いた', 'phrase');
}
function delPhrase() {
  const pd = S.R.phrase.data, i = pd && S.posQ !== null ? phraseAt(pd.phrases, S.posQ) : -1;
  if (i < 0) return;
  const a = pd.phrases[i];
  S.posQ = a;
  edit((st) => { st.phrases = st.phrases.filter((p) => !near(p, a)); }, '句の頭を消した', 'phrase');
}
function startMove() {
  if (S.moving !== null) { S.moving = null; drawOverlay(); renderPhraseEdit(); status('句の頭を動かすのをやめました。'); return; }
  const pd = S.R.phrase.data, i = pd && S.posQ !== null ? phraseAt(pd.phrases, S.posQ) : -1;
  if (i < 0) return;
  S.moving = pd.phrases[i];
  drawOverlay(); renderPhraseEdit();
  status(`句 {${i + 1}(${posText(S.moving)})の頭を動かします。動かす先を帯か楽譜でクリックしてください(Esc でやめる)。`);
}
function movePhrase(from, to) {
  if (to === null || near(from, to)) { drawOverlay(); renderPhraseEdit(); return; }
  S.posQ = to;
  edit((st) => {
    if (st.phrases.some((p) => near(p, to))) return false;
    st.phrases = st.phrases.filter((p) => !near(p, from)).concat([to]).sort((a, b) => a - b);
  }, `句の頭を動かした(${posText(from)} から)`, 'phrase').then((ok) => { if (!ok) { status('動かせませんでした(動かす先にすでに句の頭があります)。'); drawOverlay(); renderPhraseEdit(); } });
}

// ---- 判定の単位(T55)
// 指定は区間の並び(R.units.spec: [{mi, q, end, bar, last, unit, how}])。区間の頭は小節の頭。変えるとサーバーが楽譜ごとの units.tsv に書き、
// 分析の TSV が (b') を元にしていれば、変わった範囲だけ判定し直す(人が直した和音は残す)
const UNIT_JA = { measure: '小節', half: '半小節', beat: '拍', slice: '切り口' };
const unitText = (it, long = false) => UNIT_JA[it.unit] + (it.unit === 'slice' ? '' : (long ? '・まとめ方 ' : '・') + it.how);
const nextMi = (it) => { const sp = S.R.units.spec, k = sp.indexOf(it); return k + 1 < sp.length ? sp[k + 1].mi : S.R.measures.length; };
const mq = (mi) => (mi < S.R.measures.length ? S.R.measures[mi].q : scoreEnd());
// 選んだ範囲 {a, b(小節の添字、b は含まない), q0, q1}: Shift+クリックで広げた範囲か、選んだ和音の小節。なければ null
function rangeSel() {
  const R = S.R;
  if (!R) return null;
  let a, b;
  if (S.range) ({ a, b } = S.range);
  else if (S.sel >= 0 && R.data.segs[S.sel]) {
    const s = R.data.segs[S.sel];
    a = measureOfQ(s.q); b = measureOfQ(Math.max(s.q, s.end - 1e-6)) + 1;
  } else return null;
  return { a, b, q0: mq(a), q1: mq(b) };
}
function extendRange(q) {
  if (!S.R || q === null || q === undefined) return;
  const mi = measureOfQ(q);
  const anchor = S.anchor !== null ? S.anchor : (S.sel >= 0 ? measureOfQ(S.R.data.segs[S.sel].q) : mi);
  S.range = { a: Math.min(anchor, mi), b: Math.max(anchor, mi) + 1 };
  S.unitTouched = false;
  drawOverlay();
  renderUnits();
  const rg = rangeSel();
  status(`判定の単位を変える範囲: ${S.R.measures[rg.a].n}〜${S.R.measures[rg.b - 1].n} 小節(Shift+クリックで広げる)`);
}

function renderUnits() {
  const R = S.R, U = R && R.units;
  if (!U) return;
  const on = U.enabled && !S.busy;
  $('un-head').textContent = U.enabled ? `(b') ha_direct・${U.spec.length} 区間` : '';
  const opts = (xs, ja) => xs.map((x) => `<option value="${x}">${esc(ja[x] ? `${ja[x]}(${x})` : x)}</option>`).join('');
  if (!$('un-unit').options.length) {
    $('un-unit').innerHTML = opts(U.units, U.unit_ja);
    $('un-how').innerHTML = opts(U.hows, U.how_ja);
  }
  const rg = rangeSel();
  // 選びの初期値: 選んだ範囲の頭の区間の指定(選びを変えた後は、範囲を選び直すまで残す)
  if (!S.unitTouched) {
    const at = rg ? U.spec.filter((r) => r.mi <= rg.a).pop() : U.spec[0];
    if (at) { $('un-unit').value = at.unit; $('un-how').value = at.how; }
  }
  $('un-unit').disabled = !on; $('un-how').disabled = !on || $('un-unit').value === 'slice';
  $('un-all').disabled = !on;
  $('un-range').disabled = !on || !rg;
  $('un-rtext').textContent = !U.enabled ? '' : rg ? `選んだ範囲: ${R.measures[rg.a].n}〜${R.measures[rg.b - 1].n} 小節(Shift+クリックで広げる)`
    : '範囲: 和音をクリックするとその小節、Shift+クリックで広げる';
  $('un-list').innerHTML = '';
  for (const it of U.spec) {
    const li = document.createElement('li');
    li.textContent = `${it.bar}〜${it.last} 小節: ${unitText(it, true)}`;
    li.classList.toggle('active', !!rg && rg.a >= it.mi && rg.a < nextMi(it));
    li.onclick = () => { S.range = { a: it.mi, b: nextMi(it) }; S.anchor = it.mi; S.unitTouched = false; drawOverlay(); renderUnits(); reveal(it.q); };
    $('un-list').appendChild(li);
  }
  $('un-msg').textContent = U.model_error || U.read_error || '';
  const showHa = U.enabled && R.source !== 'ha' && !(R.source === 'file' && U.follows);
  $('un-show').hidden = !showHa || !R.sources.some((x) => x.id === 'ha' && x.kind === 'ha');
  let note = '';
  if (U.enabled) {
    note = R.source === 'ha' ? "和声の表示((b') ha_direct)をこの指定で判定し直します。"
      : R.source === 'file' && U.follows ? "分析の TSV は (b') ha_direct を元に直したものなので、指定を変えた範囲の自動の和音だけ判定し直します(人が直した和音は残す)。"
      : "今の和声の表示は (b') ha_direct ではありません。指定は推定「(b') ha_direct」に使います(分析の TSV は変えません)。";
    note += ` 1 音の切り口: ${U.single_ja}。指定のファイル: ${U.path}${U.exists ? '' : '(まだない。全曲が小節・prob)'}`;
  }
  $('un-note').textContent = note;
}

// spec の小節 [a, b) を unit・how にする(サーバーの chord_units.apply_range と同じ。サーバーでも整える)
function specWithRange(spec, a, b, unit, how) {
  const n = S.R.measures.length;
  const at = (mi) => spec.filter((r) => r.mi <= mi).pop();
  const out = spec.filter((r) => r.mi < a || r.mi >= b).map((r) => ({ ...r }));
  out.push({ mi: a, unit, how });
  if (b < n && !out.some((r) => r.mi === b)) { const x = at(b); out.push({ mi: b, unit: x.unit, how: x.how }); }
  out.sort((x, y) => x.mi - y.mi);
  return out.filter((r, i) => i === 0 || r.unit !== out[i - 1].unit || r.how !== out[i - 1].how);
}
const specOf = (U) => U.spec.map((r) => ({ mi: r.mi, unit: r.unit, how: r.how }));
// 取り消しで分析の TSV の中身も戻せるのは、和声・句とも分析の TSV を表示していて、それが (b') を元にしているとき
const fileState = () => (S.R.units.follows && S.R.source === 'file' && S.R.phrase.source === 'file' ? curState() : null);

async function applyUnits(scope) {
  const R = S.R, U = R && R.units;
  if (!U || !U.enabled || S.busy) return;
  const unit = $('un-unit').value, how = unit === 'slice' ? 'prob' : $('un-how').value;
  const txt = unitText({ unit, how });
  let spec, what, q = null;
  if (scope === 'all') {
    spec = [{ mi: 0, unit, how }];
    what = `全曲の単位を${txt}にした`;
  } else {
    const rg = rangeSel();
    if (!rg) return;
    spec = specWithRange(specOf(U), rg.a, rg.b, unit, how);
    what = `${R.measures[rg.a].n}〜${R.measures[rg.b - 1].n} 小節の単位を${txt}にした`;
    q = rg.q0;
  }
  if (JSON.stringify(spec) === JSON.stringify(specOf(U))) { status('指定は変わりません。'); return; }
  const before = { kind: 'units', spec: specOf(U), state: fileState() };
  const range = S.range;
  const ok = await sendUnits(spec, null);
  if (ok) {
    S.undo.push({ ...before, tab: 'harmony', what, q, range }); S.redo = []; renderHistory();
    S.range = range;
    S.unitTouched = false;
    drawOverlay(); renderUnits();
    const ur = S.R.units_result || {};
    status(`〔和声〕${what}。` + (ur.file ? `分析の TSV の ${ur.regions.join('・')}を判定し直しました(人が直した和音 ${ur.kept} つは残しました)。`
      : S.R.source === 'ha' ? "(b') ha_direct の表示を判定し直しました。" : '分析の TSV は変えていません。'));
  }
}

// 単位の指定を送る。restore({rows, phrases})があれば、分析の TSV をその中身に戻す(取り消し・やり直し)
async function sendUnits(spec, restore) {
  const R = S.R, score = S.score;
  const body = { score, spec, restore, base_mtime: R.units.mtime, file_mtime: R.file_mtime,
                 source: R.source, compare: R.compare || '', psource: R.phrase.source || '', pcompare: R.phrase.compare || '' };
  S.busy = true; renderHistory(); renderUnits();
  try {
    let res = await fetch('/api/units', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    if (res.status === 409) {
      const info = await res.json();
      const ex = info.exists || {};
      const go = await askChoice(info.error, ex.path ? `${ex.path}(${new Date(ex.mtime * 1000).toLocaleString()} 更新)` : '', '書く(前のものは .bak に)');
      if (!go) {
        status('書きませんでした。読み直します。');
        if (score === S.score) await loadAnalysis().then(() => relayout()).catch(() => {});
        return false;
      }
      res = await fetch('/api/units', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ...body, overwrite: true }) });
    }
    const j = await res.json();
    if (!res.ok) throw new Error(j.error || res.statusText);
    if (score !== S.score) return false;
    S.busy = false;
    applyAnalysis(j);
    loadAccuracy();
    return true;
  } catch (e) {
    S.busy = false;
    renderUnits();
    $('un-msg').textContent = e.message;
    status('単位を変えられませんでした: ' + e.message);
    return false;
  } finally {
    S.busy = false; renderHistory(); renderUnits();
  }
}

async function undoRedo(redo) {
  const from = redo ? S.redo : S.undo, to = redo ? S.undo : S.redo;
  if (!from.length || S.busy || !S.R) return;
  if (from[from.length - 1].kind === 'units') {   // 判定の単位(T55): 前の指定を送り直す(分析の TSV の中身も残してあれば戻す)
    const item = from.pop(), cur = { kind: 'units', spec: specOf(S.R.units), state: fileState() };
    if (item.tab !== S.tab) setTab(item.tab);
    if (await sendUnits(item.spec, item.state)) {
      to.push({ ...cur, tab: item.tab, what: item.what, q: item.q, range: item.range });
      S.range = item.range || null;
      if (item.q !== null && item.q !== undefined && S.geo) reveal(item.q);
      drawOverlay(); renderUnits();
      status(`${redo ? 'やり直しました' : '取り消しました'}: 〔${TAB_JA[item.tab]}〕${item.what}`);
    } else from.push(item);
    renderHistory();
    return;
  }
  if (S.R.source !== 'file' || S.R.phrase.source !== 'file') { status('取り消し・やり直しは、和声・句とも分析の TSV(人の修正)を表示しているときだけです。'); return; }
  const item = from.pop(), cur = curState();
  if (item.tab !== S.tab) setTab(item.tab);   // 別のタブの修正を戻すときは、そのタブに切り替えて見せる
  if (await send(item, 'file', 'file')) {
    to.push({ ...cur, tab: item.tab, what: item.what, q: item.q });
    if (item.q !== null && item.q !== undefined && S.geo) selectPos(item.q, true);
    status(`${redo ? 'やり直しました' : '取り消しました'}: 〔${TAB_JA[item.tab]}〕${item.what}`);
  } else from.push(item);
  renderHistory();
}

// altLabel を渡すと 3 つ目の選び('alt' を返す。手法を作り直すときの「人が直したものは飛ばす」など)
function askChoice(msg, detail, okLabel, altLabel = '') {
  return new Promise((resolve) => {
    const dlg = $('confirm');
    $('confirm-msg').textContent = msg; $('confirm-detail').textContent = detail || ''; $('confirm-ok').textContent = okLabel;
    $('confirm-alt').hidden = !altLabel; $('confirm-alt').textContent = altLabel;
    const done = (v) => { dlg.close(); resolve(v); };
    $('confirm-ok').onclick = () => done(true);
    $('confirm-alt').onclick = () => done('alt');
    $('confirm-cancel').onclick = () => done(false);
    dlg.oncancel = (e) => { e.preventDefault(); done(false); };
    dlg.showModal();
  });
}

// ---- 専門家の注釈との一致(compare_methods と同じ数え方)。和声のタブは調・和音・終止の列、句のタブは句の頭の列
async function loadAccuracy() {
  const score = S.score;
  S.accuracy = null;
  $('accuracy').textContent = $('paccuracy').textContent = '計算中…';
  try {
    const a = await getJSON(`/api/accuracy?score=${encodeURIComponent(score)}`);
    if (score !== S.score) return;
    S.accuracy = a;
    renderAccuracy();
  } catch (e) { $('accuracy').textContent = $('paccuracy').textContent = '計算できませんでした: ' + e.message; }
}
function renderAccuracy() {
  const a = S.accuracy;
  if (!a) return;
  for (const [el, isPh] of [[$('accuracy'), false], [$('paccuracy'), true]]) {
    if (!a.available) { el.textContent = a.reason; continue; }
    const cols = a.head.map((h, i) => [h, i]).filter(([h]) => h.startsWith('句') === isPh);
    el.innerHTML = `<div class="muted">${esc(a.title)}(${esc(a.piece)})${a.dev ? '。この曲は手法の調整に使った(DEV)' : ''}。` +
      (isPh ? '句の頭は 1 拍以内で一致' : '調・根音・ローマ数字は時間の割合。終止は位置の差 1.5 拍以内で一致') + '</div>' +
      `<table><tr><th>推定</th>${cols.map(([h]) => `<th>${esc(h)}</th>`).join('')}</tr>` +
      a.rows.map((r) => `<tr data-id="${esc(r.id)}"><td title="${esc(labelOf(r.id))}">${esc(labelOf(r.id))}</td>${cols.map(([, i]) => `<td>${esc(r.cells[i])}</td>`).join('')}</tr>`).join('') +
      '</table>';
  }
  renderAccuracyHighlight();
}
function labelOf(id) { const s = S.R && S.R.sources.find((x) => x.id === id); return s ? s.label : id; }
function renderAccuracyHighlight() {
  const R = S.R;
  for (const tr of $('accuracy').querySelectorAll('tr[data-id]')) tr.classList.toggle('cur', !!R && (tr.dataset.id === R.source || tr.dataset.id === R.compare));
  for (const tr of $('paccuracy').querySelectorAll('tr[data-id]')) tr.classList.toggle('cur', !!R && (tr.dataset.id === R.phrase.source || tr.dataset.id === R.phrase.compare));
}

// ---- IDyOM のタブ(T50)
// 結果(<analysis>/idyom/<組>/<楽譜名>.<流れ>.tsv)の流れごとの IC(とエントロピー)を、帯の下の線の段に出す。
// 音符を IC で色分けでき、位置ごとの IC の平均の表は、今の和声・句の推定(帯と同じ)の終止・句の頭などの位置で数える。読むだけ。
const NS = 'http://www.w3.org/2000/svg';
const STREAM_JA = { melody: '旋律', bass: 'バス', harmony: '和声: 切り口の音高', harmony_pcset_rel: '和声: 切り口の音高クラス(主音から)',
                    chord_d_rel: '和音名 D(主音から)', chord_a: '和音名 A', chord_b: '和音名 B', chord_d: '和音名 D(絶対)' };
const STREAM_SHORT = { melody: '旋律', bass: 'バス', harmony: '切り口', harmony_pcset_rel: '切口相', chord_d_rel: '和音D相', chord_a: '和音A',
                       chord_b: '和音B', chord_d: '和音D' };
const STREAM_COLOR = { melody: '#2a78d6', bass: '#1b9468', harmony: '#8a5cd6', harmony_pcset_rel: '#b23a39', chord_d_rel: '#d9541f',
                       chord_a: '#a8861a', chord_b: '#4a3d99', chord_d: '#52514e' };
const IDYOM_DEFAULT = ['melody', 'bass', 'chord_d_rel'];
const sName = (s) => STREAM_JA[s] || s;

async function loadIdyom(setName = null) {
  if (!S.score) { $('idyom-info').textContent = '楽譜を選んでください。'; return; }
  if (setName === null && S.idyom && S.idyom.score === S.score) { renderIdyom(); return; }
  const score = S.score, keep = S.idyom && S.idyom.score === score ? S.idyom : null;
  try {
    const r = await getJSON(`/api/idyom?score=${encodeURIComponent(score)}` + (setName !== null ? `&set=${encodeURIComponent(setName)}` : ''));
    if (score !== S.score) return;
    const avail = Object.keys(r.streams || {}).filter((s) => !r.streams[s].error);
    let shown = keep ? keep.shown.filter((s) => avail.includes(s)) : IDYOM_DEFAULT.filter((s) => avail.includes(s));
    if (!shown.length && avail.length && !keep) shown = [avail[0]];
    S.idyom = { ...r, score, shown, colorBy: keep && avail.includes(keep.colorBy) ? keep.colorBy : '' };
  } catch (e) { S.idyom = { score, error: e.message, shown: [], colorBy: '' }; }
  if (S.tab === 'idyom') { drawOverlay(); renderSide(false); } else renderIdyom();
}

function idyomStreams() {
  const I = S.idyom;
  return I && I.available && !I.error ? Object.keys(I.streams).filter((s) => !I.streams[s].error) : [];
}
function idyomShown() {
  const I = S.idyom, ok = idyomStreams();
  return I && I.shown ? I.shown.filter((s) => ok.includes(s)) : [];
}

// 線の段の高さ: 段の間の空きに収まるように(足りなければ薄くする。14〜34px)
function laneHeight(n, used) {
  const sy = S.geo ? S.geo.systems : [];
  let gap = Infinity;
  for (let i = 0; i + 1 < sy.length; i++) gap = Math.min(gap, sy[i + 1].top - sy[i].bottom);
  const room = Number.isFinite(gap) ? gap - BAND_TOP - 14 - used : 34 * n;
  return Math.max(14, Math.min(34, Math.floor(room / n)));
}

const icMax = (st) => Math.max(1, Math.ceil(Math.max(0, ...st.events.map((e) => e[2] ?? 0))));

// 線の段: 段(system)ごとに、出来事の頭の位置に IC の点と棒、点を結ぶ線、エントロピーの点線、平均の横線
function idyomLanes(frag, rows) {
  const I = S.idyom;
  if (S.tab !== 'idyom' || !I || !I.available) return;
  for (const r of rows.main) {
    if (!r.k.startsWith('ic:')) continue;
    const name = r.k.slice(3), st = I.streams[name], col = STREAM_COLOR[name] || '#52514e';
    if (!st || st.error) continue;
    const max = icMax(st), h = r.h, y = (v) => h - 2 - (Math.min(v, max) / max) * (h - 5);
    S.geo.systems.forEach((s, si) => {
      const ms = S.geo.ms.filter((m) => m.sys === si);
      if (!ms.length) return;
      const q0 = ms[0].q0, q1 = ms[ms.length - 1].q1, w = s.right - s.left;
      const evs = st.events.filter((e) => e[0] >= q0 - 1e-6 && e[0] < q1 - 1e-6);
      const box = div('icl', s.left, s.band + r.y, w, h);
      const svg = document.createElementNS(NS, 'svg');
      svg.setAttribute('width', w); svg.setAttribute('height', h);
      const add = (tag, attrs, parent = svg) => {
        const el = document.createElementNS(NS, tag);
        for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
        parent.appendChild(el);
        return el;
      };
      add('rect', { x: 0, y: 0, width: w, height: h, fill: '#fafaf8', stroke: '#e6e5df', 'stroke-width': 1 });
      if (st.mean_ic !== null) add('line', { x1: 0, x2: w, y1: y(st.mean_ic), y2: y(st.mean_ic), stroke: col, 'stroke-opacity': .3, 'stroke-dasharray': '1 3' });
      const pts = evs.map((e) => [qx(e[0]).x - s.left, e]);
      const poly = (idx, attrs) => {
        const d = pts.filter(([, e]) => e[idx] !== null).map(([x, e]) => `${x.toFixed(1)},${y(e[idx]).toFixed(1)}`).join(' ');
        if (d) add('polyline', { points: d, fill: 'none', ...attrs });
      };
      poly(3, { stroke: col, 'stroke-opacity': .45, 'stroke-dasharray': '3 2', 'stroke-width': 1 });   // エントロピー
      for (const [x, e] of pts) if (e[2] !== null) add('line', { x1: x, x2: x, y1: h - 1, y2: y(e[2]), stroke: col, 'stroke-opacity': .35, 'stroke-width': 1.5 });
      poly(2, { stroke: col, 'stroke-width': 1.3, 'stroke-opacity': .8 });                              // IC
      for (const [x, e] of pts) {
        if (e[2] === null) continue;
        const c = add('circle', { cx: x, cy: y(e[2]), r: 2.4, fill: col, class: 'icp', 'data-q': e[0] });
        add('title', {}, c).textContent = `${posText(e[0])}${e[5] ? ' ' + e[5] : ''}: IC ${e[2].toFixed(2)} bit` + (e[3] !== null ? `・エントロピー ${e[3].toFixed(2)} bit` : '');
        c.addEventListener('click', (ev) => { ev.stopPropagation(); selectPos(e[0]); });
      }
      if (S.posQ !== null && S.posQ >= q0 - 1e-6 && S.posQ < q1 - 1e-6) {
        const x = qx(S.posQ).x - s.left;
        add('line', { x1: x, x2: x, y1: 0, y2: h, stroke: '#0b0b0b', 'stroke-width': 1, 'stroke-opacity': .7 });
      }
      if (h >= 16) {
        const t = add('text', { x: 2, y: 8, 'font-size': 8, fill: '#8a8983' });
        t.textContent = `${max} bit`;
      }
      box.appendChild(svg);
      frag.appendChild(box);
    });
  }
}

// 音符の色分け(IC が低い: 青、高い: 橙。流れの IC の 10〜90 パーセンタイルで飽和)
let coloredNotes = [];
function icColor(t) {
  t = Math.max(0, Math.min(1, t));
  const A = [42, 120, 214], B = [85, 85, 85], C = [224, 72, 31];
  const [p, q, k] = t < .5 ? [A, B, t * 2] : [B, C, (t - .5) * 2];
  return `rgb(${p.map((v, i) => Math.round(v + (q[i] - v) * k)).join(',')})`;
}
function applyNoteColors() {
  for (const el of coloredNotes) { el.style.color = ''; el.style.fill = ''; el.style.stroke = ''; }
  coloredNotes = [];
  if (S.tab === 'rhythm') { rhythmNoteColors(); return; }
  const I = S.idyom;
  if (S.tab !== 'idyom' || !I || !I.colorBy || !I.streams || !I.streams[I.colorBy] || I.streams[I.colorBy].error) return;
  const st = I.streams[I.colorBy], vals = Object.values(st.notes).sort((a, b) => a - b);
  if (!vals.length) return;
  const lo = vals[Math.floor(0.1 * (vals.length - 1))], hi = vals[Math.floor(0.9 * (vals.length - 1))];
  for (const [id, v] of Object.entries(st.notes)) {
    const el = document.getElementById('n-' + id);
    if (!el) continue;
    const c = icColor((v - lo) / ((hi - lo) || 1));
    el.style.color = c; el.style.fill = c; el.style.stroke = c;   // 符頭は fill、符幹・加線は stroke
    coloredNotes.push(el);
  }
}

// 位置ごとの IC の平均。events: [[q, end, ic, entropy, phrase(結果の印), label]]
// 小節の頭・拍の頭・拍の裏は楽譜の小節の頭からの四分音符の数で(拍は四分音符の近似)。句は今の句の推定の句の頭、終止は今の和声の推定の終止
function idyomGroups(st) {
  const R = S.R, evs = st.events, ph = R.phrase.data ? R.phrase.data.phrases : [], end = scoreEnd();
  const idx = (f) => evs.map((e, i) => (f(e, i) ? i : -1)).filter((i) => i >= 0);
  const frac = (q) => { const m = R.measures[measureOfQ(q)]; return q - (m ? m.q : 0); };
  const G = [['全体', idx(() => true)]];
  G.push(['小節の頭', idx((e) => near(frac(e[0]), 0))]);
  const onBeat = (e) => near(frac(e[0]) % 1, 0) || near(frac(e[0]) % 1, 1);
  G.push(['拍の頭(小節の頭以外)', idx((e) => !near(frac(e[0]), 0) && onBeat(e))]);
  G.push(['拍の裏', idx((e) => !onBeat(e))]);
  if (ph.length) {
    G.push(['句の頭', idx((e) => ph.some((p) => near(p, e[0])))]);
    const last = [];
    ph.forEach((a, i) => {
      const b = i + 1 < ph.length ? ph[i + 1] : end;
      let k = -1;
      evs.forEach((e, j) => { if (e[0] >= a - 1e-6 && e[0] < b - 1e-6) k = j; });
      if (k >= 0) last.push(k);
    });
    G.push(['句の終わり(次の句の頭の前の出来事)', last]);
  }
  const arrive = [], before = [];
  for (const s of R.data.segs) {
    if (!s.cadence || R.data.missing.includes('終止')) continue;
    const k = evs.findIndex((e) => e[0] >= s.q - 1e-6);
    if (k < 0 || evs[k][0] >= s.end - 1e-6) continue;
    arrive.push(k);
    if (k > 0) before.push(k - 1);
  }
  if (!R.data.missing.includes('終止')) {
    G.push(['終止の直前の出来事', before]);
    G.push(['終止(和音の頭の出来事)', arrive]);
  }
  const fer = idx((e) => e[4] === -1);
  if (fer.length) G.push(['フェルマータ(結果の印)', fer]);
  return G;
}
const mean = (a) => (a.length ? a.reduce((x, y) => x + y, 0) / a.length : null);

function renderIdyomStats() {
  const R = S.R, sh = idyomShown(), box = $('idyom-stats');
  if (!R || !sh.length) { box.textContent = '流れを選ぶと出ます。'; $('idyom-stats-head').textContent = ''; return; }
  const lab = (id) => labelOf(id);
  $('idyom-stats-head').textContent = `(和声: ${lab(R.source)}・句: ${lab(R.phrase.source)})`;
  const tabs = sh.map((n) => idyomGroups(S.idyom.streams[n]));
  const head = `<tr><th></th>${sh.map((n) => `<th title="${esc(sName(n))}">${esc(STREAM_SHORT[n] || n)}</th>`).join('')}</tr>`;
  const rows = tabs[0].map(([label], gi) => {
    const cells = sh.map((n, si) => {
      const ev = S.idyom.streams[n].events, ids = tabs[si][gi][1];
      const v = ids.map((i) => ev[i][2]).filter((x) => x !== null);
      return `<td>${v.length ? mean(v).toFixed(2) : '-'} <span class="muted">(${v.length})</span></td>`;
    });
    return `<tr><th>${esc(label)}</th>${cells.join('')}</tr>`;
  }).join('');
  box.innerHTML = `<table>${head}${rows}</table><div class="muted small">平均の IC(bit)と出来事の数。` +
    '拍は四分音符の近似。終止・句は上の推定(和声・句のタブの選択)のもの。</div>';
}

function renderIdyomSel() {
  const R = S.R, I = S.idyom, box = $('idyom-sel');
  if (!R || S.posQ === null) { box.textContent = '帯か線の点を押すと位置を選べます。帯を押すと和声・句のタブのその位置に移ります。'; return; }
  const s = R.data.segs[segAt(R.data.segs, S.posQ)], pd = R.phrase.data, pi = pd ? phraseAt(pd.phrases, S.posQ) : -1;
  let h = `<table><tr><th>位置</th><td>${esc(posText(S.posQ))}</td></tr>` +
    `<tr><th>和音</th><td>${esc(s.key)} ${esc(s.roman)} ${esc(s.function)}${s.cadence ? ' ' + esc(s.cadence) : ''}</td></tr>` +
    `<tr><th>句</th><td>${pi >= 0 ? `{${pi + 1}` : '-'}</td></tr>`;
  for (const n of idyomShown()) {
    const evs = I.streams[n].events;
    let k = -1;
    evs.forEach((e, j) => { if (e[0] <= S.posQ + 1e-6) k = j; });
    const e = evs[k];
    h += `<tr><th>${esc(STREAM_SHORT[n] || n)}</th><td>${e && S.posQ < e[1] + 1e-6 ? `IC ${e[2] !== null ? e[2].toFixed(2) : '-'}・エントロピー ${e[3] !== null ? e[3].toFixed(2) : '-'}${e[5] ? '(' + esc(e[5]) + ')' : ''}` : '-'}</td></tr>`;
  }
  box.innerHTML = h + '</table>';
}

function renderIdyomMeta() {
  const I = S.idyom, box = $('idyom-meta');
  const ok = idyomStreams();
  if (!ok.length) { box.textContent = '-'; return; }
  const common = ['IDyOM', '学習データ', '分割', '時刻', '調', 'phrase'];
  const m0 = I.streams[idyomShown()[0] || ok[0]].meta;
  let h = '<table>' + common.filter((k) => m0[k]).map((k) => `<tr><th>${esc(k)}</th><td class="small">${esc(m0[k])}</td></tr>`).join('') + '</table>';
  for (const n of idyomShown()) {
    const m = I.streams[n].meta;
    h += `<details><summary>${esc(sName(n))}の設定</summary><table>` +
      Object.entries(m).filter(([k]) => !common.includes(k)).map(([k, v]) => `<tr><th>${esc(k)}</th><td class="small">${esc(v)}</td></tr>`).join('') +
      `<tr><th>平均</th><td class="small">IC ${I.streams[n].mean_ic?.toFixed(3)} bit・エントロピー ${I.streams[n].mean_entropy?.toFixed(3)} bit(${I.streams[n].n} 出来事)</td></tr>` +
      `<tr><th>ファイル</th><td class="small">${esc(I.streams[n].path)}</td></tr></table></details>`;
  }
  box.innerHTML = h;
}

function renderIdyom() {
  const I = S.idyom;
  const ctl = $('idyom-ctl');
  if (!I) { $('idyom-info').textContent = '読み込み中…'; return; }
  if (I.error) { $('idyom-info').textContent = '読めませんでした: ' + I.error; ctl.hidden = true; return; }
  if (!I.available) {
    $('idyom-info').innerHTML = `まだ解析していません。この楽譜の IDyOM の結果が ${esc(I.dir)} にありません。解析はコマンドで行います(scripts/score/idyom_analyze.py。docs/score_analysis/idyom.md)。`;
    $('idyom-set-wrap').innerHTML = ''; ctl.hidden = true;
    $('idyom-stats').textContent = '-'; $('idyom-stats-head').textContent = ''; $('idyom-meta').textContent = '-';
    renderIdyomSel();
    return;
  }
  const ok = idyomStreams(), bad = Object.keys(I.streams).filter((s) => I.streams[s].error);
  $('idyom-info').innerHTML = `結果: <b>${esc(I.set || '(直下)')}</b> の ${ok.length} 流れ。線の段は IC(棒と実線)とエントロピー(点線)、点線の横線は曲の平均。` +
    (bad.length ? `<div class="red small">読めない流れ: ${bad.map((s) => esc(s + '(' + I.streams[s].error + ')')).join('、')}</div>` : '');
  $('idyom-set-wrap').innerHTML = I.sets.length > 1
    ? `<select id="idyom-set">${I.sets.map((x) => `<option value="${esc(x.set)}" ${x.set === I.set ? 'selected' : ''}>${esc(x.set || '(直下)')}</option>`).join('')}</select>` : '';
  const setSel = $('idyom-set');
  if (setSel) setSel.onchange = () => loadIdyom(setSel.value);
  ctl.hidden = false;
  ctl.innerHTML = '<div class="small muted">流れ(線の段に出す)</div>' +
    ok.map((s) => `<label class="chk"><input type="checkbox" data-stream="${esc(s)}" ${I.shown.includes(s) ? 'checked' : ''}>` +
      `<span class="sw" style="background:${STREAM_COLOR[s] || '#52514e'}"></span>${esc(sName(s))}</label>`).join('') +
    `<div class="row"><label>音符を色分け <select id="idyom-color"><option value="">しない</option>${ok.map((s) => `<option value="${esc(s)}" ${I.colorBy === s ? 'selected' : ''}>${esc(sName(s))}の IC</option>`).join('')}</select></label>` +
    '<span class="icgrad" title="IC の 10〜90 パーセンタイルで飽和">低<i></i>高</span></div>';
  ctl.onchange = (e) => {
    if (e.target.dataset && e.target.dataset.stream) {
      const s = e.target.dataset.stream;
      I.shown = ok.filter((x) => (x === s ? e.target.checked : I.shown.includes(x)));
    } else if (e.target.id === 'idyom-color') I.colorBy = e.target.value;
    drawOverlay();
    renderIdyomStats(); renderIdyomMeta(); renderIdyomSel();
  };
  renderIdyomSel();
  renderIdyomStats();
  renderIdyomMeta();
}

// ---- リズムのタブ(T44)
// 拍節の強さ(拍子記号の格子)・IMA(Volk 2008 の metric weight と spectral weight)・シンコペーション(LHL 型、声部ごと)を
// 帯の下の段に出す。音符をシンコペーション・IMA などで色分けできる。読むだけ(score_analysis/rhythm.py、GET /api/rhythm)
const RH_SHORT = { 'rh:metric': '拍節', 'rh:ima': 'IMA', 'rh:sync': 'シンコ' };
const RH_COLOR = { metric: '#52514e', grid: '#cfcdc6', ima: '#d9541f', spec: '#8a5cd6', sync: '#e34948' };

async function loadRhythm() {
  if (!S.score) { $('rh-stats').textContent = '楽譜を選んでください。'; return; }
  if (S.rhythm && S.rhythm.score === S.score) { if (S.tab === 'rhythm') { drawOverlay(); renderRhythm(); } return; }
  const score = S.score;
  $('rh-stats').textContent = '計算中…';
  try {
    const r = await getJSON(`/api/rhythm?score=${encodeURIComponent(score)}`);
    if (score !== S.score) return;
    S.rhythm = { ...r, score };
  } catch (e) { S.rhythm = { score, error: e.message }; }
  if (S.tab === 'rhythm') { drawOverlay(); renderRhythm(); }
}

function rhythmShown() {
  const R = S.rhythm;
  if (!R || R.error) return [];
  return ['metric', 'ima', 'sync'].filter((k) => $('rh-' + k).checked && (k !== 'ima' || R.stats.ima_max));
}
const rhLevel = (k) => (S.rhythm && S.rhythm.level_ja[k]) || k;

function rhythmLanes(frag, rows) {
  const R = S.rhythm;
  if (S.tab !== 'rhythm' || !R || R.error) return;
  const maxW = Math.max(1, ...R.grid.map((g) => g[1]), ...R.onsets.map((o) => o.w));
  for (const r of rows.main) {
    if (!r.k.startsWith('rh:')) continue;
    const kind = r.k.slice(3), h = r.h;
    S.geo.systems.forEach((s, si) => {
      const ms = S.geo.ms.filter((m) => m.sys === si);
      if (!ms.length) return;
      const q0 = ms[0].q0, q1 = ms[ms.length - 1].q1, w = s.right - s.left;
      const inSys = (q) => q >= q0 - 1e-6 && q < q1 - 1e-6;
      const X = (q) => (q >= q1 - 1e-6 ? w : qx(q).x - s.left);
      const box = div('rhl', s.left, s.band + r.y, w, h);
      const svg = document.createElementNS(NS, 'svg');
      svg.setAttribute('width', w); svg.setAttribute('height', h);
      const add = (tag, attrs, parent = svg) => {
        const el = document.createElementNS(NS, tag);
        for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
        parent.appendChild(el);
        return el;
      };
      const tip = (el, text) => { add('title', {}, el).textContent = text; };
      add('rect', { x: 0, y: 0, width: w, height: h, fill: '#fafaf8', stroke: '#e6e5df', 'stroke-width': 1 });
      const Y = (v) => h - 1.5 - Math.max(0, Math.min(1, v)) * (h - 4);
      if (kind === 'metric') {
        for (const [q, wt] of R.grid) if (inSys(q)) add('line', { x1: X(q), x2: X(q), y1: h - 1, y2: Y(wt / maxW), stroke: RH_COLOR.grid, 'stroke-width': 1 });
        for (const o of R.onsets) {
          if (!inSys(o.q)) continue;
          const x = X(o.q);
          const l = add('line', { x1: x, x2: x, y1: h - 1, y2: Y(o.w / maxW), stroke: RH_COLOR.metric, 'stroke-width': 2, class: 'hit' });
          tip(l, `${posText(o.q)}: 拍節の強さ ${o.w}(${rhLevel(o.level)})`);
          l.addEventListener('click', (ev) => { ev.stopPropagation(); selectPos(o.q); });
        }
      } else if (kind === 'ima') {
        const pts = R.spectral.filter((p) => inSys(p[0])).map((p) => `${X(p[0]).toFixed(1)},${Y(p[1]).toFixed(1)}`).join(' ');
        if (pts) add('polyline', { points: pts, fill: 'none', stroke: RH_COLOR.spec, 'stroke-opacity': .55, 'stroke-width': 1 });
        for (const o of R.onsets) {
          if (!inSys(o.q) || o.ima === null) continue;
          const x = X(o.q);
          add('line', { x1: x, x2: x, y1: h - 1, y2: Y(o.ima), stroke: RH_COLOR.ima, 'stroke-opacity': .5, 'stroke-width': 1.5 });
          const c = add('circle', { cx: x, cy: Y(o.ima), r: 2.2, fill: RH_COLOR.ima, class: 'hit' });
          tip(c, `${posText(o.q)}: IMA ${o.ima_w}(${o.ima.toFixed(2)})・spectral ${o.sw}・順位の差 ${o.rank_diff >= 0 ? '+' : ''}${o.rank_diff.toFixed(2)}`);
          c.addEventListener('click', (ev) => { ev.stopPropagation(); selectPos(o.q); });
        }
      } else if (kind === 'sync') {
        const seen = new Set();
        for (const [q, to, st] of R.syncopations) {
          const key = `${q}|${to}|${st}`;
          if (seen.has(key) || !(inSys(q) || (q < q0 && to > q0))) continue;
          seen.add(key);
          const xa = q < q0 ? 0 : X(q), xb = X(Math.min(to, q1)), y = h / 2;
          const g = add('g', { class: 'hit' });
          add('line', { x1: xa, x2: xb, y1: y, y2: y, stroke: RH_COLOR.sync, 'stroke-width': 2, 'stroke-opacity': .7 }, g);
          if (to < q1 - 1e-6) add('line', { x1: xb, x2: xb, y1: 2, y2: h - 2, stroke: RH_COLOR.sync, 'stroke-width': 1.5 }, g);
          if (inSys(q)) {
            add('circle', { cx: xa, cy: y, r: 3, fill: RH_COLOR.sync }, g);
            if (h >= 12) add('text', { x: xa + 4, y: y - 2, 'font-size': 8, fill: RH_COLOR.sync }, g).textContent = st;
          }
          tip(g, `${posText(q)} から ${posText(to)} を越える: 強さ ${st}`);
          g.addEventListener('click', (ev) => { ev.stopPropagation(); selectPos(q); });
        }
      }
      if (S.posQ !== null && inSys(S.posQ)) {
        const x = X(S.posQ);
        add('line', { x1: x, x2: x, y1: 0, y2: h, stroke: '#0b0b0b', 'stroke-width': 1, 'stroke-opacity': .7 });
      }
      box.appendChild(svg);
      frag.appendChild(box);
    });
  }
}

function rhythmNoteColors() {
  const R = S.rhythm, mode = $('rh-color').value;
  if (!R || R.error || !mode) return;
  const maxW = Math.max(1, ...R.onsets.map((o) => o.w));
  for (const [id, v] of Object.entries(R.notes)) {
    const [w, sy, ima, diff] = v;
    let c = null;
    if (mode === 'sync') c = sy > 0 ? RH_COLOR.sync : null;
    else if (mode === 'ima') c = ima === null ? null : icColor(ima);
    else if (mode === 'diff') c = diff === null ? null : icColor(0.5 + diff);
    else if (mode === 'metric') c = icColor(w / maxW);
    if (!c) continue;
    const el = document.getElementById('n-' + id);
    if (!el) continue;
    el.style.color = c; el.style.fill = c; el.style.stroke = c;
    coloredNotes.push(el);
  }
}

const fmt2 = (x) => (x === null || x === undefined ? '-' : (+x).toFixed(2));
function renderRhythm() {
  const R = S.rhythm;
  if (!R) { $('rh-stats').textContent = '読み込み中…'; return; }
  if (R.error) { $('rh-stats').textContent = '求められませんでした: ' + R.error; $('rh-levels').textContent = '-'; $('rh-sync-list').innerHTML = ''; return; }
  const st = R.stats;
  const strength = Object.entries(st.sync_strength).map(([k, n]) => `強さ ${k}: ${n}`).join('、');
  $('rh-head').textContent = `(拍節の格子 ${R.grid.length} 点)`;
  $('rh-stats').innerHTML = '<table>' +
    `<tr><th>音符 / 発音の位置</th><td>${st.n_notes} / ${st.n_onsets}</td></tr>` +
    `<tr><th>シンコペーションの音</th><td>${st.n_sync_notes}(${st.n_notes ? (100 * st.n_sync_notes / st.n_notes).toFixed(1) : 0}%)</td></tr>` +
    (strength ? `<tr><th></th><td class="small">${esc(strength)}</td></tr>` : '') +
    (st.ima_skipped ? `<tr><th>IMA</th><td class="small">${esc(st.ima_skipped)}</td></tr>`
      : `<tr><th>IMA の格子 / 局所の拍節</th><td>${st.ima_grid ?? '-'}(${R.grid_unit ?? '-'} 拍)/ ${st.local_meters ?? '-'}</td></tr>` +
        `<tr><th>拍節の強さと IMA の相関</th><td>${fmt2(st.corr_pearson)}(順位 ${fmt2(st.corr_spearman)})</td></tr>` +
        `<tr><th>拍節の強さと spectral の相関</th><td>${fmt2(st.corr_spectral)}</td></tr>`) +
    '</table><div class="muted small">IMA は W<sub>' + st.ima_l + ',' + st.ima_p + '</sub>(Volk 2008)。相関は発音の位置ごと。IMA の重みがすべて同じ(等間隔だけの曲)なら相関は出ない。</div>';
  $('rh-levels').innerHTML = '<table><tr><th>段</th><th>位置</th><th>IMA の平均</th><th>シンコペーション</th></tr>' +
    st.by_level.map((l) => `<tr><th>${esc(l.name)}</th><td>${l.n}</td><td>${fmt2(l.ima)}</td><td>${l.sync}</td></tr>`).join('') +
    '</table><div class="muted small">IMA は曲の最大で割った 0〜1。シンコペーションはその段で始まる音のある位置の数。</div>';
  const byQ = new Map();
  for (const [q, to, s] of R.syncopations) {
    const k = `${q}|${to}`;
    const o = byQ.get(k) || { q, to, s: 0, n: 0 };
    o.s = Math.max(o.s, s); o.n++;
    byQ.set(k, o);
  }
  const items = [...byQ.values()];
  $('rh-sync-count').textContent = `(${items.length} か所)`;
  const ol = $('rh-sync-list');
  ol.innerHTML = '';
  for (const it of items) {
    const li = document.createElement('li');
    li.textContent = `${posText(it.q)} → ${posText(it.to)} 強さ ${it.s}(${it.n} 音)`;
    li.onclick = () => selectPos(it.q, true);
    ol.appendChild(li);
  }
  renderRhythmSel();
}

function renderRhythmSel() {
  const R = S.rhythm, box = $('rh-sel');
  if (!R || R.error || S.posQ === null) { box.textContent = '帯か楽譜を押すと位置を選べます。'; return; }
  let o = null;
  for (const x of R.onsets) if (x.q <= S.posQ + 1e-6) o = x;
  if (!o) { box.textContent = posText(S.posQ); return; }
  const here = near(o.q, S.posQ);
  const syn = R.syncopations.filter((s) => near(s[0], o.q));
  box.innerHTML = '<table>' +
    `<tr><th>位置</th><td>${esc(posText(S.posQ))}${here ? '' : `(直前の発音 ${esc(posText(o.q))})`}</td></tr>` +
    `<tr><th>拍節の強さ</th><td>${o.w}(${esc(rhLevel(o.level))})</td></tr>` +
    `<tr><th>IMA</th><td>${o.ima_w ?? '-'}(${fmt2(o.ima)})・spectral ${o.sw ?? '-'}</td></tr>` +
    `<tr><th>順位の差</th><td>${o.rank_diff === null ? '-' : (o.rank_diff >= 0 ? '+' : '') + o.rank_diff.toFixed(2)}<span class="muted small">(IMA の順位 − 拍節の順位)</span></td></tr>` +
    `<tr><th>音</th><td>${o.ids.length}</td></tr>` +
    (syn.length ? `<tr><th>シンコペーション</th><td>${syn.map((s) => `${esc(s[3])}: ${esc(posText(s[1]))} を越える(強さ ${s[2]})`).join('<br>')}</td></tr>` : '') +
    '</table>';
}

// ---- 手法のタブ(T44)
// 手法の一覧(GET /api/methods)・作る(POST /api/methods/run。別のスレッドの処理を GET /api/job で見る)・消す(POST /api/methods/delete)。
// 人が直した結果を作り直す・消すときは確かめる(409。上書きは .bak、作り直すときは「飛ばす」も選べる)。注釈との一致は全楽譜の処理
async function loadMethods() {
  try {
    const r = await getJSON('/api/methods' + (S.score ? `?score=${encodeURIComponent(S.score)}` : ''));
    S.me = r;
    if (!S.meSel || !r.methods.some((m) => m.name === S.meSel)) S.meSel = r.methods.length ? r.methods[0].name : null;
    if (!$('me-unit').options.length) {
      const ja = { measure: '小節', half: '半小節', beat: '拍', slice: '切り口', prob: '確率の和', vote: '多数決', pool: 'まとめて判定',
                   none: '除く(既定)', carry: '前を引き継ぐ', keep: '含める(T53)' };
      const opts = (xs, def) => xs.map((x) => `<option value="${x}" ${x === def ? 'selected' : ''}>${ja[x] || x}</option>`).join('');
      $('me-unit').innerHTML = opts(r.ha.units, 'measure'); $('me-how').innerHTML = opts(r.ha.hows, 'prob');
      $('me-single').innerHTML = opts(r.ha.singles, 'none').replace('value="pool">まとめて判定', 'value="pool">まとめて判定(1 音)');
    }
    if (r.job && (!S.job || S.job.id !== r.job.id || S.job.state !== 'running')) { S.job = r.job; pollJob(); }
  } catch (e) { $('methods-pane').textContent = '手法の一覧を読めませんでした: ' + e.message; return; }
  renderMethods();
}

const est = (m, k) => (m.estimates.includes(k) ? '○' : '<span class="no">-</span>');
function renderMethods() {
  const M = S.me;
  if (!M) return;
  const cur = { '': '<span class="no">なし</span>', auto: 'あり', edited: '<span class="ed">人が直した</span>' };
  $('methods-pane').innerHTML = `<table><tr><th>手法</th><th>系統</th><th>調・和声</th><th>終止</th><th>句</th>` +
    `<th>この楽譜${M.score ? '' : '(未選択)'}</th><th>全楽譜(${M.n_scores})</th><th>作った日時</th><th>説明</th></tr>` +
    M.methods.map((m) => `<tr class="m${m.name === S.meSel ? ' on' : ''}" data-m="${esc(m.name)}">` +
      `<td><b>${esc(m.name)}</b>${m.runnable ? '' : ' <span class="cant" title="' + esc(m.reason) + '">' + (m.importable ? '(読み込み)' : '(作れない)') + '</span>'}</td>` +
      `<td>${esc(m.family)}</td><td>${est(m, '調・和声')}</td><td>${est(m, '終止')}</td><td>${est(m, '句')}</td>` +
      `<td>${M.score ? cur[m.current] : '-'}</td>` +
      `<td>${m.have ? m.have : '<span class="no">0</span>'}${m.edited ? ` <span class="ed">(人が直した ${m.edited})</span>` : ''}` +
      `${m.files > m.have ? ` <span class="muted">+ほか ${m.files - m.have}</span>` : ''}</td>` +
      `<td${m.source ? ' title="' + esc('読み込み元: ' + m.source) + '"' : ''}>${esc(m.created_text) || '<span class="no">-</span>'}</td>` +
      `<td class="note">${esc(m.note)}</td></tr>`).join('') +
    `</table><div class="muted small" style="padding:4px 8px">置き場所: ${esc(M.methods_dir)}。「この楽譜」「全楽譜」は結果のファイルの有無(全楽譜は PEDB の楽譜のファイル名の数)。` +
    '推定は 人の修正 &gt; 専門家 &gt; 自動 &gt; 手法 の順で、手法の結果を元に直すのは和声・句のタブ。</div>';
  for (const tr of $('methods-pane').querySelectorAll('tr.m')) tr.onclick = () => {
    S.meSel = tr.dataset.m;
    const m = M.methods.find((x) => x.name === S.meSel);
    if (m && m.importable) $('me-im-name').value = m.name;   // 読み込みの手法名の入力に写す(書き換えてよい)
    renderMethods();
  };
  renderMethodSide();
}

const jobRunning = () => !!(S.job && S.job.state === 'running');
function renderMethodSide() {
  const M = S.me, m = M && M.methods.find((x) => x.name === S.meSel);
  const busy = jobRunning();
  if (!m) { $('me-info').textContent = '左の表で手法を選んでください。'; }
  else {
    $('me-info').innerHTML = `<b>${esc(m.name)}</b> <span class="badge">${esc(m.family)}</span>` +
      `<div class="small">${esc(m.note)}</div>` +
      `<div class="small muted">推定するもの: ${m.estimates.map(esc).join('・') || '-'}</div>` +
      (m.header_note ? `<div class="small muted">結果の頭の記録: ${esc(m.header_note)}</div>` : '') +
      (m.source ? `<div class="small">読み込み元: <code>${esc(m.source)}</code> <span class="muted">(${esc(m.loaded)})</span></div>` : '') +
      (m.runnable ? '' : `<div class="small cant">${m.importable ? '結果のファイルを読み込んで作ります(下の「結果のファイルを読み込む」)' : 'アプリからは作れません: ' + esc(m.reason)}</div>`);
  }
  const can = m && m.runnable && !busy;
  $('me-run').disabled = !can || !S.score;
  $('me-run-all').disabled = !can || !M.n_scores;
  $('me-del').disabled = !m || busy || !S.score || !m.current;
  $('me-del-all').disabled = !m || busy || !m.files;
  $('me-show').disabled = !m || !m.current || !m.estimates.includes('調・和声');
  $('me-pshow').disabled = !m || !m.current || !m.estimates.includes('句');
  $('me-run').textContent = m && m.current ? 'この楽譜で作り直す' : 'この楽譜で作る';
  $('me-im-names').innerHTML = M ? M.methods.filter((x) => x.importable).map((x) => `<option value="${esc(x.name)}">`).join('') : '';
  $('me-im-run').disabled = busy || !S.score;
  $('me-im-run-all').disabled = busy || !(M && M.n_scores);
  const haOk = M && M.methods.some((x) => x.name === 'ha_direct' && x.runnable);
  $('me-ha-run').disabled = !haOk || busy || !S.score;
  $('me-ha-run-all').disabled = !haOk || busy || !M.n_scores;
  const ha = M && M.methods.find((x) => x.name === 'ha_direct');
  $('me-ha-msg').textContent = ha && !ha.runnable ? ha.reason : '';
  $('me-acc').disabled = busy || !(M && M.accuracy);
  if (M && !M.accuracy) $('me-acc-table').textContent = '精度の計算(compare_methods)が使えません(scripts/score/analysis_app.py から起動すると使えます)。';
  renderHaName();
  renderJob();
}

function haSel() { return { unit: $('me-unit').value, how: $('me-how').value, single: $('me-single').value }; }
function haName(h) {   // score_analysis/methods.ha_name と同じ
  const p = ['ha_direct'];
  if (h.unit !== 'measure') p.push(h.unit);
  if (h.how !== 'prob' && h.unit !== 'slice') p.push(h.how);
  if (h.single !== 'none') p.push(h.single + '1');
  return p.join('-');
}
function renderHaName() {
  if (!$('me-unit').options.length) return;
  $('me-how').disabled = $('me-unit').value === 'slice';
  $('me-haname').textContent = haName(haSel());
}

function postJSON(url, body) {
  return fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
}

async function runMethod(body) {
  const msg = body.ha ? $('me-ha-msg') : $('me-msg');
  msg.textContent = '';
  const name = body.method || haName(body.ha);
  body = { ...body, score: S.score };
  try {
    let res = await postJSON('/api/methods/run', body);
    if (res.status === 409) {
      const info = await res.json();
      const go = await askChoice(info.error, (info.edited || []).join('\n'), '上書きする(前のものは .bak に)', '人が直したものは飛ばす');
      if (!go) { status(`${name}: 作りませんでした。`); return; }
      res = await postJSON('/api/methods/run', { ...body, ...(go === 'alt' ? { skip_edited: true } : { overwrite: true }) });
    }
    const j = await res.json();
    if (!res.ok) throw new Error(j.error || res.statusText);
    S.job = j;
    if (body.ha) S.meSel = name;
    status(`${j.label}: 始めました。`);
    renderMethodSide();
    pollJob();
  } catch (e) { msg.textContent = e.message; status('作れませんでした: ' + e.message); }
}

// 結果のファイルを読み込む(POST /api/methods/import。T61)。手法名・結果のパスはサーバーが確かめ、誤りは言葉で返る
async function importMethod(scope) {
  const msg = $('me-im-msg');
  msg.textContent = '';
  const name = $('me-im-name').value.trim();
  const body = { method: name, result: $('me-im-path').value.trim(), scope, score: S.score };
  try {
    let res = await postJSON('/api/methods/import', body);
    if (res.status === 409) {
      const info = await res.json();
      const go = await askChoice(info.error, (info.edited || []).join('\n'), '上書きする(前のものは .bak に)', '人が直したものは飛ばす');
      if (!go) { status(`${name}: 読み込みませんでした。`); return; }
      res = await postJSON('/api/methods/import', { ...body, ...(go === 'alt' ? { skip_edited: true } : { overwrite: true }) });
    }
    const j = await res.json();
    if (!res.ok) throw new Error(j.error || res.statusText);
    S.job = j;
    S.meSel = name;
    status(`${j.label}: 始めました。`);
    renderMethodSide();
    pollJob();
  } catch (e) { msg.textContent = e.message; status('読み込めませんでした: ' + e.message); }
}

async function deleteMethod(scope) {
  const M = S.me, m = M && M.methods.find((x) => x.name === S.meSel);
  if (!m) return;
  const what = scope === 'all' ? `全楽譜の結果(${m.files} 個)` : `この楽譜(${M.score})の結果`;
  if (!(await askChoice(`${m.name} の${what}を消しますか`, `${M.methods_dir}/${m.name}/`, '消す'))) return;
  const body = { method: m.name, scope, score: S.score };
  try {
    let res = await postJSON('/api/methods/delete', body);
    if (res.status === 409) {
      const info = await res.json();
      if (!(await askChoice(info.error, (info.edited || []).join('\n'), '消す(人が直したものは .bak に残す)'))) { status('消しませんでした。'); return; }
      res = await postJSON('/api/methods/delete', { ...body, confirm: true });
    }
    const j = await res.json();
    if (!res.ok) throw new Error(j.error || res.statusText);
    status(`${m.name}: ${j.deleted} 個の結果を消しました` + (j.backed_up.length ? `(人が直した ${j.backed_up.length} 個は .bak に)` : '') + '。');
    await afterMethodsChanged();
  } catch (e) { $('me-msg').textContent = e.message; status('消せませんでした: ' + e.message); }
}

// 手法の結果が変わったら、一覧と推定の選び(和声・句のタブ)を読み直す。表示していた手法の結果がなくなれば、その推定は先頭に戻る
async function afterMethodsChanged() {
  await loadMethods();
  if (S.score && S.R) {
    const R = S.R, ids = new Set();
    try {
      const r = await getJSON(`/api/analysis?score=${encodeURIComponent(S.score)}`);
      for (const s of r.sources) ids.add(s.id);
    } catch (e) { return; }
    const keep = (x) => (x && ids.has(x) ? x : '');
    await loadAnalysis({ source: keep(R.source), compare: keep(R.compare), psource: keep(R.phrase.source), pcompare: keep(R.phrase.compare) })
      .then(() => relayout()).catch(() => {});
  }
}

function showMethod(tab) {
  const m = S.meSel;
  if (!m || !S.R) return;
  const id = 'method:' + m;
  const sel = tab === 'phrase' ? { psource: id, pcompare: S.R.phrase.compare === id ? '' : S.R.phrase.compare }
    : { source: id, compare: S.R.compare === id ? '' : S.R.compare };
  setTab(tab);
  reload(sel);
}

let jobTimer = null;
async function pollJob() {
  clearTimeout(jobTimer);
  const J = S.job;
  if (!J) return;
  try {
    const j = await getJSON(`/api/job?id=${encodeURIComponent(J.id)}`);
    S.job = j;
  } catch (e) { S.job = { ...J, state: 'error', message: e.message }; }
  renderJob();
  if (S.job.state === 'running') { jobTimer = setTimeout(pollJob, 400); return; }
  const j = S.job;
  status(`${j.label}: ${j.state === 'done' ? '終わりました' : j.state === 'stopped' ? '止めました' : '失敗しました'}(${j.seconds} 秒)。${j.message}`);
  if (j.kind === 'run') await afterMethodsChanged();
  else if (j.kind === 'accuracy' && j.result) { S.acc = j.result; renderAccTable(); renderMethodSide(); }
  else renderMethodSide();
}

function renderJob() {
  const j = S.job, box = $('me-job');
  if (!j) { box.textContent = '動いている処理はありません。'; return; }
  const pct = j.total ? Math.round(100 * j.done / j.total) : 0;
  const stateJa = { running: '動いています', done: '終わりました', stopped: '止めました', error: '失敗しました' }[j.state] || j.state;
  box.className = 'box';
  box.innerHTML = `<div><b>${esc(j.label)}</b> <span class="muted">${stateJa}(${j.seconds} 秒)</span></div>` +
    `<div class="bar"><i style="width:${j.state === 'running' ? pct : 100}%"></i></div>` +
    `<div class="small muted">${j.done}/${j.total}${j.current ? ' ・ ' + esc(j.current) : ''}</div>` +
    (j.message ? `<div class="small">${esc(j.message)}</div>` : '') +
    (j.log && j.log.length ? `<div class="log">${j.log.map(esc).join('<br>')}</div>` : '') +
    (j.state === 'running' ? '<div class="row"><button id="me-stop" title="今の楽譜が終わったら止める">止める</button></div>' : '');
  const b = $('me-stop');
  if (b) b.onclick = async () => { b.disabled = true; await postJSON('/api/job/stop', { id: j.id }).catch(() => {}); };
}

async function startAccuracy() {
  try {
    const res = await postJSON('/api/methods/accuracy', {});
    const j = await res.json();
    if (!res.ok) throw new Error(j.error || res.statusText);
    S.job = j;
    $('me-acc-table').textContent = '計算中…';
    renderMethodSide();
    pollJob();
  } catch (e) { $('me-acc-table').textContent = '計算できませんでした: ' + e.message; }
}

function renderAccTable() {
  const A = S.acc, sel = $('me-acc-scope');
  if (!A) return;
  const scopes = ['TEST 合計', 'DEV 合計', ...A.pieces.map((p) => p.piece)];
  if (sel.hidden || sel.options.length !== scopes.length) {
    const keep = sel.value;
    sel.innerHTML = scopes.map((s) => `<option value="${esc(s)}">${esc(s)}${A.pieces.some((p) => p.piece === s && p.dev) ? '(DEV)' : ''}</option>`).join('');
    sel.value = scopes.includes(keep) ? keep : scopes[0];
    sel.hidden = false;
  }
  const rows = A.rows.filter((r) => r.scope === sel.value);
  if (!rows.length) { $('me-acc-table').textContent = '比べられる結果がありません(注釈のある楽譜で手法の結果を作ると出ます)。'; return; }
  $('me-acc-table').className = 'accuracy small-table';
  $('me-acc-table').innerHTML = `<table><tr><th>手法</th>${A.head.map((h) => `<th>${esc(h)}</th>`).join('')}</tr>` +
    rows.map((r) => `<tr class="${r.method === S.meSel ? 'cur' : ''}"><td>${esc(r.method)}${r.complete === false ? ' <span class="muted">(結果のない曲がある)</span>' : ''}</td>` +
      r.cells.map((c) => `<td>${esc(c)}</td>`).join('') + '</tr>').join('') + '</table>' +
    `<div class="muted small">注釈のある ${A.pieces.length} 曲(DEV: ${A.pieces.filter((p) => p.dev).map((p) => esc(p.piece)).join('・') || '-'})。` +
    'compare_methods.py と同じ数え方。TEST の数字を見て手法を調整しないこと(docs/development/evaluation_policy.md)。</div>';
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
// 和声のタブ: 選んだ和音だけ。句のタブ: 選んだ句だけ
function playChord() {
  const R = S.R;
  if (!R) return;
  if (S.tab === 'phrase') {
    const pd = R.phrase.data, i = pd && S.posQ !== null ? phraseAt(pd.phrases, S.posQ) : -1;
    if (i < 0) { status('鳴らす句を選んでください'); return; }
    play(pd.phrases[i], i + 1 < pd.phrases.length ? pd.phrases[i + 1] : scoreEnd());
    return;
  }
  if (S.sel < 0) { status('鳴らす和音を選んでください'); return; }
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
const reload = (sel) => loadAnalysis(sel).then(() => relayout()).catch((err) => status('読めませんでした: ' + err.message));
$('score-sel').onchange = (e) => openScore(e.target.value);
$('source-sel').onchange = (e) => reload({ source: e.target.value, compare: S.R.compare === e.target.value ? '' : S.R.compare });
$('compare-sel').onchange = (e) => reload({ compare: e.target.value });
$('psource-sel').onchange = (e) => reload({ psource: e.target.value, pcompare: S.R.phrase.compare === e.target.value ? '' : S.R.phrase.compare });
$('pcompare-sel').onchange = (e) => reload({ pcompare: e.target.value });
$('show-melody').onchange = () => drawMelody();
for (const id of ['rh-metric', 'rh-ima', 'rh-sync', 'rh-color']) $(id).onchange = () => { drawOverlay(); };
$('me-run').onclick = () => runMethod({ method: S.meSel, scope: 'score' });
$('me-run-all').onclick = () => runMethod({ method: S.meSel, scope: 'all' });
$('me-im-run').onclick = () => importMethod('score');
$('me-im-run-all').onclick = () => importMethod('all');
$('me-del').onclick = () => deleteMethod('score');
$('me-del-all').onclick = () => deleteMethod('all');
$('me-show').onclick = () => showMethod('harmony');
$('me-pshow').onclick = () => showMethod('phrase');
for (const id of ['me-unit', 'me-how', 'me-single']) $(id).onchange = () => renderHaName();
$('me-ha-run').onclick = () => runMethod({ ha: haSel(), scope: 'score' });
$('me-ha-run-all').onclick = () => runMethod({ ha: haSel(), scope: 'all' });
$('me-acc').onclick = startAccuracy;
$('me-acc-scope').onchange = renderAccTable;
for (const b of document.querySelectorAll('#tabbar .tab')) b.onclick = () => setTab(b.dataset.tab);
window.addEventListener('hashchange', () => setTab(tabFromHash(), false));
$('btn-play').onclick = playFromSel;
$('btn-chord').onclick = playChord;
$('btn-stop').onclick = stop;
$('btn-undo').onclick = () => undoRedo(false);
$('btn-redo').onclick = () => undoRedo(true);
$('ed-key').onchange = (e) => editField('key', e.target.value.trim());
$('ed-roman').onchange = (e) => editField('roman', e.target.value.trim());
$('ed-function').onchange = (e) => editField('function', e.target.value);
$('ed-cadence').onchange = (e) => editField('cadence', e.target.value);
$('ed-split').onclick = split;
$('un-unit').onchange = () => { S.unitTouched = true; renderUnits(); };
$('un-how').onchange = () => { S.unitTouched = true; };
$('un-all').onclick = () => applyUnits('all');
$('un-range').onclick = () => applyUnits('range');
$('un-show').onclick = () => reload({ source: 'ha', compare: S.R.compare === 'ha' ? '' : S.R.compare });
$('ed-merge').onclick = merge;
$('ped-add').onclick = addPhrase;
$('ped-del').onclick = delPhrase;
$('ped-move').onclick = startMove;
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
  else if (e.key === 'Escape') {
    stop();
    if (S.moving !== null) startMove();
    if (S.range) { S.range = null; drawOverlay(); renderUnits(); }   // 判定の単位を変える範囲を解く
  }
  else if ((e.key === 'ArrowRight' || e.key === 'ArrowLeft') && S.R) {
    e.preventDefault();
    const dir = e.key === 'ArrowRight' ? 1 : -1;
    if (S.tab === 'phrase') {   // 句のタブ: 前後の句の頭へ
      const ph = phrasesOf(S.R.phrase.data);
      if (!ph.length) return;
      const i = S.posQ === null ? -1 : phraseAt(ph, S.posQ), onHead = i >= 0 && near(ph[i], S.posQ);
      const j = Math.max(0, Math.min(ph.length - 1, dir > 0 ? i + 1 : (onHead ? i - 1 : i)));
      selectPos(ph[j], true);
      return;
    }
    const n = S.R.data.segs.length, i = S.sel < 0 ? 0 : Math.max(0, Math.min(n - 1, S.sel + dir));
    selectSeg('main', i, true);
  }
});
let resizeTimer = null;
window.addEventListener('resize', () => { clearTimeout(resizeTimer); resizeTimer = setTimeout(relayout, 150); });
init().catch((e) => status('サーバーに接続できません: ' + e.message));
