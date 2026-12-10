// 演奏の分析: タブ(タイムライン・重ね描き・分析)と、重ね描き・分析の画面(T43)。
// 重ね描き: 同じ曲の複数の演奏を、楽譜の位置(四分音符の拍)を横軸にして重ねる(局所テンポ・伸び縮み・ずれ・強さ)。
// 分析: 位置の区分ごとの演奏の分布(箱ひげ)と、IDyOM の IC と演奏のずれの対応(散布図と T52 の回帰の係数)。
// データはサーバーが音符ごとの表(note_table)と IDyOM の結果から作ったものを読むだけ(何も直さない)。app.js の後に読み込む。
'use strict';

const CMP = { tab: 'timeline', pieces: null, piece: '', ov: null, an: null, vis: new Set(), b0: 0, ppb: 8, hover: null, ovReq: 0, anReq: 0 };
const PLAYER_COLOR = { p1: '#2a78d6', p2: '#eb6834' };
const DASHES = { o: [], s: [7, 3], a: [2, 2], h: [10, 3, 2, 3], w: [12, 4], p: [3, 3], f: [5, 2, 1, 2], m: [8, 2], mr: [4, 4], tx: [1, 3] };
const perfColor = (p) => PLAYER_COLOR[p.player] || '#6250d6';
const perfDash = (p) => DASHES[p.interp] || [];
const pieceOf = (name) => name.split('-').slice(0, -2).join('-');
const OV_LABEL = { tempo: '局所テンポ(BPM)', tempo_rel: '局所テンポ(その演奏の中央値に対する 100 × 対数)', stretch: '音の間の伸び縮み(100 × 対数。+ は局所テンポより長い間)',
                   dev: 'ずれ timing_dev(ms。+ は予測より遅い)', vz: '強さ velocity_z(演奏の中で標準化)' };
const SYMMETRIC = new Set(['tempo_rel', 'stretch', 'dev', 'dev_m', 'vz', 'vz_m']);

// ---- タブ
function showTab(tab) {
  if (CMP.tab === 'timeline' && tab !== 'timeline') player.stop();
  CMP.tab = tab;
  for (const b of document.querySelectorAll('#tabs button')) b.classList.toggle('on', b.dataset.tab === tab);
  const tl = tab === 'timeline';
  $('toolbar').hidden = $('center').hidden = !tl;
  $('perf-ctl').hidden = !tl;
  $('summary').hidden = !tl;
  $('piece-wrap').hidden = tl;
  $('overlay').hidden = tab !== 'overlay';
  $('analysis').hidden = tab !== 'analysis';
  if (tl) {
    history.replaceState(null, '', S.req ? '?' + S.req : location.pathname);
    status(S.data ? '' : '演奏を選んでください。');
    resize();
    return;
  }
  if (!CMP.piece && S.data) CMP.piece = pieceOf(S.data.name);
  if (CMP.pieces && CMP.piece) $('piece').value = CMP.piece;
  history.replaceState(null, '', `?view=${tab}&piece=${encodeURIComponent(CMP.piece || '')}`);
  loadTab();
}
async function ensurePieces() {
  if (CMP.pieces) return true;
  try {
    const j = await api('/api/pieces');
    CMP.pieces = j.pieces; CMP.tables = j.tables;
  } catch (err) { status('曲の一覧を読めませんでした: ' + err.message); return false; }
  const names = Object.keys(CMP.pieces).filter((k) => CMP.pieces[k].some((p) => p.table)).sort();
  $('piece').innerHTML = names.length
    ? '<option value="">(曲を選ぶ)</option>' + names.map((k) => `<option value="${escapeHtml(k)}">${escapeHtml(k)}(${CMP.pieces[k].filter((p) => p.table).length} 演奏)</option>`).join('')
    : '<option value="">(音符ごとの表がありません)</option>';
  return true;
}
async function loadTab() {
  if (!(await ensurePieces())) return;
  if (CMP.piece) $('piece').value = CMP.piece;
  if (!$('piece').value) {
    CMP.piece = '';
    const msg = CMP.tab === 'overlay' ? '曲を選んでください(同じ曲の演奏を重ねます)。' : '曲を選んでください。';
    $('ov-note').textContent = $('an-note').textContent = msg;
    CMP.ov = CMP.an = null; ovDraw(); anDraw();
    status(`${msg}音符ごとの表の置き場所: ${CMP.tables}`);
    return;
  }
  if (CMP.tab === 'overlay') await loadOverlay(); else await loadAnalysis();
}
$('piece').onchange = () => {
  CMP.piece = $('piece').value; CMP.ov = CMP.an = null;
  history.replaceState(null, '', `?view=${CMP.tab}&piece=${encodeURIComponent(CMP.piece)}`);
  loadTab();
};
for (const b of document.querySelectorAll('#tabs button')) b.onclick = () => showTab(b.dataset.tab);

// ---- 重ね描き
async function loadOverlay() {
  if (CMP.ov && CMP.ov.piece === CMP.piece) { ovSetup(false); return; }
  const seq = ++CMP.ovReq;
  status('読み込み中…(同じ曲の演奏の表を集めています)');
  try {
    const d = await api('/api/overlay?piece=' + encodeURIComponent(CMP.piece));
    if (seq !== CMP.ovReq) return;
    CMP.ov = d; ovSetup(true);
    status(`${d.piece}: ${d.performances.length} 演奏を重ねました。ホイール: 横にずらす / ⌘・Ctrl + ホイール: 拡大縮小 / ドラッグ: 動かす`);
  } catch (err) { if (seq === CMP.ovReq) { CMP.ov = null; $('ov-note').textContent = err.message; ovDraw(); status('重ね描きを作れませんでした: ' + err.message); } }
}
const swatch = (p) => `<svg viewBox="0 0 30 10"><line x1="1" y1="5" x2="29" y2="5" stroke="${perfColor(p)}" stroke-width="2.2" stroke-dasharray="${perfDash(p).join(' ')}"/></svg>`;
function ovSetup(fresh) {
  const d = CMP.ov;
  if (fresh) {
    CMP.vis = new Set(d.performances.map((p) => p.name));
    $('ov-perfs').innerHTML = d.performances.map((p) => `<label title="${escapeHtml(p.name)}: 楽譜 ${escapeHtml(p.version)}・音 ${p.n_notes}・出来事 ${p.n_events}${p.excluded ? '・版が違うため除いた音 ' + p.excluded : ''}">` +
      `<input type="checkbox" data-perf="${escapeHtml(p.name)}" checked>${swatch(p)}${escapeHtml(p.name.slice(d.piece.length + 1))}</label>`).join('');
    for (const e of document.querySelectorAll('#ov-perfs input')) e.onchange = () => { e.checked ? CMP.vis.add(e.dataset.perf) : CMP.vis.delete(e.dataset.perf); ovDraw(); };
    ovFit();
  }
  const parts = [`基準の楽譜 ${d.ref}`, `演奏 ${d.performances.length}`];
  if (d.versions.length > 1) parts.push(`楽譜の版が ${d.versions.length} 種類(${d.versions.join('・')})`);
  parts.push(d.excluded ? `基準と音符 ID・拍・音高が合わず除いた音 ${d.excluded}(${d.excluded_perfs.join('・')})` : '除いた音 0');
  parts.push('色 = 奏者(p1 青・p2 橙)、線の種類 = 解釈(o 実線・s 破線など)');
  $('ov-note').textContent = parts.join(' | ');
  ovResize();
}
const ovBeats = () => (CMP.ov ? CMP.ov.beats : []);
const ovSpan = () => { const b = ovBeats(); return b.length ? [b[0], b[b.length - 1]] : [0, 1]; };
const ovX = (b) => KEYW + (b - CMP.b0) * CMP.ppb;
const ovB = (x) => CMP.b0 + (x - KEYW) / CMP.ppb;
function ovW() { const c = document.querySelector('#ov-wrap canvas'); return c ? c.clientWidth : 800; }
function ovFit() { const [a, b] = ovSpan(); CMP.b0 = a - 0.5; CMP.ppb = Math.max(1, (ovW() - KEYW - 10) / Math.max(1, b - a + 1)); }
function ovClamp() { const [a, b] = ovSpan(); CMP.b0 = Math.min(Math.max(a - 8, CMP.b0), Math.max(a, b - 2)); }
function ovZoom(f, x = (KEYW + ovW()) / 2) {
  const b = ovB(x);
  CMP.ppb = Math.min(200, Math.max(0.5, CMP.ppb * f));
  CMP.b0 = b - (x - KEYW) / CMP.ppb;
  ovClamp(); ovDraw();
}
function ovResize() { ovClamp(); ovDraw(); }
let ovPending = false;
function ovDraw() {
  if (ovPending) return;
  ovPending = true;
  requestAnimationFrame(() => { ovPending = false; ovRender(); });
}
function barAt(b) { let n = ''; for (const m of CMP.ov.bars) { if (m.q <= b + 1e-6) n = m.n; else break; } return n; }
// 共通の枠: 背景・縦の目盛り・小節の線・左の名前。戻り値の yv は値 -> y(範囲の外は端に貼り付く)
function ovFrame(cv, label, lo, hi, zero) {
  const dpr = window.devicePixelRatio || 1, w = cv.clientWidth, h = cv.clientHeight;
  if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(h * dpr)) { cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr); }
  const g2 = cv.getContext('2d');
  g2.setTransform(dpr, 0, 0, dpr, 0, 0);
  g2.fillStyle = '#fff'; g2.fillRect(0, 0, w, h);
  const yv = (v) => GPAD + (h - 2 * GPAD) * (1 - (Math.max(lo, Math.min(hi, v)) - lo) / (hi - lo));
  if (hi > lo) {
    const step = niceStep(hi - lo, 4);
    g2.font = '10px "Hiragino Sans", sans-serif'; g2.textBaseline = 'middle';
    for (let b = Math.ceil(lo / step) * step; b <= hi + 1e-9; b += step) {
      const y = Math.round(yv(b)) + 0.5;
      g2.fillStyle = Math.abs(b) < 1e-9 && zero ? '#b9b8b2' : COLOR.grid; g2.fillRect(KEYW, y, w - KEYW, 1);
      g2.fillStyle = COLOR.text2; g2.fillText(String(+b.toFixed(2)), 6, y);
    }
  }
  g2.save(); g2.beginPath(); g2.rect(KEYW, 0, w - KEYW, h); g2.clip();
  if (CMP.ov && $('ov-struct').checked) {
    for (const m of CMP.ov.bars) {
      const x = Math.round(ovX(m.q));
      if (x < KEYW || x > w) continue;
      g2.fillStyle = 'rgba(98, 80, 214, .18)'; g2.fillRect(x, 0, 1, h);
    }
    for (const c of CMP.ov.cadences) { const x = Math.round(ovX(c.q)); g2.fillStyle = 'rgba(178, 58, 57, .35)'; g2.fillRect(x, 0, 1.5, h); }
    g2.fillStyle = 'rgba(11,11,11,.35)';
    for (const q of CMP.ov.phrases) { const x = Math.round(ovX(q)); for (let y = 0; y < h; y += 8) g2.fillRect(x, y, 1.5, 4); }
  }
  g2.fillStyle = COLOR.text2; g2.font = '10px "Hiragino Sans", sans-serif'; g2.textBaseline = 'top';
  g2.fillText(label, KEYW + 6, 2);
  return { g2, w, h, yv };
}
function ovEnd(f) {
  const { g2, w, h } = f;
  g2.restore();
  g2.fillStyle = COLOR.grid; g2.fillRect(KEYW - 1, 0, 1, h);
  if (CMP.hover != null && CMP.ov) {
    const x = ovX(CMP.ov.beats[CMP.hover]);
    if (x >= KEYW && x <= w) { g2.fillStyle = 'rgba(11,11,11,.5)'; g2.fillRect(Math.round(x), 0, 1, h); }
  }
}
function ovMetric(m) { return m === 'tempo' ? $('ov-tempo').value : (m === 'dev' || m === 'vz') ? m + $('ov-notes').value : m; }
// 表示している演奏の、拍ごとの [平均, 標準偏差, 数]
function ovStats(key) {
  const d = CMP.ov, vis = d.performances.filter((p) => CMP.vis.has(p.name));
  return d.beats.map((_, j) => {
    const v = vis.map((p) => p[key][j]).filter((x) => x != null);
    if (!v.length) return null;
    const m = v.reduce((a, b) => a + b, 0) / v.length;
    return [m, v.length > 1 ? Math.sqrt(v.reduce((a, b) => a + (b - m) ** 2, 0) / (v.length - 1)) : null, v.length];
  });
}
function ovRender() {
  const d = CMP.ov;
  const ruler = $('ov-ruler');
  const dpr = window.devicePixelRatio || 1, w = ruler.clientWidth, h = ruler.clientHeight;
  if (ruler.width !== Math.round(w * dpr) || ruler.height !== Math.round(h * dpr)) { ruler.width = Math.round(w * dpr); ruler.height = Math.round(h * dpr); }
  const rg = ruler.getContext('2d');
  rg.setTransform(dpr, 0, 0, dpr, 0, 0);
  rg.fillStyle = '#fff'; rg.fillRect(0, 0, w, h);
  if (!d) { for (const cv of document.querySelectorAll('#ov-wrap canvas[data-m]')) ovFrame(cv, '', 0, 0, false).g2.restore(); return; }
  rg.save(); rg.beginPath(); rg.rect(KEYW, 0, w - KEYW, h); rg.clip();
  rg.font = '10px "Hiragino Sans", sans-serif'; rg.textBaseline = 'middle';
  let lastX = -1e9;
  for (const m of d.bars) {
    const x = Math.round(ovX(m.q));
    if (x < KEYW || x > w) continue;
    rg.fillStyle = 'rgba(98, 80, 214, .5)'; rg.fillRect(x, h - 6, 1, 6);
    if (x - lastX < 26) continue;
    lastX = x; rg.fillStyle = COLOR.score; rg.fillText(String(m.n), x + 3, h / 2 - 2);
  }
  rg.font = '600 9px "Hiragino Sans", sans-serif';
  for (const c of d.cadences) { const x = ovX(c.q); if (x >= KEYW && x <= w) { rg.fillStyle = '#b23a39'; rg.fillText(c.type, x + 2, h - 6); } }
  rg.restore();
  rg.fillStyle = COLOR.text2; rg.font = '10px "Hiragino Sans", sans-serif'; rg.textBaseline = 'middle'; rg.fillText('小節', 6, h / 2);
  rg.fillStyle = COLOR.grid; rg.fillRect(0, h - 1, w, 1);
  const vis = d.performances.filter((p) => CMP.vis.has(p.name));
  for (const cv of document.querySelectorAll('#ov-wrap canvas[data-m]')) {
    const key = ovMetric(cv.dataset.m), st = ovStats(key);
    const vals = vis.flatMap((p) => p[key]).filter((x) => x != null);
    let lo = 0, hi = 1;
    if (vals.length) {
      if (SYMMETRIC.has(key)) { const m = Math.max(key.startsWith('stretch') ? 10 : key.startsWith('dev') ? 30 : key.startsWith('vz') ? 1.5 : 5, quantile(vals.map(Math.abs), 0.985) * 1.1); lo = -m; hi = m; }
      else { lo = quantile(vals, 0.01); hi = quantile(vals, 0.99); const pad = Math.max(2, (hi - lo) * 0.12); lo -= pad; hi += pad; }
    }
    const f = ovFrame(cv, OV_LABEL[key.replace('_m', '')] + (key.endsWith('_m') ? '・旋律の音だけ' : ''), lo, hi, SYMMETRIC.has(key)), g2 = f.g2;
    const line = (arr, color, wd, dash, alpha) => {
      g2.strokeStyle = color; g2.lineWidth = wd; g2.setLineDash(dash); g2.globalAlpha = alpha; g2.lineJoin = 'round';
      g2.beginPath(); let started = false;
      for (let j = 0; j < arr.length; j++) {
        const v = arr[j], x = ovX(d.beats[j]);
        if (v == null) { started = false; continue; }
        if (x < KEYW - 60 || x > f.w + 60) { started = false; continue; }
        started ? g2.lineTo(x, f.yv(v)) : g2.moveTo(x, f.yv(v)); started = true;
      }
      g2.stroke(); g2.setLineDash([]); g2.globalAlpha = 1;
    };
    if ($('ov-mean').checked && vis.length > 1) {   // 標準偏差の帯(2 演奏以上の拍が続く所ごと)
      g2.fillStyle = 'rgba(82, 81, 78, .16)';
      let run = [];
      const flush = () => {
        if (run.length > 1) {
          g2.beginPath();
          run.forEach((r, i) => { const x = ovX(d.beats[r[0]]); i ? g2.lineTo(x, f.yv(r[1] + r[2])) : g2.moveTo(x, f.yv(r[1] + r[2])); });
          for (let i = run.length - 1; i >= 0; i--) g2.lineTo(ovX(d.beats[run[i][0]]), f.yv(run[i][1] - run[i][2]));
          g2.closePath(); g2.fill();
        }
        run = [];
      };
      st.forEach((s, j) => { if (s && s[1] != null) run.push([j, s[0], s[1]]); else flush(); });
      flush();
    }
    if ($('ov-lines').checked) for (const p of vis) line(p[key], perfColor(p), 1.3, perfDash(p), vis.length > 4 ? 0.7 : 0.9);
    if ($('ov-mean').checked && vis.length) line(st.map((s) => (s ? s[0] : null)), '#0b0b0b', 2.2, [], 1);
    if (!vals.length) { g2.fillStyle = COLOR.text2; g2.font = '11px "Hiragino Sans", sans-serif'; g2.fillText('値がありません(演奏を選んでください)', KEYW + 12, f.h / 2); }
    ovEnd(f);
  }
}
function ovHover(e) {
  const cv = e.currentTarget, r = cv.getBoundingClientRect(), x = e.clientX - r.left;
  if (!CMP.ov || x < KEYW) return;
  const b = ovB(x), bs = CMP.ov.beats;
  let lo = 0, hi = bs.length - 1;
  while (hi - lo > 1) { const m = (lo + hi) >> 1; if (bs[m] <= b) lo = m; else hi = m; }
  const j = Math.abs(bs[lo] - b) <= Math.abs(bs[hi] - b) ? lo : hi;
  if (j !== CMP.hover) { CMP.hover = j; ovDraw(); }
  const key = cv.dataset.m ? ovMetric(cv.dataset.m) : null;
  if (!key) return;
  const fmtv = (v) => (v == null ? '-' : (+v).toFixed(key.startsWith('vz') ? 2 : 1));
  const vis = CMP.ov.performances.filter((p) => CMP.vis.has(p.name));
  const st = ovStats(key)[j];
  status(`拍 ${bs[j]}(${barAt(bs[j])} 小節)${OV_LABEL[key.replace('_m', '')].split('(')[0]}: ` +
    vis.map((p) => `${p.name.slice(CMP.ov.piece.length + 1)} ${fmtv(p[key][j])}`).join(' / ') +
    (st ? ` | 平均 ${fmtv(st[0])}${st[1] != null ? ` ± ${fmtv(st[1])}(標準偏差)` : ''}` : ''));
}
let ovDrag = null;
for (const cv of document.querySelectorAll('#ov-wrap canvas')) {
  cv.addEventListener('pointerdown', (e) => { ovDrag = { x: e.clientX, b0: CMP.b0 }; cv.setPointerCapture(e.pointerId); cv.style.cursor = 'grabbing'; });
  cv.addEventListener('pointermove', (e) => {
    if (ovDrag) { CMP.b0 = ovDrag.b0 - (e.clientX - ovDrag.x) / CMP.ppb; ovClamp(); ovDraw(); return; }
    ovHover(e);
  });
  cv.addEventListener('pointerup', () => { ovDrag = null; cv.style.cursor = ''; });
  cv.addEventListener('pointerleave', () => { if (CMP.hover != null && !ovDrag) { CMP.hover = null; ovDraw(); } });
  cv.addEventListener('wheel', (e) => {
    e.preventDefault();
    const x = e.clientX - cv.getBoundingClientRect().left;
    if (e.ctrlKey || e.metaKey) { ovZoom(Math.exp(-e.deltaY * 0.01), x); return; }
    CMP.b0 += (Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY) / CMP.ppb; ovClamp(); ovDraw();
  }, { passive: false });
}
$('ov-zoom-in').onclick = () => ovZoom(1.5);
$('ov-zoom-out').onclick = () => ovZoom(1 / 1.5);
$('ov-fit').onclick = () => { ovFit(); ovDraw(); };
for (const id of ['ov-tempo', 'ov-notes', 'ov-lines', 'ov-mean', 'ov-struct']) $(id).onchange = ovDraw;

// ---- 分析
async function loadAnalysis() {
  if (CMP.an && CMP.an.piece === CMP.piece) { anSetup(false); return; }
  const seq = ++CMP.anReq;
  status('読み込み中…(位置ごとの集計)');
  try {
    const d = await api('/api/analysis?piece=' + encodeURIComponent(CMP.piece));
    if (seq !== CMP.anReq) return;
    CMP.an = d; anSetup(true);
    status(`${d.piece}: ${d.performances.length} 演奏。箱 = 第 1〜3 四分位、線 = 中央値、◆ = 平均、ひげ = 1.5 × 四分位範囲の内側。箱にマウスを重ねると数を出します`);
  } catch (err) { if (seq === CMP.anReq) { CMP.an = null; $('an-note').textContent = err.message; anDraw(); status('分析を作れませんでした: ' + err.message); } }
}
const AN_GROUP_NOTE = {
  cadence: '終止のまわり: 前8 = 次の終止の 4〜8 拍前、前4 = 2〜4、前2 = 1〜2、前1 = 1 拍以内、到着、後 = 前の終止からの拍。遠い = 次の終止まで 8 拍より先かつ前の終止から 4 拍より後。' +
           '曲末の終止(最後の出来事から 4 拍以内)とその 8 拍前からは除く。終止は note_table の列(和声の自動分析か人が直した分析。人の確かめが前提)',
  phrase: '句: 句の頭 = 句の始まりの位置の音、句の終わりの手前 = 次の句の頭の 1 拍以内、句の中 = それ以外。句は note_table の列(自動の推定か人が直したもの)',
  bar: '小節・拍: 小節の頭、拍の頭(小節の頭以外の整数の拍)、拍の裏(四分音符で数える近似)',
  chord: '和音の中の位置: 同時に始まる音の中での位置(単音・最高音・内声・最低音。note_table の chord_role)',
  function: '和声の機能: 音の位置の和音の機能(T 主・S 下属・D 属。note_table の function)',
};
function anSetup(fresh) {
  const d = CMP.an;
  if (fresh) {
    const gs = Object.keys(d.groups), cur = $('an-group').value;
    $('an-group').innerHTML = gs.map((g) => `<option value="${g}">${escapeHtml(d.groups[g].label)}</option>`).join('');
    if (gs.includes(cur)) $('an-group').value = cur;
    $('an-legend').innerHTML = d.performances.map((p) => `<span title="${escapeHtml(p.name)}" style="display:inline-flex;align-items:center;gap:3px"><i class="sw" style="width:14px;height:9px;margin:0;background:${perfColor(p)}22;border:1.5px ${perfDash(p).length ? 'dashed' : 'solid'} ${perfColor(p)}"></i>${escapeHtml(p.name.slice(d.piece.length + 1))}</span>`).join(' ');
  }
  anNote();
  anResize();
}
function anNote() {
  const d = CMP.an;
  if (!d) return;
  const ex = d.performances.filter((p) => p.excluded);
  $('an-note').textContent = `基準の楽譜 ${d.ref}${ex.length ? `。楽譜の版が違うため除いた音 ${ex.map((p) => p.name.slice(d.piece.length + 1) + ' ' + p.excluded).join('・')}` : ''}。 ` +
    `範囲: 今開いている曲(${d.piece})の全演奏。全曲の集計は docs/performance/deviation_analysis.md(scripts/performance/analyze_deviation.py)。 ` + (AN_GROUP_NOTE[$('an-group').value] || '');
}
function anResize() { anDraw(); }
function anCanvas(id, h) {
  const cv = $(id), dpr = window.devicePixelRatio || 1, w = cv.clientWidth;
  if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(h * dpr)) { cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr); }
  const g2 = cv.getContext('2d');
  g2.setTransform(dpr, 0, 0, dpr, 0, 0);
  g2.fillStyle = '#fff'; g2.fillRect(0, 0, w, h);
  return { g2, w, h };
}
const AN_BOXES = [];
function anDraw() {
  anBoxes();
  anScatter();
}
// 箱ひげ: 区分ごとに、演奏ごとの箱を並べる(色 = 奏者、枠の線 = 解釈)
function anBoxes() {
  const { g2, w, h } = anCanvas('an-box', 330);
  AN_BOXES.length = 0;
  const d = CMP.an;
  g2.font = '12px "Hiragino Sans", sans-serif'; g2.textBaseline = 'middle';
  if (!d) { g2.fillStyle = COLOR.text2; g2.fillText('曲を選んでください。', 20, h / 2); return; }
  const grp = $('an-group').value, metric = $('an-metric').value, cats = d.groups[grp].cats, st = d.stats[grp][metric];
  const L = 56, R = 12, T = 12, B = 44;
  const all = cats.flatMap((c) => Object.values(st[c] || {}));
  if (!all.length) { g2.fillStyle = COLOR.text2; g2.fillText('この区分・指標の値がありません(終止・句などの列が空の曲)', L, h / 2); return; }
  let lo = Math.min(...all.map((b) => b.lo), 0), hi = Math.max(...all.map((b) => b.hi), 0);
  const pad = (hi - lo) * 0.06 || 1; lo -= pad; hi += pad;
  const y = (v) => T + (h - T - B) * (1 - (v - lo) / (hi - lo));
  const step = niceStep(hi - lo, 6);
  g2.font = '10px "Hiragino Sans", sans-serif';
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) {
    g2.fillStyle = Math.abs(v) < 1e-9 ? '#b9b8b2' : COLOR.grid; g2.fillRect(L, Math.round(y(v)), w - L - R, 1);
    g2.fillStyle = COLOR.text2; g2.textAlign = 'right'; g2.fillText(String(+v.toFixed(2)), L - 6, y(v));
  }
  g2.textAlign = 'left'; g2.save(); g2.translate(12, T + (h - T - B) / 2); g2.rotate(-Math.PI / 2); g2.textAlign = 'center';
  g2.fillStyle = COLOR.text2; g2.fillText({ stretch: '音の間の伸び縮み', tempo_rel: '局所テンポ(相対)', dev: 'timing_dev (ms)', vz: 'velocity_z' }[metric], 0, 0); g2.restore();
  const cw = (w - L - R) / cats.length, perfs = d.performances, bw = Math.min(26, cw / (perfs.length + 1) * 0.8);
  cats.forEach((c, i) => {
    const x0 = L + cw * i;
    if (i % 2) { g2.fillStyle = '#f7f6f3'; g2.fillRect(x0, T, cw, h - T - B); }
  });
  g2.fillStyle = '#b9b8b2'; if (lo < 0 && hi > 0) g2.fillRect(L, Math.round(y(0)), w - L - R, 1);
  cats.forEach((c, i) => {
    const x0 = L + cw * i, n = perfs.filter((p) => (st[c] || {})[p.name]);
    n.forEach((p, k) => {
      const b = st[c][p.name], cx = x0 + cw * (k + 1) / (n.length + 1), col = perfColor(p);
      g2.strokeStyle = col; g2.lineWidth = 1.4; g2.setLineDash(perfDash(p).length ? [4, 2] : []);
      g2.beginPath(); g2.moveTo(cx, y(b.lo)); g2.lineTo(cx, y(b.q1)); g2.moveTo(cx, y(b.q3)); g2.lineTo(cx, y(b.hi));
      g2.moveTo(cx - bw / 4, y(b.lo)); g2.lineTo(cx + bw / 4, y(b.lo)); g2.moveTo(cx - bw / 4, y(b.hi)); g2.lineTo(cx + bw / 4, y(b.hi)); g2.stroke();
      g2.fillStyle = col + '2e'; g2.fillRect(cx - bw / 2, y(b.q3), bw, Math.max(1, y(b.q1) - y(b.q3)));
      g2.strokeRect(cx - bw / 2, y(b.q3), bw, Math.max(1, y(b.q1) - y(b.q3))); g2.setLineDash([]);
      g2.strokeStyle = '#0b0b0b'; g2.lineWidth = 2; g2.beginPath(); g2.moveTo(cx - bw / 2, y(b.med)); g2.lineTo(cx + bw / 2, y(b.med)); g2.stroke();
      g2.fillStyle = '#0b0b0b'; g2.beginPath(); const my = y(b.mean); g2.moveTo(cx, my - 3); g2.lineTo(cx + 3, my); g2.lineTo(cx, my + 3); g2.lineTo(cx - 3, my); g2.fill();
      AN_BOXES.push(dict_box(cx - bw / 2, cx + bw / 2, y(b.q3), y(b.q1), c, p, b));
    });
    g2.fillStyle = COLOR.text; g2.font = '12px "Hiragino Sans", sans-serif'; g2.textAlign = 'center'; g2.textBaseline = 'middle';
    g2.fillText(c, x0 + cw / 2, h - B + 14);
    const ns = n.map((p) => st[c][p.name].n);
    g2.fillStyle = COLOR.text2; g2.font = '10px "Hiragino Sans", sans-serif';
    g2.fillText(ns.length ? `n=${Math.min(...ns)}${Math.max(...ns) !== Math.min(...ns) ? '〜' + Math.max(...ns) : ''}` : 'n=0', x0 + cw / 2, h - B + 30);
  });
  g2.textAlign = 'left';
}
const dict_box = (x0, x1, y0, y1, cat, perf, b) => ({ x0, x1, y0: Math.min(y0, y1) - 6, y1: Math.max(y0, y1) + 6, cat, perf, b });
$('an-box').addEventListener('pointermove', (e) => {
  const r = e.currentTarget.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
  const h = AN_BOXES.find((b) => x >= b.x0 && x <= b.x1 && y >= b.y0 && y <= b.y1);
  if (h) status(`${h.perf.name} ${h.cat}: n=${h.b.n} 中央値 ${h.b.med} 平均 ${h.b.mean} 四分位 [${h.b.q1}, ${h.b.q3}] ひげ [${h.b.lo}, ${h.b.hi}] 外れ値 ${h.b.out}`);
});
$('an-group').onchange = () => { anNote(); anDraw(); };
$('an-metric').onchange = anDraw;

// IDyOM との関係: 左に楽譜の IC(またはエントロピー)と演奏のずれの散布図(この曲の演奏、点 = 音)、右に T52 の回帰の係数(曲ごと)
const AN_COL = { ic: 0, entropy: 6 }, AN_Y = { dev: 1, vz: 2, stretch: 3 };
const AN_Y_LABEL = { dev: 'timing_dev (ms)', vz: 'velocity_z', stretch: '音の間の伸び縮み' };
function anScatter() {
  const I = CMP.an && CMP.an.idyom;
  const line = $('an-line').value, xs = $('an-x').value, ys = $('an-y').value;
  $('an-idy-note').textContent = '';
  const sc = anCanvas('an-scatter', 330), fo = anCanvas('an-forest', 330);
  const g2 = sc.g2;
  g2.font = '12px "Hiragino Sans", sans-serif'; g2.textBaseline = 'middle';
  if (!CMP.an) { g2.fillStyle = COLOR.text2; g2.fillText('曲を選んでください。', 20, sc.h / 2); return; }
  const pts = I.available ? I.points[line].filter((p) => p[AN_Y[ys]] != null && p[AN_COL[xs]] != null) : [];
  if (!pts.length) {
    g2.fillStyle = COLOR.text2; g2.fillText('散布図なし: ' + (I.available ? 'この流れの点がありません' : I.reason), 20, sc.h / 2);
  } else {
    const L = 56, R = 12, T = 22, B = 36, w = sc.w, h = sc.h;
    const X = pts.map((p) => p[AN_COL[xs]]), Y = pts.map((p) => p[AN_Y[ys]]);
    const xlo = Math.min(...X), xhi = Math.max(...X) + 0.01;
    let ylo = quantile(Y, 0.01), yhi = quantile(Y, 0.99);
    const pd = (yhi - ylo) * 0.1 || 1; ylo -= pd; yhi += pd;
    const px = (v) => L + (w - L - R) * (v - xlo) / (xhi - xlo), py = (v) => T + (h - T - B) * (1 - (Math.max(ylo, Math.min(yhi, v)) - ylo) / (yhi - ylo));
    g2.font = '10px "Hiragino Sans", sans-serif';
    const ystep = niceStep(yhi - ylo, 5);
    for (let v = Math.ceil(ylo / ystep) * ystep; v <= yhi; v += ystep) {
      g2.fillStyle = Math.abs(v) < 1e-9 ? '#b9b8b2' : COLOR.grid; g2.fillRect(L, Math.round(py(v)), w - L - R, 1);
      g2.fillStyle = COLOR.text2; g2.textAlign = 'right'; g2.fillText(String(+v.toFixed(2)), L - 6, py(v));
    }
    const xstep = niceStep(xhi - xlo, 6);
    g2.textAlign = 'center';
    for (let v = Math.ceil(xlo / xstep) * xstep; v <= xhi; v += xstep) { g2.fillStyle = COLOR.text2; g2.fillText(String(+v.toFixed(2)), px(v), h - B + 12); }
    g2.fillStyle = COLOR.text; g2.font = '11px "Hiragino Sans", sans-serif';
    g2.fillText(`楽譜の${line === 'melody' ? '旋律' : 'バス'}の ${xs === 'ic' ? 'IC' : 'エントロピー'}(bit)`, L + (w - L - R) / 2, h - 8);
    g2.textAlign = 'left'; g2.fillText(AN_Y_LABEL[ys] + `(${CMP.piece} の ${I.performances.length} 演奏、点 = 音 ${pts.length})`, L, 10);
    const perfs = CMP.an.performances;
    pts.forEach((p, i) => { g2.fillStyle = (PLAYER_COLOR[perfs[p[4]].player] || '#6250d6') + '66'; g2.beginPath(); g2.arc(px(X[i]), py(Y[i]), 2.6, 0, 6.2832); g2.fill(); });
    // 単純な直線(最小二乗。演奏・位置・音価は考慮しない)
    const n = X.length, mx = X.reduce((a, b) => a + b, 0) / n, my = Y.reduce((a, b) => a + b, 0) / n;
    let sxy = 0, sxx = 0;
    X.forEach((x, i) => { sxy += (x - mx) * (Y[i] - my); sxx += (x - mx) ** 2; });
    if (sxx > 0) {
      const b = sxy / sxx, a = my - b * mx;
      g2.strokeStyle = '#0b0b0b'; g2.lineWidth = 2; g2.beginPath(); g2.moveTo(px(xlo), py(a + b * xlo)); g2.lineTo(px(xhi), py(a + b * xhi)); g2.stroke();
      $('an-idy-note').textContent = `この曲の単純な直線(最小二乗): 傾き ${b.toFixed(3)} ${AN_Y_LABEL[ys].replace(/ \(.*/, '')}/bit。演奏・位置・音価を考慮しない目安(係数は右の T52 の回帰)。`;
    }
    g2.textAlign = 'left';
  }
  anForest(fo, line, xs, ys);
}
function anForest(fo, line, xs, ys) {
  const { g2, w, h } = fo, I = CMP.an.idyom;
  g2.font = '12px "Hiragino Sans", sans-serif'; g2.textBaseline = 'middle'; g2.textAlign = 'left';
  const P = ys === 'vz' ? 'P2' : 'P1', yname = { dev: 'timing_dev_ms', stretch: 'ioi_stretch_local', vz: 'velocity_z' }[ys], ctl = $('an-ctl').value;
  const label = `${P}${xs === 'entropy' ? '(エントロピー)' : ''} ${line}${ctl}`;
  const m = (I.models || []).find((x) => x.label === label && x.y === yname);
  if (!(I.models || []).length) {
    g2.fillStyle = COLOR.text2; g2.fillText('T52 の回帰の結果なし(regress.json がありません。', 16, h / 2 - 8);
    g2.fillText('scripts/performance/idyom_performance.py regress で作る)', 16, h / 2 + 10); return;
  }
  if (!m) { g2.fillStyle = COLOR.text2; g2.fillText(`T52 の回帰にこの組み合わせはありません(${label} / ${yname})`, 16, h / 2); return; }
  const rows = [['全体(5 曲)', m.all.coef, m.all.lo, m.all.hi, m.all.n, false]].concat(
    Object.entries(m.per_piece).map(([p, v]) => [p.replace('bac-', ''), v.coef, v.lo, v.hi, v.n, p === CMP.piece]));
  const L = 92, R = 14, T = 34, B = 34, rh = (h - T - B) / rows.length;
  const lo = Math.min(...rows.map((r) => r[2]), 0), hi = Math.max(...rows.map((r) => r[3]), 0), pd = (hi - lo) * 0.08 || 1;
  const px = (v) => L + (w - L - R) * (v - (lo - pd)) / (hi - lo + 2 * pd);
  g2.fillStyle = COLOR.text; g2.font = '11px "Hiragino Sans", sans-serif';
  g2.fillText(`T52 の回帰の係数(${AN_Y_LABEL[ys].replace(/ \(.*/, '')}/bit、95% 区間。${ctl ? '位置・音価なし' : '位置・音価・演奏の固定効果入り'})`, 10, 10);
  g2.fillStyle = COLOR.text2; g2.font = '10px "Hiragino Sans", sans-serif';
  g2.fillText(`${label} ・ 曲 × 小節のクラスター頑健 ・ ${(CMP.an.idyom.regress.created || '').slice(0, 10)} の結果`, 10, 24);
  const xstep = niceStep(hi - lo + 2 * pd, 4); g2.textAlign = 'center';
  for (let v = Math.ceil((lo - pd) / xstep) * xstep; v <= hi + pd; v += xstep) {
    g2.fillStyle = Math.abs(v) < 1e-9 ? '#8a8983' : COLOR.grid; g2.fillRect(Math.round(px(v)), T, 1, h - T - B);
    g2.fillStyle = COLOR.text2; g2.fillText(String(+v.toFixed(2)), px(v), h - B + 12);
  }
  rows.forEach((r, i) => {
    const yy = T + rh * (i + 0.5), cur = r[5], col = i === 0 ? '#0b0b0b' : cur ? '#eb6834' : '#2a78d6';
    g2.textAlign = 'right'; g2.fillStyle = cur ? '#eb6834' : COLOR.text; g2.font = (cur ? '600 ' : '') + '11px "Hiragino Sans", sans-serif';
    g2.fillText(r[0], L - 8, yy);
    g2.strokeStyle = col; g2.lineWidth = 2; g2.beginPath(); g2.moveTo(px(r[2]), yy); g2.lineTo(px(r[3]), yy); g2.stroke();
    g2.fillStyle = col; g2.beginPath(); g2.arc(px(r[1]), yy, i === 0 ? 5 : 4, 0, 6.2832); g2.fill();
    g2.textAlign = 'left'; g2.font = '10px "Hiragino Sans", sans-serif'; g2.fillStyle = COLOR.text2;
    g2.fillText(`${r[1] >= 0 ? '+' : ''}${r[1].toFixed(2)}`, Math.min(px(r[3]) + 6, w - 40), yy - 9);
    if (i === 0) { g2.fillRect(L - 4, yy + rh / 2, w - L - R + 4, 0); }
  });
  g2.textAlign = 'left'; g2.fillStyle = COLOR.text2;
  g2.fillText('橙 = 今開いている曲。区間が 0 をまたぐ所は、向きを言えない', 10, h - 6);
}
for (const id of ['an-line', 'an-x', 'an-y', 'an-ctl']) $(id).onchange = anDraw;
window.addEventListener('resize', () => { if (CMP.tab === 'overlay') { ovClamp(); ovDraw(); } else if (CMP.tab === 'analysis') anDraw(); });

// ---- 起動時の URL(?view=overlay&piece=...)
(function startCompare() {
  const u = new URLSearchParams(location.search), v = u.get('view');
  if (v === 'overlay' || v === 'analysis') { CMP.piece = u.get('piece') || ''; showTab(v); }
})();
