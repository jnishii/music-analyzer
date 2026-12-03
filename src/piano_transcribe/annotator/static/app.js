// 採譜の確認・修正: ピアノロールと録音波形の表示・編集、録音と MIDI の再生、再調整、
// 楽譜との照合(違いの一覧・補正の提案・判定、元の楽譜と書き起こした楽譜の表示)、保存
'use strict';

const $ = (id) => document.getElementById(id);
const LO = 21, HI = 108;            // ピアノの音域
const KEYW = 46, RULER = 22, WAVE = 72, PEDAL = 26;
const PEDAL_Y = RULER + WAVE, TOP = PEDAL_Y + PEDAL;   // TOP より上が目盛り・波形・ペダルの帯
const COLOR = { model: '#2a78d6', user: '#eb6834', cand: '#1baf7a', score: '#6250d6', muted: '#8a8983', weak: '#e34948',
                text: '#0b0b0b', text2: '#52514e', grid: '#e9e8e4', black: '#f1f0ec', surface: '#fcfcfb' };
const NAMES = ['C', 'C#', 'D', 'Eb', 'E', 'F', 'F#', 'G', 'G#', 'A', 'Bb', 'B'];
const pitchName = (p) => NAMES[p % 12] + (Math.floor(p / 12) - 1);
const isBlack = (p) => [1, 3, 6, 8, 10].includes(p % 12);

// ---- 状態
const S = {
  name: null, duration: 0,
  notes: [], candidates: [], deleted: [], pedal: [],
  sel: new Set(), cursor: 0,
  pedalSel: null,      // 選んだペダルの区間(S.pedal の添字)。音の選択(sel)と同時には持たない
  pedalRefine: false,  // モデルのペダルの出力があり、ペダルを再調整できるか
  view: { t0: 0, pps: 120, y0: 0, rowH: 10 },
  undo: [], redo: [], dirty: false, nextId: 1,
  roll: null, audioBuf: null,
  showRoll: true, showCand: false,
  // 楽譜との照合
  score: false, diffs: [], judg: {}, judgHist: [], measures: [], active: null, ghost: null, peaks: null,
  savedMtime: null,  // 読み込んだ(保存した)ときの project.json の更新時刻。保存のときに送り返す
};

const canvas = $('roll');
const ctx2 = canvas.getContext('2d');
let W = 0, H = 0;

function status(msg) { $('status').textContent = msg; }
// 保存の状態: S.dirty = project.json に書いていない変更、S.midiStale = 最後に明示保存した MIDI より新しい変更
//   S.autoAt = 自動保存した時刻、S.autoStopped = 自動保存を止めている(別の画面で保存されていたとき。明示の保存で再開)
function setDirty(v) {
  S.dirty = v;
  if (v) { S.midiStale = true; S.editSeq = (S.editSeq || 0) + 1; scheduleAutosave(); }
  updateSaveState();
}
function updateSaveState() {
  const el = $('dirty');
  const t = S.autoStopped ? '自動保存を止めています(別の画面で保存されています。⌘S で保存)'
    : S.dirty ? '保存していない変更'
    : S.autoAt && S.midiStale ? `自動保存済み ${S.autoAt}(MIDI は未保存)`
    : S.autoAt ? `自動保存済み ${S.autoAt}` : '';
  el.textContent = t ? ' ' + t : '';
  el.classList.toggle('on', S.dirty || S.autoStopped);
  updateViewerLink();
  el.title = S.midiStale ? 'project.json の自動保存では MIDI は書き出されません。⌘S で MIDI も保存します' : '';
}
// 編集の後、操作がなければ project.json だけを保存する(MIDI と .bak は作らない)。待ち時間は
// localStorage の autosaveMs(ミリ秒)で変えられる(検査用)。0 以下なら自動保存しない
const autosaveMs = () => { const v = parseInt(localStorage.getItem('autosaveMs'), 10); return Number.isFinite(v) ? v : 5000; };
let autosaveTimer = null, saving = false;
function scheduleAutosave() {
  clearTimeout(autosaveTimer);
  if (!S.name || S.autoStopped || autosaveMs() <= 0) return;
  autosaveTimer = setTimeout(autosave, autosaveMs());
}
function projectBody() {
  // 違いごとの判定と、そのときの違いの一覧も残す(採譜の誤りか演奏の違いかの記録)
  return { notes: S.notes, candidates: S.candidates, deleted: S.deleted, pedal: S.pedal, judgments: S.judg, judgments_history: S.judgHist,
           onset_checks: S.onsetChecks,
           diffs: S.diffs.map((d) => ({ key: d.key, kind: d.kind, measure: d.measure, beat: d.beat, desc: d.desc,
                                        reason: d.reason, judgment: (S.judg[d.key] || {}).status || null })) };
}
async function autosave() {
  if (!S.name || !S.dirty || S.autoStopped) return;
  if (saving) { scheduleAutosave(); return; }
  saving = true;
  const name = S.name, seq = S.editSeq;
  try {
    const r = await fetch(`/api/projects/${encodeURIComponent(name)}/save`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ...projectBody(), auto: true, base_mtime: S.savedMtime }) });
    if (name !== S.name) return;   // 保存の間に別のプロジェクトへ移った
    if (r.status === 409) {
      S.autoStopped = true; updateSaveState();
      status('別の画面で保存されているため、自動保存を止めました。⌘S で保存すると再開します。');
      return;
    }
    const j = await (await ensureOk(r)).json();
    S.savedMtime = j.saved_mtime;
    S.meta = { ...S.meta, edits: j.edits || undefined };
    S.autoAt = j.saved_at.slice(11, 16);
    if (S.editSeq === seq) S.dirty = false;   // 送っている間に編集が増えていれば、まだ保存していない変更がある
    updateSaveState(); updatePanel();
    if (S.dirty) scheduleAutosave();
  } catch (err) { status('自動保存に失敗しました: ' + err.message); }
  finally { saving = false; }
}

async function api(path, opts = {}) {
  return ensureOk(await fetch(path, opts));
}

async function ensureOk(r) {
  if (!r.ok) {
    let msg = r.statusText;
    try { msg = (await r.json()).error || msg; } catch (e) { /* 本文なし */ }
    throw new Error(msg);
  }
  return r;
}

// ---- 書き出し先にファイルがあるとき(409)の確認
// サーバーは、書き出し先にファイルがある・別の画面で保存されているとき 409 と
// {error, exists: {path, size, mtime}, suggestion} を返す。sendChecked はそれを確かめて送り直す。
//   send(o): 要求を送って fetch の Response を返す関数。o は {}(最初)、{overwrite: true}(上書き)、
//            {rename: 別名のパス}(別名で保存)のどれか。上書きは JSON の本文なら "overwrite": true、
//            生のバイト列なら ?overwrite=1 を付けて送る
//   labels:  出す選択肢と文言。既定は 別名で保存 / 上書き / やめる(suggestion がなければ別名は出さない)
//   onCancel(info): やめたときに呼ぶ(info は 409 の本文)
// 戻り値: 成功した Response(409 以外の失敗は例外)。やめたら null
// 例: const r = await sendChecked((o) => fetch(url, { method: 'POST', body: JSON.stringify({ ...body, ...o }) }));
async function sendChecked(send, { title, labels, onCancel } = {}) {
  let r = await send({});
  while (r.status === 409) {
    const info = await r.json();
    const choice = await askConflict(info, title, labels);
    if (choice === 'cancel') { if (onCancel) await onCancel(info); return null; }
    r = await send(choice === 'overwrite' ? { overwrite: true } : { rename: info.suggestion });
  }
  return ensureOk(r);
}

const fmtSize = (n) => n == null ? '' : n < 1024 ? `${n} B` : n < 1048576 ? `${(n / 1024).toFixed(1)} KB` : `${(n / 1048576).toFixed(1)} MB`;
const fmtDate = (t) => t == null ? '' : new Date(t * 1000).toLocaleString('ja-JP');

// 確認の小さな画面。選んだもの('rename' / 'overwrite' / 'cancel')で解決する。Esc はやめる
function askConflict(info, title, labels) {
  labels = labels || { rename: '別名で保存', overwrite: '上書き', cancel: 'やめる' };
  const dlg = $('confirm');
  $('confirm-msg').textContent = title || info.error || 'ファイルがすでにあります';
  const ex = info.exists || {};
  const lines = [];
  if (title && info.error) lines.push(info.error);
  if (ex.path) lines.push(`${ex.path}(${fmtSize(ex.size)}、更新 ${fmtDate(ex.mtime)})`);
  if (info.suggestion && labels.rename) lines.push(`別名: ${info.suggestion}`);
  if (info.overwritable === false) lines.push('このアプリが書き出したファイルではないので、上書きはできません。');
  $('confirm-detail').textContent = lines.join('\n');
  const btns = $('confirm-buttons');
  btns.innerHTML = '';
  return new Promise((resolve) => {
    const done = (c) => { dlg.hidden = true; window.removeEventListener('keydown', onKey, true); resolve(c); };
    const onKey = (e) => {
      e.stopPropagation();   // 確認中は再生などの操作を受けない
      if (e.key === 'Escape') { e.preventDefault(); done('cancel'); }
    };
    for (const c of ['rename', 'overwrite', 'cancel']) {
      if (!labels[c] || (c === 'rename' && !info.suggestion)) continue;
      if (c === 'overwrite' && info.overwritable === false) continue;   // 元からあるファイルは上書きさせない
      const b = document.createElement('button');
      b.textContent = labels[c];
      b.dataset.choice = c;
      if (c === 'cancel') b.className = 'primary';
      b.onclick = () => done(c);
      btns.appendChild(b);
    }
    window.addEventListener('keydown', onKey, true);
    dlg.hidden = false;
    btns.lastChild.focus();
  });
}

// ---- ファイルの選択(/api/browse)。何を選ぶか(B.kind)を決めて開き、その種類のファイルだけを選べるようにする。
//   folder: 「開く」画面のフォルダにする。audio / score / midi: 「開く」画面の欄に入れる。set-score: 開いているプロジェクトの楽譜にする
const BROWSE_KEY = 'annotator.browseDir';
const joinPath = (dir, name) => dir.replace(/[\\/]$/, '') + (dir.includes('\\') && !dir.includes('/') ? '\\' : '/') + name;
const B = { kind: null, onKey: null };
const BROWSE_TITLE = { folder: '録音のあるフォルダを選ぶ', audio: '録音を選ぶ', score: '楽譜(MusicXML)を選ぶ', midi: '出発点の MIDI を選ぶ', 'set-score': 'このプロジェクトの楽譜を選ぶ' };
const fileKind = (k) => (k === 'set-score' ? 'score' : k);

async function browseTo(dir) {
  const err = $('browse-error');
  err.textContent = '';
  let d;
  try {
    d = await (await api('/api/browse' + (dir ? '?dir=' + encodeURIComponent(dir) : ''))).json();
  } catch (e) { err.textContent = e.message; return; }
  localStorage.setItem(BROWSE_KEY, d.dir);
  $('browse-dir').textContent = d.dir;
  $('browse-up').disabled = !d.parent;
  $('browse-up').onclick = () => browseTo(d.parent);
  const ul = $('browse-list');
  ul.innerHTML = '';
  const add = (cls, tag, name, extra, onclick) => {
    const li = document.createElement('li');
    if (!onclick) li.className = 'dim';
    else li.onclick = onclick;
    const t = document.createElement('span'); t.className = 'tag ' + cls; t.textContent = tag;
    const n = document.createElement('span'); n.className = 'fname'; n.textContent = name;
    li.append(t, n);
    for (const [c, txt] of extra) { const e = document.createElement('span'); e.className = c; e.textContent = txt; li.appendChild(e); }
    ul.appendChild(li);
  };
  for (const n of d.dirs) add('dir', 'フォルダ', n + '/', [], () => browseTo(joinPath(d.dir, n)));
  const TAG = { audio: '録音', score: '楽譜', midi: 'MIDI' };
  const want = fileKind(B.kind);
  // 選べる種類を先に、ほかの種類は薄く(選べない)
  const files = [...d.files.filter((f) => f.kind === want), ...d.files.filter((f) => f.kind !== want)];
  for (const f of files) {
    const extra = [['meta', `${fmtSize(f.size)}  ${fmtDate(f.mtime)}`]];
    if (f.project) extra.unshift(['proj', 'プロジェクト: ' + f.project]);
    add(f.kind, TAG[f.kind], f.name, extra, f.kind === want ? () => pickFile(joinPath(d.dir, f.name), f) : null);
  }
  if (!ul.children.length) add('', '', '(フォルダも、録音・楽譜・MIDI もありません)', [], null);
  ul.scrollTop = 0;
}

function pickFile(path, f) {
  const kind = B.kind;
  closeBrowse();
  if (kind === 'folder') { setOpenFolder(path); return; }
  if (kind === 'set-score') { setScore({ path }); return; }
  setPick(kind, path);
  if (kind === 'audio') OPEN.project = (f && f.project) || null;   // 同じ録音から作ったプロジェクトがあれば「開く」になる
  updateOpenButton();
}

function closeBrowse() {
  $('browse').hidden = true;
  if (B.onKey) { window.removeEventListener('keydown', B.onKey, true); B.onKey = null; }
}

async function openBrowse(kind, startDir) {
  B.kind = kind;
  $('browse-title').textContent = BROWSE_TITLE[kind];
  $('browse-upload').hidden = kind !== 'set-score';
  $('browse-pick-dir').hidden = kind !== 'folder';
  $('browse-path').value = '';
  B.onKey = (e) => {
    if (!$('confirm').hidden) return;
    e.stopPropagation();
    if (e.key === 'Escape') { e.preventDefault(); closeBrowse(); }
    if (e.key === 'Enter' && e.target.id === 'browse-path' && e.target.value.trim()) { e.preventDefault(); pickFile(e.target.value.trim()); }
  };
  window.addEventListener('keydown', B.onKey, true);
  $('browse').hidden = false;
  await browseTo(startDir || localStorage.getItem(BROWSE_KEY) || '');
  if ($('browse-error').textContent && localStorage.getItem(BROWSE_KEY)) {   // 覚えていたフォルダが消えていたら起点へ
    localStorage.removeItem(BROWSE_KEY);
    await browseTo('');
  }
}

// ---- 「開く」画面: 1 フォルダを選ぶ -> 2 中の録音・楽譜を自動で選ぶ(「変更…」で選び直す)-> 作る / 開く。下に最近のプロジェクト
let openOnKey = null;
const OPEN_DIR_KEY = 'annotator.openDir';
// audio / score / midi: 選んだファイルのパス(なければ '')。project: 選んだ録音から作ってあるプロジェクトの名前
const OPEN = { dir: '', audio: '', score: '', midi: '', project: null };

// 欄にはファイル名だけを出す(フォルダの外のファイルなら、その場所も小さく)。フルパスはマウスを重ねると出る
function setPick(kind, path) {
  OPEN[kind] = path || '';
  const el = $('open-' + kind);
  el.innerHTML = '';
  el.title = OPEN[kind];
  if (!OPEN[kind]) return;
  const parts = OPEN[kind].split(/[\\/]/);
  const dir = OPEN[kind].slice(0, OPEN[kind].length - parts[parts.length - 1].length).replace(/[\\/]$/, '');
  el.textContent = parts.pop();
  if (dir !== OPEN.dir) { const w = document.createElement('span'); w.className = 'where'; w.textContent = dir; el.appendChild(w); }
}

function updateOpenButton() {
  const b = $('btn-open-path');
  b.disabled = !OPEN.audio;
  // 出発点の MIDI を指定すると別のプロジェクトになるので、そのときは「作る」
  const existing = OPEN.project && !OPEN.midi;
  b.textContent = existing ? `開く(作ってあるプロジェクト「${OPEN.project}」)` : '作る(採譜を始める)';
}

// フォルダの中から、録音と楽譜を選ぶ。録音はフォルダと同じ名前のもの > 名前順の最初。
// 楽譜は録音と名前の頭が最も長く一致するもの。MIDI は選ばない(録音と同時に記録した MIDI などを、勝手に出発点にしない)
function autoPick(d) {
  const stem = (n) => n.replace(/\.[^.]+$/, '');
  const common = (x, y) => { let i = 0; while (i < x.length && i < y.length && x[i] === y[i]) i++; return i; };
  const base = d.dir.split(/[\\/]/).pop();
  const of = (k) => d.files.filter((f) => f.kind === k);
  const auds = of('audio'), scores = of('score'), midis = of('midi');
  const a = auds.find((f) => stem(f.name) === base) || auds[0] || null;
  const key = stem((a || { name: base }).name);
  const sc = scores.slice().sort((p, q) => common(stem(q.name), key) - common(stem(p.name), key))[0] || null;
  return { a, sc, auds, scores, midis };
}

async function setOpenFolder(dir) {
  const info = $('open-info');
  let d;
  try {
    d = await (await api('/api/browse?dir=' + encodeURIComponent(dir))).json();
  } catch (err) {
    info.innerHTML = '';
    const li = document.createElement('li'); li.className = 'warn'; li.textContent = err.message; info.appendChild(li);
    return;
  }
  localStorage.setItem(OPEN_DIR_KEY, d.dir);
  OPEN.dir = d.dir;
  $('open-dir').value = d.dir;
  const { a, sc, auds, scores, midis } = autoPick(d);
  setPick('audio', a ? joinPath(d.dir, a.name) : '');
  setPick('score', sc ? joinPath(d.dir, sc.name) : '');
  setPick('midi', '');
  OPEN.project = (a && a.project) || null;
  const lines = [];
  if (!a) lines.push(['warn', 'このフォルダには録音がありません。別のフォルダを選ぶか、録音の「変更…」で選んでください。']);
  if (auds.length > 1) lines.push(['', `録音はほかに ${auds.length - 1} 件あります(${auds.filter((f) => f !== a).map((f) => f.name).join('、')})。`]);
  if (scores.length > 1) lines.push(['', `楽譜はほかに ${scores.length - 1} 件あります(${scores.filter((f) => f !== sc).map((f) => f.name).join('、')})。`]);
  if (midis.length) lines.push(['', `MIDI(${midis.map((f) => f.name).join('、')})は選んでいません。それを直していくときは、出発点の MIDI の「選ぶ…」で選びます。`]);
  if (OPEN.project) lines.push(['proj', `この録音からはプロジェクト「${OPEN.project}」を作ってあります。開くと、その続きから作業できます。`]);
  info.innerHTML = '';
  for (const [c, t] of lines) { const li = document.createElement('li'); li.className = c; li.textContent = t; info.appendChild(li); }
  updateOpenButton();
}

function showOpen() {
  if (!$('open').hidden) return;
  $('open').hidden = false;
  $('open-close').parentNode.hidden = !S.name;   // 何も開いていないときは閉じても何もできないので出さない
  updateOpenButton();
  if (!$('open-dir').value && localStorage.getItem(OPEN_DIR_KEY)) setOpenFolder(localStorage.getItem(OPEN_DIR_KEY));   // 前回のフォルダ
  refreshProjects().catch((err) => status('サーバーに接続できません: ' + err.message));
  openOnKey = (e) => {
    if (!$('browse').hidden || !$('confirm').hidden) return;   // 手前の画面が受け取る
    e.stopPropagation();
    if (e.key === 'Escape' && S.name) { e.preventDefault(); closeOpen(); }
    if (e.key === 'Enter' && e.target.id === 'open-dir') { e.preventDefault(); if (e.target.value.trim()) setOpenFolder(e.target.value.trim()); return; }

  };
  window.addEventListener('keydown', openOnKey, true);
}

function closeOpen() {
  $('open').hidden = true;
  if (openOnKey) { window.removeEventListener('keydown', openOnKey, true); openOnKey = null; }
}

// ---- 座標
const xOf = (t) => KEYW + (t - S.view.t0) * S.view.pps;
const tOf = (x) => S.view.t0 + (x - KEYW) / S.view.pps;
const yOf = (p) => TOP + (HI - p) * S.view.rowH - S.view.y0;
const pOf = (y) => Math.round(HI - (y + S.view.y0 - TOP) / S.view.rowH + 0.5);
const rollBottom = () => H;

function resize() {
  layoutSplit();   // ページの楽譜の高さ(1段の楽譜・発音時刻の確認の欄の出し入れで変わる)
  const r = canvas.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  W = r.width; H = r.height;
  canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr);
  ctx2.setTransform(dpr, 0, 0, dpr, 0, 0);
  clampView();
  draw();
}

function clampView() {
  const v = S.view;
  const maxY = Math.max(0, (HI - LO + 1) * v.rowH - (rollBottom() - TOP));
  v.y0 = Math.min(Math.max(0, v.y0), maxY);
  v.t0 = Math.min(Math.max(-0.5, v.t0), Math.max(0, S.duration - 1));
}

// 縦(音域)の拡大縮小。py: 動かさない音高(既定は表示の中央)
const ROW_MIN = 3, ROW_MAX = 28;
function vzoom(f, py) {
  const v = S.view, y = py === undefined ? (TOP + rollBottom()) / 2 : py;
  const p = HI + 0.5 - (y + v.y0 - TOP) / v.rowH;   // その位置の音高(小数)
  v.rowH = Math.min(ROW_MAX, Math.max(ROW_MIN, v.rowH * f));
  v.y0 = (HI + 0.5 - p) * v.rowH - (y - TOP);
  clampView(); draw();
}
// 弾いた音の音域(上下に2半音の余裕)がピアノロールにちょうど入るようにする
function fitPitch() {
  const ps = S.notes.map((n) => n.pitch);
  if (!ps.length) return;
  const lo = Math.max(LO, Math.min(...ps) - 2), hi = Math.min(HI, Math.max(...ps) + 2);
  const h = rollBottom() - TOP;
  if (h <= 0) return;
  S.view.rowH = Math.min(ROW_MAX, Math.max(ROW_MIN, h / (hi - lo + 1)));
  S.view.y0 = (HI - hi) * S.view.rowH;
  clampView();
}
// 頭に戻る(再生中なら頭から再生し直す)
function rewind() {
  S.cursor = 0; S.view.t0 = 0; clampView(); draw();
  if (player.playing) player.play(0);
}

// ---- 描画
let drawPending = false;
function draw() {
  if (drawPending) return;
  drawPending = true;
  requestAnimationFrame(() => { drawPending = false; render(); });
}

function render() {
  const v = S.view;
  ctx2.clearRect(0, 0, W, H);
  ctx2.fillStyle = COLOR.surface;
  ctx2.fillRect(0, 0, W, H);
  ctx2.save();
  ctx2.beginPath(); ctx2.rect(KEYW, TOP, W - KEYW, rollBottom() - TOP); ctx2.clip();
  // 黒鍵の行と C の線
  for (let p = LO; p <= HI; p++) {
    const y = yOf(p);
    if (y > rollBottom() || y + v.rowH < TOP) continue;
    if (isBlack(p)) { ctx2.fillStyle = COLOR.black; ctx2.fillRect(KEYW, y, W - KEYW, v.rowH); }
    if (p % 12 === 0) { ctx2.fillStyle = COLOR.grid; ctx2.fillRect(KEYW, y + v.rowH - 1, W - KEYW, 1); }
  }
  drawTimeGrid(false);
  if (S.showRoll && S.roll) drawRoll();
  drawMeasureLines();
  const t1 = tOf(W);
  // 見落としの候補
  if (S.showCand) {
    ctx2.setLineDash([3, 3]); ctx2.lineWidth = 1.5;
    for (const n of S.candidates) {
      if (n.off < v.t0 || n.on > t1) continue;
      const x = xOf(n.on), w = Math.max(3, (n.off - n.on) * v.pps), y = yOf(n.pitch);
      ctx2.strokeStyle = S.sel.has(n.id) ? COLOR.text : COLOR.muted;
      ctx2.strokeRect(x + 0.5, y + 1.5, w - 1, v.rowH - 3);
    }
    ctx2.setLineDash([]);
  }
  // 音符
  for (const n of S.notes) {
    if (n.off < v.t0 || n.on > t1) continue;
    const x = xOf(n.on), w = Math.max(3, (n.off - n.on) * v.pps), y = yOf(n.pitch);
    const c = n.src === 'cand' ? COLOR.cand : n.src === 'score' ? COLOR.score : (n.src === 'user' || n.edited) ? COLOR.user : COLOR.model;
    ctx2.globalAlpha = 0.3 + 0.7 * Math.min(1, n.vel / 110);
    ctx2.fillStyle = c;
    roundRect(x, y + 1, w, v.rowH - 2, 2); ctx2.fill();
    ctx2.globalAlpha = 1;
    if (n.weak) {
      ctx2.setLineDash([3, 2]); ctx2.strokeStyle = COLOR.weak; ctx2.lineWidth = 1.5;
      roundRect(x, y + 1, w, v.rowH - 2, 2); ctx2.stroke(); ctx2.setLineDash([]);
    }
    if (S.sel.has(n.id)) {
      ctx2.strokeStyle = COLOR.text; ctx2.lineWidth = 2;
      roundRect(x, y + 1, w, v.rowH - 2, 2); ctx2.stroke();
    }
  }
  // 選んだ違いの提案(まだ足していない音)
  if (S.ghost) {
    const n = S.ghost, x = xOf(n.on), w = Math.max(3, (n.off - n.on) * v.pps), y = yOf(n.pitch);
    ctx2.setLineDash([4, 3]); ctx2.strokeStyle = COLOR.score; ctx2.lineWidth = 2;
    ctx2.strokeRect(x + 0.5, y + 1.5, w - 1, v.rowH - 3); ctx2.setLineDash([]);
  }
  // 範囲選択の枠
  if (drag && drag.mode === 'box' && drag.moved) {
    ctx2.strokeStyle = COLOR.text2; ctx2.setLineDash([4, 3]); ctx2.lineWidth = 1;
    const x = Math.min(drag.x0, drag.x), y = Math.min(drag.y0, drag.y);
    ctx2.strokeRect(x + 0.5, y + 0.5, Math.abs(drag.x - drag.x0), Math.abs(drag.y - drag.y0));
    ctx2.setLineDash([]);
  }
  ctx2.restore();
  drawKeys();
  drawRuler();
  drawWave();
  drawPedal();
  // 再生位置
  const xc = xOf(S.cursor);
  if (xc >= KEYW && xc <= W) {
    ctx2.fillStyle = player.playing ? COLOR.user : COLOR.text;
    ctx2.fillRect(Math.round(xc), 0, 1.5, H);
  }
  onsetPlayCursor();
  markScoreNotes();
  updateStrip();
  drawHarm();
}

function roundRect(x, y, w, h, r) {
  ctx2.beginPath();
  r = Math.min(r, w / 2, h / 2);
  ctx2.moveTo(x + r, y); ctx2.arcTo(x + w, y, x + w, y + h, r); ctx2.arcTo(x + w, y + h, x, y + h, r);
  ctx2.arcTo(x, y + h, x, y, r); ctx2.arcTo(x, y, x + w, y, r); ctx2.closePath();
}

function timeStep() {
  for (const s of [0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60]) if (s * S.view.pps >= 70) return s;
  return 120;
}
const fmtTime = (t) => { const m = Math.floor(t / 60), s = t - 60 * m; return `${m}:${s.toFixed(timeStep() < 1 ? 2 : 0).padStart(timeStep() < 1 ? 5 : 2, '0')}`; };

function drawTimeGrid() {
  const st = timeStep();
  ctx2.fillStyle = COLOR.grid;
  for (let t = Math.ceil(S.view.t0 / st) * st; t < tOf(W); t += st) ctx2.fillRect(Math.round(xOf(t)), TOP, 1, rollBottom() - TOP);
}

// 小節の始めの縦線(照合で求めた小節の時刻)と、ピアノロールの上端の小節番号
const MEASURE_COLOR = 'rgba(98, 80, 214, .45)';
function drawMeasureLines() {
  if (!S.score || !S.measures.length) return;
  const t1 = tOf(W);
  ctx2.font = '10px "Hiragino Sans", sans-serif'; ctx2.textBaseline = 'top';
  let lastX = -Infinity;
  for (const m of S.measures) {
    if (m.t0 < S.view.t0 || m.t0 > t1) continue;
    const x = Math.round(xOf(m.t0));
    ctx2.fillStyle = MEASURE_COLOR; ctx2.fillRect(x, TOP, 1, rollBottom() - TOP);
    if (x - lastX < 24) continue;   // 番号が重なるほど詰まっていれば省く
    lastX = x;
    const label = String(m.n), w = ctx2.measureText(label).width + 6;
    ctx2.fillStyle = 'rgba(255,255,255,.85)'; ctx2.fillRect(x + 1, TOP + 1, w, 13);
    ctx2.fillStyle = '#6250d6'; ctx2.fillText(label, x + 4, TOP + 2);
  }
}

function drawRuler() {
  ctx2.fillStyle = '#fff'; ctx2.fillRect(KEYW, 0, W - KEYW, RULER);
  ctx2.fillStyle = COLOR.grid; ctx2.fillRect(KEYW, RULER - 1, W - KEYW, 1);
  ctx2.fillStyle = COLOR.text2; ctx2.font = '11px "Hiragino Sans", sans-serif'; ctx2.textBaseline = 'middle';
  const st = timeStep();
  for (let t = Math.max(0, Math.ceil(S.view.t0 / st) * st); t < tOf(W); t += st) {
    const x = Math.round(xOf(t));
    if (x < KEYW) continue;
    ctx2.fillRect(x, RULER - 6, 1, 6);
    ctx2.fillText(fmtTime(t), x + 3, RULER / 2 - 1);
  }
}

function drawKeys() {
  ctx2.fillStyle = '#fff'; ctx2.fillRect(0, TOP, KEYW, rollBottom() - TOP);
  ctx2.save();
  ctx2.beginPath(); ctx2.rect(0, TOP, KEYW, rollBottom() - TOP); ctx2.clip();
  ctx2.font = '10px "Hiragino Sans", sans-serif'; ctx2.textBaseline = 'middle';
  for (let p = LO; p <= HI; p++) {
    const y = yOf(p);
    if (isBlack(p)) { ctx2.fillStyle = '#3a3936'; ctx2.fillRect(0, y, KEYW * 0.6, S.view.rowH); }
    if (p % 12 === 0) {
      ctx2.fillStyle = COLOR.grid; ctx2.fillRect(0, y + S.view.rowH - 1, KEYW, 1);
      ctx2.fillStyle = COLOR.text2; ctx2.fillText(pitchName(p), KEYW * 0.62, y + S.view.rowH / 2);
    }
  }
  ctx2.restore();
  ctx2.fillStyle = COLOR.grid; ctx2.fillRect(KEYW - 1, TOP, 1, rollBottom() - TOP);
  ctx2.fillStyle = '#fff'; ctx2.fillRect(0, 0, KEYW, TOP);
  ctx2.fillStyle = COLOR.text2; ctx2.font = '10px "Hiragino Sans", sans-serif'; ctx2.textBaseline = 'middle';
  ctx2.fillText('波形', 8, RULER + WAVE / 2);
}

function drawPedal() {
  const y = PEDAL_Y;
  ctx2.fillStyle = '#fff'; ctx2.fillRect(0, y, W, PEDAL);
  ctx2.fillStyle = COLOR.grid; ctx2.fillRect(KEYW, y + PEDAL - 1, W - KEYW, 1);
  ctx2.fillStyle = COLOR.text2; ctx2.font = '10px "Hiragino Sans", sans-serif'; ctx2.textBaseline = 'middle';
  ctx2.fillText('ペダル', 6, y + PEDAL / 2);
  ctx2.save(); ctx2.beginPath(); ctx2.rect(KEYW, y, W - KEYW, PEDAL); ctx2.clip();
  S.pedal.forEach(([a, b], i) => {
    if (b < S.view.t0 || a > tOf(W)) return;
    const x = xOf(a), w = Math.max(2, (b - a) * S.view.pps);
    ctx2.fillStyle = COLOR.model; ctx2.globalAlpha = 0.45;
    roundRect(x, y + 6, w, PEDAL - 12, 2); ctx2.fill();
    ctx2.globalAlpha = 1;
    if (i === S.pedalSel) {
      ctx2.strokeStyle = COLOR.text; ctx2.lineWidth = 2;
      roundRect(x, y + 6, w, PEDAL - 12, 2); ctx2.stroke();
      ctx2.fillStyle = COLOR.text;   // 両端のつまみ
      ctx2.fillRect(x - 1, y + 3, 3, PEDAL - 6); ctx2.fillRect(x + w - 2, y + 3, 3, PEDAL - 6);
    }
  });
  ctx2.restore(); ctx2.globalAlpha = 1;
}

// モデルの出力(フレーム × 88鍵)を、4096 フレームずつの画像にして貼る
function buildRoll(buf, frames, keys, fps) {
  const u8 = new Uint8Array(buf);
  const TILE = 4096, tiles = [];
  for (let f0 = 0; f0 < frames; f0 += TILE) {
    const w = Math.min(TILE, frames - f0);
    const c = document.createElement('canvas'); c.width = w; c.height = keys;
    const g = c.getContext('2d'); const img = g.createImageData(w, keys);
    for (let f = 0; f < w; f++) {
      for (let k = 0; k < keys; k++) {
        const a = u8[(f0 + f) * keys + k];
        if (a < 8) continue;
        const i = ((keys - 1 - k) * w + f) * 4;
        img.data[i] = 42; img.data[i + 1] = 120; img.data[i + 2] = 214; img.data[i + 3] = Math.min(255, a * 0.55);
      }
    }
    g.putImageData(img, 0, 0);
    tiles.push({ c, t0: f0 / fps, t1: (f0 + w) / fps });
  }
  S.roll = { tiles, keys };
}

function drawRoll() {
  const top = yOf(LO + S.roll.keys - 1), h = S.roll.keys * S.view.rowH;
  ctx2.imageSmoothingEnabled = false;
  for (const t of S.roll.tiles) {
    if (t.t1 < S.view.t0 || t.t0 > tOf(W)) continue;
    ctx2.drawImage(t.c, xOf(t.t0), top, (t.t1 - t.t0) * S.view.pps, h);
  }
  ctx2.imageSmoothingEnabled = true;
}

// ---- 編集の履歴
const snapshot = () => JSON.stringify({ notes: S.notes, candidates: S.candidates, deleted: S.deleted, judg: S.judg, pedal: S.pedal,
                                         onset: S.onsetChecks });
// recompare: 音を変える操作なら楽譜との照合を予約する(判定だけの操作では不要)
function pushUndo(recompare = true) {
  S.undo.push(snapshot()); if (S.undo.length > 200) S.undo.shift(); S.redo = []; setDirty(true);
  if (recompare) scheduleCompare();
}
function restore(js) {
  const o = JSON.parse(js);
  S.notes = o.notes; S.candidates = o.candidates; S.deleted = o.deleted; S.judg = o.judg || {};
  if (o.pedal) S.pedal = o.pedal;
  S.onsetChecks = o.onset || {};
  if (S.pedalSel !== null && S.pedalSel >= S.pedal.length) S.pedalSel = null;
  S.sel = new Set([...S.sel].filter((id) => S.notes.some((n) => n.id === id) || S.candidates.some((n) => n.id === id)));
  setDirty(true); updatePanel(); renderDiffs(); scheduleCompare(); draw();
}
function undo() { if (S.undo.length) { S.redo.push(snapshot()); restore(S.undo.pop()); } }
function redoAct() { if (S.redo.length) { S.undo.push(snapshot()); restore(S.redo.pop()); } }

function markEdited(n) { n.edited = true; n.refined = false; n.weak = false; n.mergedOnly = false; }
// 再調整がまだ要る音(つないだだけの音は、発音もベロシティも元のままなので要らない)
const needsRefine = (n) => n.edited && !n.refined && !n.mergedOnly;

// ---- 当たり判定
function hit(x, y) {
  const t = tOf(x), p = pOf(y);
  const near = (n) => n.pitch === p && t >= n.on - 2 / S.view.pps && t <= Math.max(n.off, n.on + 3 / S.view.pps) + 2 / S.view.pps;
  const sel = S.notes.filter((n) => S.sel.has(n.id) && near(n));
  const n = sel[0] || S.notes.find(near);
  if (n) return { n, cand: false, edge: Math.abs(xOf(n.off) - x) <= 6 && (n.off - n.on) * S.view.pps > 10 };
  if (S.showCand) { const c = S.candidates.find(near); if (c) return { n: c, cand: true, edge: false }; }
  return null;
}

// ---- ペダルの区間
// 区間は [踏んだ秒, 離した秒]。編集の後は開始順に並べ、重なった(接した)区間を1つにまとめる
const PEDAL_MIN = 0.02;
function normalizePedal() {
  let sel = S.pedalSel !== null ? S.pedal[S.pedalSel] : null;
  const out = [];
  for (const sp of S.pedal.slice().sort((p, q) => p[0] - q[0])) {
    const last = out[out.length - 1];
    if (last && sp[0] <= last[1]) {
      last[1] = Math.max(last[1], sp[1]);
      if (sp === sel) sel = last;
    } else out.push(sp);
  }
  S.pedal = out;
  const i = sel ? out.indexOf(sel) : -1;
  S.pedalSel = i < 0 ? null : i;
}

// x の位置のペダルの区間。part は 'a'(踏む端)/ 'b'(離す端)/ 'move'
function pedalHit(x) {
  const t = tOf(x), tol = 4 / S.view.pps;
  const order = S.pedal.map((_, i) => i);
  if (S.pedalSel !== null) order.unshift(S.pedalSel);   // 選んだ区間を優先
  for (const i of order) {
    const [a, b] = S.pedal[i];
    if (t < a - tol || t > Math.max(b, a + 2 / S.view.pps) + tol) continue;
    const wide = (b - a) * S.view.pps > 14;
    const part = wide && Math.abs(xOf(a) - x) <= 6 ? 'a' : wide && Math.abs(xOf(b) - x) <= 6 ? 'b' : 'move';
    return { i, part };
  }
  return null;
}

function deletePedal() {
  if (S.pedalSel === null) return;
  pushUndo(false);
  S.pedal.splice(S.pedalSel, 1);
  S.pedalSel = null;
  status('ペダルの区間を削除しました。');
  updatePanel(); draw();
}

// 選んだ区間の両端を、モデルのペダルの出力の変わり目(±150ms)に合わせる(サーバーの refine.refine_pedal)
async function refinePedal() {
  if (S.pedalSel === null || !S.pedalRefine) return;
  const i = S.pedalSel, sp = S.pedal[i], a0 = sp[0], b0 = sp[1];
  try {
    const res = await (await api(`/api/projects/${encodeURIComponent(S.name)}/refine_pedal`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ spans: [sp] }) })).json();
    const r = res[0];
    if (S.pedal[i] !== sp || sp[0] !== a0 || sp[1] !== b0) return;   // 待つ間に変わった
    if (!r.on_found && !r.off_found) { status('ペダルの出力に、±150ms で合う変わり目がありません(区間はそのまま)。'); return; }
    pushUndo(false);
    S.pedal[i] = [r.on, r.off];
    normalizePedal();
    const msg = (found, d) => found ? `${d >= 0 ? '+' : ''}${d.toFixed(0)}ms` : '変わり目なし(そのまま)';
    status(`ペダルを再調整しました: 踏む ${msg(r.on_found, (r.on - a0) * 1000)}、離す ${msg(r.off_found, (r.off - b0) * 1000)}。`);
    updatePanel(); draw();
  } catch (err) { status('ペダルの再調整に失敗しました: ' + err.message); }
}

// ---- マウス
let drag = null;
canvas.addEventListener('mousedown', (e) => {
  canvas.focus();
  ensureAudio();
  const r = canvas.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
  if (y >= PEDAL_Y && y < TOP) {         // ペダルの帯: 区間の選択・移動・伸縮(音の選択は外す)
    if (x <= KEYW) return;
    const h = pedalHit(x);
    S.sel.clear();
    if (h) {
      S.pedalSel = h.i;
      const [a, b] = S.pedal[h.i];
      drag = { mode: 'pedal', part: h.part, x0: x, y0: y, moved: false, sp: S.pedal[h.i], a, b };
    } else {
      S.pedalSel = null;
      S.cursor = Math.max(0, tOf(x));
    }
    updatePanel(); draw();
    return;
  }
  if (y < TOP && x > KEYW) {             // 目盛りと波形: 再生位置
    S.cursor = Math.max(0, tOf(x));
    if (player.playing) player.play(S.cursor); else draw();
    drag = { mode: 'cursor' };
    return;
  }
  if (x < KEYW && y > TOP && y < rollBottom()) { player.preview(pOf(y), 70); return; }
  if (y >= rollBottom()) return;
  const h = hit(x, y);
  S.pedalSel = null;   // 音を選ぶときは、ペダルの選択を外す
  if (h) {
    if (e.shiftKey) { S.sel.has(h.n.id) ? S.sel.delete(h.n.id) : S.sel.add(h.n.id); }
    else if (!S.sel.has(h.n.id)) { S.sel = new Set([h.n.id]); }
    if (!h.cand) player.preview(h.n.pitch, h.n.vel, 0.25);
    const moving = S.notes.filter((n) => S.sel.has(n.id));
    drag = { mode: h.cand ? 'none' : (h.edge ? 'resize' : 'move'), x0: x, y0: y, moved: false,
             start: moving.map((n) => ({ n, on: n.on, off: n.off, pitch: n.pitch })), lastDp: 0 };
  } else {
    if (!e.shiftKey) S.sel.clear();
    S.cursor = Math.max(0, tOf(x));
    drag = { mode: 'box', x0: x, y0: y, x, y, moved: false, base: new Set(S.sel) };
  }
  updatePanel(); draw();
});

window.addEventListener('mousemove', (e) => {
  const r = canvas.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
  if (!drag) {
    if (x > KEYW && y >= PEDAL_Y && y < TOP) {
      const h = pedalHit(x);
      canvas.style.cursor = h && h.part !== 'move' ? 'ew-resize' : h ? 'grab' : 'default';
      return;
    }
    const h = x > KEYW && y > TOP && y < rollBottom() ? hit(x, y) : null;
    canvas.style.cursor = h && h.edge ? 'ew-resize' : h ? 'grab' : 'default';
    return;
  }
  if (drag.mode === 'cursor') { S.cursor = Math.max(0, tOf(x)); draw(); return; }
  if (!drag.moved && Math.hypot(x - drag.x0, y - drag.y0) < 3) return;
  if (drag.mode === 'pedal') {
    if (!drag.moved) { pushUndo(false); drag.moved = true; }
    // pushUndo は複製を残すだけなので、S.pedal の区間(drag.sp)をそのまま書き換える
    const dt = (x - drag.x0) / S.view.pps, sp = drag.sp;
    if (drag.part === 'move') { const d = Math.max(-drag.a, dt); sp[0] = drag.a + d; sp[1] = drag.b + d; }
    else if (drag.part === 'a') sp[0] = Math.max(0, Math.min(drag.b - PEDAL_MIN, drag.a + dt));
    else sp[1] = Math.max(drag.a + PEDAL_MIN, drag.b + dt);
    updatePanel(); draw(); return;
  }
  if (drag.mode === 'box') {
    drag.moved = true; drag.x = x; drag.y = y;
    const ta = tOf(Math.min(x, drag.x0)), tb = tOf(Math.max(x, drag.x0));
    const pa = pOf(Math.max(y, drag.y0)), pb = pOf(Math.min(y, drag.y0));
    S.sel = new Set(drag.base);
    const inBox = (n) => n.off >= ta && n.on <= tb && n.pitch >= pa && n.pitch <= pb;
    S.notes.filter(inBox).forEach((n) => S.sel.add(n.id));
    if (S.showCand) S.candidates.filter(inBox).forEach((n) => S.sel.add(n.id));
    updatePanel(); draw(); return;
  }
  if (drag.mode !== 'move' && drag.mode !== 'resize') return;
  if (!drag.moved) { pushUndo(); drag.moved = true; }
  const dt = (x - drag.x0) / S.view.pps;
  const dp = drag.mode === 'move' ? -Math.round((y - drag.y0) / S.view.rowH) : 0;
  for (const s of drag.start) {
    if (drag.mode === 'move') {
      s.n.on = s.on + dt; s.n.off = s.off + dt;
      s.n.pitch = Math.min(HI, Math.max(LO, s.pitch + dp));
    } else {
      s.n.off = Math.max(s.n.on + 0.02, s.off + dt); s.n.fixed_off = true;
    }
    markEdited(s.n);
  }
  if (dp !== drag.lastDp && drag.start.length) { drag.lastDp = dp; player.preview(drag.start[0].n.pitch, drag.start[0].n.vel, 0.2); }
  updatePanel(); draw();
});

window.addEventListener('mouseup', () => {
  if (!drag) return;
  if (drag.mode === 'pedal' && drag.moved) {
    const n = S.pedal.length;
    normalizePedal();
    if (S.pedal.length < n) status('重なったペダルの区間を1つにまとめました。');
  }
  drag = null; updatePanel(); draw();
});

canvas.addEventListener('dblclick', (e) => {
  const r = canvas.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
  if (x > KEYW && y >= PEDAL_Y && y < TOP) {   // ペダルの帯の空いた所: 0.5 秒の区間を足す
    if (pedalHit(x)) return;
    pushUndo(false);
    const t = Math.max(0, tOf(x));
    S.pedal.push([t, t + 0.5]);
    S.pedalSel = S.pedal.length - 1; S.sel.clear();
    const n = S.pedal.length;
    normalizePedal();
    status(S.pedal.length < n ? 'ペダルの区間を足し、重なった区間と1つにまとめました。' : 'ペダルの区間を足しました。両端のドラッグで伸縮できます。');
    updatePanel(); draw();
    return;
  }
  if (x < KEYW || y < TOP || y >= rollBottom()) return;
  const h = hit(x, y);
  if (h && h.cand) { acceptCandidates([h.n.id]); return; }
  if (h) return;
  pushUndo();
  S.pedalSel = null;
  const n = { id: 'u' + S.nextId++, on: tOf(x), off: tOf(x) + 0.25, pitch: pOf(y), vel: 50, src: 'user' };
  markEdited(n);
  S.notes.push(n);
  S.sel = new Set([n.id]);
  player.preview(n.pitch, n.vel, 0.25);
  status(`${pitchName(n.pitch)} を追加しました。R で録音に合わせて再調整できます。`);
  updatePanel(); draw();
});

canvas.addEventListener('wheel', (e) => {
  e.preventDefault();
  const r = canvas.getBoundingClientRect(), x = e.clientX - r.left;
  if (e.ctrlKey || e.metaKey) {
    const t = tOf(x);
    S.view.pps = Math.min(4000, Math.max(5, S.view.pps * Math.exp(-e.deltaY * 0.01)));
    S.view.t0 = t - (x - KEYW) / S.view.pps;
  } else if (e.altKey) {   // 縦の倍率: 波形の帯なら波形の倍率、ピアノロールなら音域
    const y = e.clientY - r.top;
    if (y >= RULER && y < RULER + WAVE) stepWaveGain(e.deltaY < 0 ? 1 : -1);
    else if (y >= TOP) vzoom(Math.exp(-e.deltaY * 0.01), y);
  } else if (e.shiftKey) {
    S.view.t0 += (e.deltaY || e.deltaX) / S.view.pps;
  } else {
    S.view.t0 += e.deltaX / S.view.pps;
    S.view.y0 += e.deltaY;
  }
  clampView(); draw();
}, { passive: false });

// ---- キーボード
window.addEventListener('keydown', (e) => {
  if (e.target.tagName === 'INPUT' || e.target.tagName === 'SELECT') return;
  if (onsetKey(e)) return;   // 発音時刻の確認の欄(T、. , など。欄に焦点があれば ← → も)
  const mod = e.metaKey || e.ctrlKey;
  const selNotes = () => S.notes.filter((n) => S.sel.has(n.id));
  if (mod && e.key.toLowerCase() === 'z') { e.preventDefault(); e.shiftKey ? redoAct() : undo(); return; }
  if (mod && e.key.toLowerCase() === 'y') { e.preventDefault(); redoAct(); return; }
  if (mod && e.key.toLowerCase() === 's') { e.preventDefault(); save(); return; }
  if (mod && e.key.toLowerCase() === 'o') { e.preventDefault(); showOpen(); return; }
  if (mod) return;
  if (e.key === ' ') { e.preventDefault(); ensureAudio(); player.playing ? player.stop() : player.play(S.cursor); return; }
  if (e.key === 'Home') { e.preventDefault(); rewind(); return; }
  if (e.key.toLowerCase() === 'm') { e.preventDefault(); mergeNotes([...S.sel]); return; }
  if (e.key === 'Delete' || e.key === 'Backspace') { e.preventDefault(); S.pedalSel !== null ? deletePedal() : deleteSelected(); return; }
  if (e.key === 'Enter') { acceptCandidates([...S.sel].filter((id) => S.candidates.some((c) => c.id === id))); return; }
  if (e.key.toLowerCase() === 'r') {
    e.preventDefault();
    if (S.pedalSel !== null && !e.shiftKey) refinePedal(); else e.shiftKey ? refineAll() : refineSelected();
    return;
  }
  if (e.key.toLowerCase() === 'p') { S.active && !S.sel.size ? playAroundDiff() : playAroundSelection(); return; }
  if (e.key.toLowerCase() === 'j') { stepDiff(1); return; }
  if (e.key.toLowerCase() === 'k') { stepDiff(-1); return; }
  if (e.key.toLowerCase() === 'a' && S.active) { applySuggestion(activeDiff()); return; }
  if (e.key.toLowerCase() === 'o' && S.active) { judge(activeDiff(), 'performance'); return; }
  if (e.key.toLowerCase() === 'u' && S.active) { judge(activeDiff(), 'unknown'); return; }
  if (['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight'].includes(e.key)) {
    const ns = selNotes();
    if (!ns.length) return;
    e.preventDefault(); pushUndo();
    for (const n of ns) {
      if (e.key === 'ArrowUp' || e.key === 'ArrowDown') {
        const d = (e.key === 'ArrowUp' ? 1 : -1) * (e.shiftKey ? 12 : 1);
        n.pitch = Math.min(HI, Math.max(LO, n.pitch + d));
      } else {
        const d = (e.key === 'ArrowRight' ? 1 : -1) * (e.shiftKey ? 0.05 : 0.01);
        n.on += d; n.off += d;
      }
      markEdited(n);
    }
    if (e.key === 'ArrowUp' || e.key === 'ArrowDown') player.preview(ns[0].pitch, ns[0].vel, 0.25);
    updatePanel(); draw();
  }
});

// 同じ高さの音をつなぐ(1つの音が割れたものを直す)。高さごとに、最初の音に残りをまとめる:
// 発音・ベロシティは最初の音、離鍵は最後に終わる音。消した音は deleted に残す(モデルの音なら)
function mergeNotes(ids, quiet = false) {
  const by = new Map();
  for (const n of S.notes) if (ids.includes(n.id)) pushMap(by, n.pitch, n);
  const groups = [...by.values()].filter((g) => g.length > 1);
  if (!groups.length) { if (!quiet) status('つなぐには、同じ高さの音を2つ以上選んでください。'); return null; }
  if (!quiet) pushUndo();
  const gone = new Set();
  let first = null;
  for (const g of groups) {
    g.sort((a, b) => a.on - b.on);
    const [keep, ...rest] = g;
    keep.off = Math.max(...g.map((n) => n.off));
    if (!keep.edited) keep.mergedOnly = true;   // 発音・ベロシティは元のまま(再調整は要らない)。後で動かすと markEdited で外れる
    keep.edited = true; keep.merged = true;
    for (const n of rest) {
      if (isBase(n)) S.deleted.push({ id: n.id, on: n.on, off: n.off, pitch: n.pitch, vel: n.vel, merged_into: keep.id });
      gone.add(n.id);
    }
    first = first || keep;
  }
  S.notes = S.notes.filter((n) => !gone.has(n.id));
  pruneOnsetChecks();
  if (!quiet) {
    S.sel = new Set(groups.map((g) => g[0].id));
    status(`${gone.size} 音を前の音につなぎました(${groups.length} 組)。`);
    updatePanel(); draw();
  }
  return first;
}

function deleteSelected() {
  if (!S.sel.size) return;
  pushUndo();
  for (const n of S.notes) if (S.sel.has(n.id) && isBase(n)) S.deleted.push({ id: n.id, on: n.on, off: n.off, pitch: n.pitch, vel: n.vel });
  const nd = S.notes.length, nc = S.candidates.length;
  S.notes = S.notes.filter((n) => !S.sel.has(n.id));
  S.candidates = S.candidates.filter((n) => !S.sel.has(n.id));
  pruneOnsetChecks();
  status(`${nd - S.notes.length} 音を削除、${nc - S.candidates.length} 個の候補を却下しました。`);
  S.sel.clear(); updatePanel(); draw();
}

function acceptCandidates(ids) {
  if (!ids.length) return;
  pushUndo();
  const set = new Set(ids);
  for (const c of S.candidates.filter((c) => set.has(c.id))) {
    const n = { ...c, src: 'cand' }; markEdited(n); S.notes.push(n);
  }
  S.candidates = S.candidates.filter((c) => !set.has(c.id));
  status(`${ids.length} 個の候補を受け入れました。`);
  updatePanel(); draw();
}

// ---- 再調整(サーバーで、録音に対するモデルの出力から決め直す)
async function refine(ids) {
  if (!ids.length) { status('再調整する音がありません。'); return; }
  status(`${ids.length} 音を再調整中…`);
  const payload = { ids, notes: S.notes.map((n) => ({ id: n.id, on: n.on, off: n.off, pitch: n.pitch, vel: n.vel,
                                                      fixed_off: !!n.fixed_off, fixed_vel: !!n.fixed_vel })) };
  try {
    const res = await (await api(`/api/projects/${encodeURIComponent(S.name)}/refine`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) })).json();
    pushUndo();
    let weak = 0, moved = [];
    for (const n of S.notes) {
      const r = res[n.id];
      if (!r) continue;
      const c = S.onsetChecks[n.id], keep = c && !c.unclear && !onsetMoved(n, c);   // 欄で確認した発音時刻は動かさない
      moved.push(keep ? 0 : Math.abs(r.on - n.on) * 1000);
      if (!keep) n.on = r.on;
      if (r.off !== undefined) n.off = keep ? Math.max(r.off, n.on + 0.02) : r.off;
      if (r.vel !== undefined) n.vel = r.vel;
      n.refined = true; n.weak = r.weak; n.evidence = r.evidence;
      if (r.weak) weak++;
    }
    moved.sort((a, b) => a - b);
    const med = moved.length ? moved[Math.floor(moved.length / 2)] : 0;
    status(`${ids.length} 音を再調整しました(発音時刻の移動 中央値 ${med.toFixed(0)}ms)。` +
           (weak ? ` ${weak} 音は録音に手がかりがなく、指定した時刻のままです(赤い点線)。` : ''));
    updatePanel(); draw();
  } catch (err) { status('再調整に失敗しました: ' + err.message); }
}
const refineSelected = () => refine(S.notes.filter((n) => S.sel.has(n.id)).map((n) => n.id));
const refineAll = () => refine(S.notes.filter(needsRefine).map((n) => n.id));

// ---- 再生
let actx = null, audioGain = null, synthGain = null;
function ensureAudio() {
  if (actx) { if (actx.state === 'suspended') actx.resume(); return; }
  actx = new AudioContext();
  audioGain = actx.createGain(); audioGain.gain.value = +$('vol-audio').value; audioGain.connect(actx.destination);
  const comp = actx.createDynamicsCompressor(); comp.connect(actx.destination);
  synthGain = actx.createGain(); synthGain.gain.value = +$('vol-midi').value; synthGain.connect(comp);
}

// 復号は音を出さない OfflineAudioContext で行う(再生用の AudioContext はユーザーの操作まで作れないため、
// 開いた直後に波形を出せない)。AudioBuffer は再生用のコンテキストでもそのまま使える
// 標本化周波数は録音(WAV)のものにそろえる(合成音源の書き出しが録音と同じ周波数になる)。読めなければ 44100
function wavRate(buf) {
  const v = new DataView(buf);
  if (buf.byteLength < 28 || v.getUint32(0) !== 0x52494646 || v.getUint32(8) !== 0x57415645) return 44100;
  for (let o = 12; o + 16 <= buf.byteLength;) {
    const sz = v.getUint32(o + 4, true);
    if (v.getUint32(o) === 0x666d7420) return v.getUint32(o + 12, true) || 44100;   // 'fmt '
    o += 8 + sz + (sz & 1);
  }
  return 44100;
}
async function decodeAudio(buf) {
  const sr = Math.min(96000, Math.max(8000, wavRate(buf)));
  S.audioBuf = await new OfflineAudioContext(1, 1, sr).decodeAudioData(buf);
  buildPeaks();
  draw();
}

function voice(when, dur, pitch, vel, dest, ctx = actx) {  // ctx: 書き出しでは OfflineAudioContext
  const f = 440 * Math.pow(2, (pitch - 69) / 12);
  const peak = 0.22 * Math.pow(vel / 127, 1.5);
  const tau = 0.4 + 2.2 * (HI - pitch) / (HI - LO);   // 低い音ほど長く響く
  const g = ctx.createGain(), lp = ctx.createBiquadFilter();
  lp.type = 'lowpass'; lp.frequency.value = Math.min(9000, f * 8);
  const o1 = ctx.createOscillator(), o2 = ctx.createOscillator(), g2 = ctx.createGain();
  o1.type = 'triangle'; o1.frequency.value = f; o2.type = 'sine'; o2.frequency.value = 2 * f; g2.gain.value = 0.3;
  o1.connect(g); o2.connect(g2); g2.connect(g); g.connect(lp); lp.connect(dest);
  g.gain.setValueAtTime(0, when);
  g.gain.linearRampToValueAtTime(peak, when + 0.004);
  g.gain.setTargetAtTime(0, when + 0.004, tau);
  g.gain.setTargetAtTime(0, when + Math.max(0.03, dur), 0.04);
  const end = when + Math.max(0.03, dur) + 0.3;
  o1.start(when); o2.start(when); o1.stop(end); o2.stop(end);
  return { g, o1, o2, end };
}

const player = {
  playing: false, src: null, timer: null, voices: [], until: null,
  mode() { return document.querySelector('input[name=mode]:checked').value; },
  // opts: {mode: 'audio' | 'midi' | 'both'(既定は画面の選択), notes: 合成音で鳴らす音(既定はすべて)}
  play(from, dur = null, opts = {}) {
    ensureAudio();
    this.stop();
    const mode = opts.mode || this.mode();
    this.playing = true; this.from = from; this.start = actx.currentTime + 0.06; this.until = dur ? from + dur : null;
    if (mode !== 'midi' && S.audioBuf) {
      this.src = actx.createBufferSource(); this.src.buffer = S.audioBuf; this.src.connect(audioGain);
      this.src.start(this.start, Math.max(0, from), dur || undefined);
    }
    this.queue = mode !== 'audio'
      ? (opts.notes || S.notes).filter((n) => n.on >= from && (!this.until || n.on < this.until)).sort((a, b) => a.on - b.on) : [];
    this.qi = 0;
    // 音の予定入れと終わりの判定は一定間隔で行う(描画が間引かれても止まるように)
    this.timer = setInterval(() => this.schedule(), 25);
    this.schedule();
    $('btn-play').textContent = '■ 停止';
    this.tick();
  },
  schedule() {
    const now = actx.currentTime - this.start + this.from;
    if ((this.until && now >= this.until) || now > S.duration + 0.5) { this.stop(); return; }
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
    if ((this.until && S.cursor >= this.until) || S.cursor > S.duration + 0.5) { this.stop(); return; }
    followScore();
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
  preview(pitch, vel, dur = 0.4) {
    ensureAudio();
    voice(actx.currentTime + 0.01, dur, pitch, vel, synthGain);
  },
};

function playAroundSelection() {
  const ns = [...S.notes, ...S.candidates].filter((n) => S.sel.has(n.id));
  if (!ns.length) return;
  const t = Math.min(...ns.map((n) => n.on));
  S.cursor = Math.max(0, t - 1.0);
  player.play(S.cursor, 2.5);
}

// ---- パネル
function updatePanel() {
  const ns = S.notes.filter((n) => S.sel.has(n.id));
  const cs = S.candidates.filter((n) => S.sel.has(n.id));
  const info = $('sel-info'), vel = $('sel-vel');
  const srcName = { model: 'モデルの出力', start: '出発点の MIDI', user: '人が追加', cand: '受け入れた候補', score: '楽譜の提案で追加' };
  $('btn-refine-pedal').hidden = !S.pedalRefine;
  $('btn-refine-pedal').disabled = S.pedalSel === null;
  if (S.pedalSel !== null) {
    const [a, b] = S.pedal[S.pedalSel];
    info.innerHTML = '';
    const rows = [['種類', 'ペダル(ダンパー)'], ['踏む', `${a.toFixed(3)} 秒`], ['離す', `${b.toFixed(3)} 秒`],
                  ['長さ', `${((b - a) * 1000).toFixed(0)} ms`]];
    for (const [k, v] of rows) { info.insertAdjacentHTML('beforeend', `<dt>${k}</dt><dd></dd>`); info.lastElementChild.textContent = v; }
    vel.disabled = true; vel.value = '';
  } else if (ns.length === 1 && !cs.length) {
    const n = ns[0];
    info.innerHTML = '';
    const rows = [['音名', `${pitchName(n.pitch)}(${n.pitch})`], ['発音', `${n.on.toFixed(3)} 秒`],
                  ['離鍵', `${n.off.toFixed(3)} 秒`], ['長さ', `${((n.off - n.on) * 1000).toFixed(0)} ms`],
                  ['由来', srcName[n.src] + (isBase(n) && n.edited ? '(修正)' : '')],
                  ['再調整', n.refined ? (n.weak ? '手がかりなし' : `済み(手がかり ${n.evidence.toFixed(2)})`)
                    : n.mergedOnly ? '不要(つないだだけ)' : '未']];
    for (const [k, v] of rows) { info.insertAdjacentHTML('beforeend', `<dt>${k}</dt><dd></dd>`); info.lastElementChild.textContent = v; }
    vel.disabled = false; vel.value = n.vel;
  } else {
    info.innerHTML = `<dt>${ns.length + cs.length ? `${ns.length} 音${cs.length ? `、候補 ${cs.length}` : ''}` : 'なし'}</dt>`;
    vel.disabled = !ns.length; vel.value = ns.length ? Math.round(ns.reduce((a, n) => a + n.vel, 0) / ns.length) : '';
  }
  const c = {
    '音の数': S.notes.length,
    '人が追加': S.notes.filter((n) => n.src === 'user').length,
    '受け入れた候補': S.notes.filter((n) => n.src === 'cand').length,
    '楽譜の提案で追加': S.notes.filter((n) => n.src === 'score').length,
    [S.start ? '修正した出発点の音' : '修正したモデルの音']: S.notes.filter((n) => isBase(n) && n.edited).length,
    '削除': S.deleted.length,
    '未確認の候補': S.candidates.length,
    '再調整が未': S.notes.filter(needsRefine).length,
    '手がかりなし': S.notes.filter((n) => n.weak).length,
  };
  // 保存したときの、モデルの出力との比較(meta.json の edits。保存するたびに数え直される)
  const e = (S.meta || {}).edits;
  if (e) {
    Object.assign(c, { '--': `保存時(${e.saved_at})`, 'モデルの音を削除': e.deleted, '移動': e.moved, '音高の変更': e.pitch_changed,
      '長さの変更': e.length_changed, '却下した候補': e.rejected_candidates, '違いの判定': e.judgment_total,
      '発音時刻の確認': e.onset_checks });
  }
  $('counts').innerHTML = Object.entries(c).map(([k, v]) => k === '--' ? `<dt class="sub">${v}</dt><dd></dd>` : `<dt>${k}</dt><dd>${v}</dd>`).join('');
  $('btn-refine-all').disabled = !c['再調整が未'];
  $('btn-refine-sel').disabled = !ns.length;
  $('btn-undo').disabled = !S.undo.length;
  $('btn-redo').disabled = !S.redo.length;
  onsetSync();
}

$('sel-vel').addEventListener('change', (e) => {
  const v = Math.min(127, Math.max(1, Math.round(+e.target.value)));
  const ns = S.notes.filter((n) => S.sel.has(n.id));
  if (!ns.length) return;
  pushUndo();
  for (const n of ns) { n.vel = v; n.fixed_vel = true; markEdited(n); }
  updatePanel(); draw();
});

// ---- プロジェクトの読み込み・保存
async function refreshProjects() {
  const list = await (await api('/api/projects')).json();
  list.sort((x, y) => (y.mtime || 0) - (x.mtime || 0));   // 新しく触ったものから
  const ul = $('open-list');
  ul.innerHTML = '';
  if (!list.length) {
    const li = document.createElement('li'); li.className = 'dim';
    li.textContent = 'まだありません。下の「録音から新しく作る」で作ってください。';
    ul.appendChild(li);
  }
  for (const p of list) {
    const li = document.createElement('li');
    if (p.name === S.name) li.classList.add('cur');
    const n = document.createElement('span'); n.className = 'pname'; n.textContent = p.name;
    const src = document.createElement('span'); src.className = 'src'; src.textContent = p.source || '';
    li.append(n, src);
    const tags = [];
    if (p.state === 'error') tags.push(['err', '失敗']);
    else if (!p.ready) tags.push(['busy', '採譜中']);
    if (p.saved) tags.push(['saved', '保存あり']);
    if (p.score) tags.push(['score', '楽譜あり']);
    if (p.start) tags.push(['', 'MIDI から']);
    for (const [c, t] of tags) { const e = document.createElement('span'); e.className = 'ptag ' + c; e.textContent = t; li.appendChild(e); }
    const m = document.createElement('span'); m.className = 'meta'; m.textContent = p.mtime ? fmtDate(p.mtime) : '';
    li.appendChild(m);
    li.title = p.name === S.name ? '今開いているプロジェクト' : 'クリックで開く';
    li.onclick = () => openProject(p.name);
    ul.appendChild(li);
  }
}

async function waitReady(name) {
  const ov = $('overlay');
  for (;;) {
    const st = await (await api(`/api/projects/${encodeURIComponent(name)}/status`)).json();
    if (st.state === 'ready') { ov.hidden = true; return; }
    if (st.state === 'error' || st.state === 'missing') { ov.hidden = true; throw new Error(st.message || 'プロジェクトがありません'); }
    ov.hidden = false;
    $('overlay-msg').textContent = `${name}: ${st.message}`;
    $('overlay-progress').value = st.total ? st.done / st.total : 0;
    const est = st.duration ? `録音 ${Math.round(st.duration)} 秒。` : '';
    $('overlay-detail').textContent = `${est}経過 ${Math.round(st.elapsed)} 秒` +
      (st.total ? `(${st.done}/${st.total} 区間)` : '') + '。初回はモデルの読み込みに1分ほどかかります。';
    await new Promise((r) => setTimeout(r, 1000));
  }
}

async function openProject(name) {
  if (S.dirty && !confirm('保存していない変更があります。破棄して開きますか?')) return;
  closeOpen();
  try {
    player.stop();
    await waitReady(name);
    status(`${name} を読み込み中…`);
    let d = await (await api(`/api/projects/${encodeURIComponent(name)}`)).json();
    if (d.start && !d.saved && d.start.applied_lag == null) d = await askStartLag(d);
    S.start = d.start || null;
    $('legend-base').textContent = d.start ? '出発点の MIDI のまま' : 'モデルの出力のまま';
    S.viewPath = d.view_default; S.viewInfo = d.view_info;
    S.name = d.name; S.exportPath = d.export_default; S.mixPath = d.mix_default; S.duration = d.duration; S.savedMtime = d.saved_mtime; S.meta = d.meta || {};
    const sv = d.saved, base = d.start || { notes: d.model_notes, candidates: d.candidates, pedal: d.model_pedal };
    S.notes = sv ? sv.notes : base.notes;
    S.candidates = sv ? sv.candidates : base.candidates;
    S.deleted = sv ? sv.deleted : [];
    S.pedal = sv ? sv.pedal : base.pedal;
    S.onsetChecks = (sv && sv.onset_checks) || {};
    Object.assign(O, { id: null, spec: null, cands: {}, orig: {}, peakKey: null });
    S.nextId = 1 + Math.max(0, ...S.notes.filter((n) => n.id.startsWith('u')).map((n) => +n.id.slice(1)));
    S.sel.clear(); S.pedalSel = null; S.undo = []; S.redo = []; S.cursor = 0; S.view.t0 = 0;
    // モデルのペダルの出力があれば「ペダルを再調整」を出す
    S.pedalRefine = false;
    api(`/api/projects/${encodeURIComponent(d.name)}/refine_pedal`).then((r) => r.json())
      .then((r) => { S.pedalRefine = !!r.available; updatePanel(); }).catch(() => {});
    // 弾いた音の音域がピアノロールに入るようにする(楽譜があればページの楽譜の分だけ低くなるので、その後でも合わせ直す)
    showScorePanel();
    fitPitch();
    S.autoStopped = false; S.autoAt = null; S.midiStale = false; clearTimeout(autosaveTimer);
    clampView(); setDirty(false);
    history.replaceState(null, '', `?p=${encodeURIComponent(d.name)}`);
    $('proj-name').textContent = `${d.name}(${Math.round(d.duration)} 秒)` + (sv ? ` 保存 ${sv.saved_at}` : '') + startLabel(d.start);
    $('proj-name').classList.remove('none');
    document.body.classList.remove('noproj');
    $('btn-open').classList.remove('primary');
    $('link-midi').classList.toggle('disabled', !sv);
    $('link-midi').href = `/api/projects/${encodeURIComponent(d.name)}/midi`;
    S.viewer = d; S.score = !!d.score; S.judg = (sv && sv.judgments) || {}; S.judgHist = (sv && sv.judgments_history) || []; S.diffs = []; S.measures = []; S.active = null; S.ghost = null;
    setLinks([]); setStrip(''); resetHarm();
    $('sheet-orig').innerHTML = ''; $('sheet-perf').innerHTML = '';
    showScorePanel(); renderDiffs(); updateViewerLink();
    updatePanel(); draw();
    const [ab, rr] = await Promise.all([api(`/api/projects/${encodeURIComponent(name)}/audio`),
                                        api(`/api/projects/${encodeURIComponent(name)}/roll`)]);
    buildRoll(await rr.arrayBuffer(), +rr.headers.get('X-Frames'), +rr.headers.get('X-Keys'), +rr.headers.get('X-Fps'));
    await decodeAudio(await ab.arrayBuffer());
    draw();
    status(`${d.name}: ${S.notes.length} 音。スペースで再生、ダブルクリックで音を追加、Delete で削除。` +
           (S.score ? ' 楽譜と照合しています…' : ' 楽譜を指定すると、楽譜との違いを確認できます。'));
    if (S.score) await compareScore();
  } catch (err) {
    status('開けませんでした: ' + err.message);
    if (!S.name) showOpen();   // 何も開いていなければ「開く」画面に戻る
  }
}

// ---- 既存の MIDI を出発点にしたプロジェクト(start.mid)。音の由来は 'start'(id は i<番号>)
const isBase = (n) => n.src === 'model' || n.src === 'start';   // 消すと「削除」に数える元の音
const fmtLag = (s) => `${s >= 0 ? '+' : ''}${Math.round(s * 1000)}ms`;

function startLabel(st) {
  if (!st) return '';
  const name = (st.path || 'MIDI').split(/[\\/]/).pop();
  return `  出発点: ${name}` + (st.applied_lag ? `(ずれ ${fmtLag(st.applied_lag)} を補正)` : st.applied_lag === 0 ? '(ずれは補正せず)' : '');
}

// 推定したずれ(MIDI の時刻 - 録音の時刻)を見せて、補正するかを選ばせる。選んだら読み直したものを返す
async function askStartLag(d) {
  const est = (d.start && d.start.estimate) || {};
  const ok = est.lag != null;
  const lines = [];
  if (ok) {
    lines.push(`MIDI の時刻が録音より ${fmtLag(est.lag)} ずれています(MIDI の時刻 - 録音の時刻。補正すると、音符とペダルを ${Math.round(Math.abs(est.lag) * 1000)}ms ${est.lag >= 0 ? '早め' : '遅らせ'}ます)。`);
    lines.push(`確からしさ: モデルの音と対応の取れた音 ${Math.round(est.matched * 100)}%(${est.n_matched}/${est.n_notes} 音。ずらさないときは ${Math.round(est.matched_at_zero * 100)}%)、対応の差の四分位範囲 ${est.spread_ms}ms`);
    lines.push(`推定の方法: ${est.method}`);
  } else {
    lines.push('ずれを推定できませんでした' + (est.error ? `(${est.error})` : '(モデルの音と対応の取れる音がありません)') + '。');
  }
  lines.push('MIDI のファイルは書き換えません(プロジェクトの中の複製の時刻を、画面でずらすだけです)。保存した後は変えられません。');
  const choice = await askChoice('出発点の MIDI と録音の時刻のずれ', lines.join('\n'),
    ok ? [['apply', 'ずれを補正する', true], ['keep', '補正しない']] : [['keep', '補正しない', true]]);
  await api(`/api/projects/${encodeURIComponent(d.name)}/start_lag`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ apply: choice === 'apply' }) });
  return (await api(`/api/projects/${encodeURIComponent(d.name)}`)).json();
}

// 選択肢の小さな画面(#confirm を使う)。choices: [[値, 文言, 主なものか]]。Esc は最後の選択肢
function askChoice(title, detail, choices) {
  const dlg = $('confirm');
  $('confirm-msg').textContent = title;
  $('confirm-detail').textContent = detail;
  const btns = $('confirm-buttons');
  btns.innerHTML = '';
  return new Promise((resolve) => {
    const done = (c) => { dlg.hidden = true; window.removeEventListener('keydown', onKey, true); resolve(c); };
    const onKey = (e) => {
      e.stopPropagation();
      if (e.key === 'Escape') { e.preventDefault(); done(choices[choices.length - 1][0]); }
    };
    for (const [c, label, primary] of choices) {
      const b = document.createElement('button');
      b.textContent = label; b.dataset.choice = c;
      if (primary) b.className = 'primary';
      b.onclick = () => done(c);
      btns.appendChild(b);
    }
    window.addEventListener('keydown', onKey, true);
    dlg.hidden = false;
    (btns.querySelector('.primary') || btns.lastChild).focus();
  });
}

// 「楽譜と比べる」: 楽譜と保存した MIDI のパスを score_viewer に渡す(保存があり楽譜があるときだけ有効)
function updateViewerLink() {
  const a = $('link-viewer'), v = S.viewer;
  if (!v) return;
  const ok = !!(S.score && v.saved);
  a.classList.toggle('disabled', !ok);
  a.title = !S.score ? '楽譜が指定されていないので、楽譜とは比べられません' : !ok ? '保存すると、保存した MIDI を楽譜と比べられます' : '最後に保存(⌘S)した MIDI を score_viewer で楽譜と比べる(新しいタブ)' + (S.midiStale ? '。自動保存した後の変更は含まれません' : '');
  a.href = ok ? v.viewer_url + '?score=' + encodeURIComponent('file:' + v.score_file) + '&perf=' + encodeURIComponent('file:' + v.midi_file) : '#';
}

async function save() {
  if (!S.name) return;
  clearTimeout(autosaveTimer);
  pruneOnsetChecks();
  const body = projectBody();
  const name = S.name;
  try {
    // 別の画面で先に保存されていたら(409)、上書きするか、やめて読み直すかを選ばせる
    const res = await sendChecked((o) => fetch(`/api/projects/${encodeURIComponent(name)}/save`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ...body, base_mtime: S.savedMtime, overwrite: !!o.overwrite }) }),
    { labels: { overwrite: '上書き', cancel: 'やめて読み直す' },
      onCancel: () => { status('保存をやめました。'); return openProject(name); } });
    if (!res) return;
    const r = await res.json();
    S.savedMtime = r.saved_mtime;
    S.meta = { ...S.meta, edits: r.edits || undefined };
    S.autoStopped = false; S.autoAt = null; S.midiStale = false;
    setDirty(false); updatePanel();
    $('link-midi').classList.remove('disabled');
    S.viewer.saved = true; updateViewerLink();
    status(`保存しました(${r.saved_at}): ${r.midi}`);
  } catch (err) { status('保存に失敗しました: ' + err.message); if (S.dirty) scheduleAutosave(); }
}


// ---- MIDI の書き出し(今の画面の音符とペダルを、好きな場所に。project.json は保存しない)
// 既定の書き出し先: 前回の書き出し先 > 元の録音の隣(サーバーが S.exportPath に入れる)
function askExportPath(path, dirty, kind = 'midi') {
  const dlg = $('export'), inp = $('export-path'), mix = kind === 'mix', view = kind === 'view';
  $('export-msg').textContent = view ? '共有用 HTML を書き出す' : mix ? '合成音源を書き出す' : 'MIDI を書き出す';
  $('export-view').hidden = !view;
  $('export-detail').textContent = (view
    ? 'ピアノロール・違いの一覧と判定・楽譜(あれば)・記録を、見るだけの1枚の HTML にして書き出します(サーバーなしで開けます)。project.json は保存しません'
    : mix
    ? '録音と、今の画面の音符の合成音を、今の音量の比で重ねた WAV を書き出します(長さは録音と同じ)。project.json は保存しません'
    : '今の画面の音符とペダルを書き出します。project.json は保存しません') +
    (dirty ? '(保存していない変更を含みます)' : '') + (view ? '。拡張子がなければ .html を付けます。' : mix ? '。拡張子がなければ .wav を付けます。' : '。拡張子がなければ .mid を付けます。');
  inp.value = path;
  return new Promise((resolve) => {
    const done = (v) => { dlg.hidden = true; window.removeEventListener('keydown', onKey, true); resolve(v); };
    const onKey = (e) => {
      e.stopPropagation();
      if (e.key === 'Escape') { e.preventDefault(); done(null); }
      else if (e.key === 'Enter' && e.target === inp) { e.preventDefault(); done(inp.value.trim() || null); }
    };
    $('export-ok').onclick = () => done(inp.value.trim() || null);
    $('export-cancel').onclick = () => done(null);
    window.addEventListener('keydown', onKey, true);
    dlg.hidden = false;
    inp.focus(); inp.select();
  });
}

async function exportMidi() {
  if (!S.name) return;
  const name = S.name;
  let path = S.exportPath;
  while (true) {
    path = await askExportPath(path, S.dirty);
    if (!path) return;
    let again = false;
    try {
      const res = await sendChecked((o) => fetch(`/api/projects/${encodeURIComponent(name)}/export`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ notes: S.notes, pedal: S.pedal, path, ...o }) }),
      { labels: { rename: '別名で書き出す', overwrite: '上書き', cancel: '書き出し先を選び直す' },
        onCancel: () => { again = true; } });
      if (!res) { if (again) continue; return; }
      const r = await res.json();
      S.exportPath = r.path;
      S.meta = { ...S.meta, exports: [...((S.meta || {}).exports || []), r] };
      status(`書き出しました(${r.notes} 音${S.dirty ? '、保存していない変更を含む' : ''}): ${r.path}`);
      return;
    } catch (err) { status('書き出せませんでした: ' + err.message); }
  }
}

// ---- 合成音源の書き出し(録音 + 今の画面の音符の合成音 -> 16bit の WAV)
// 合成はブラウザの OfflineAudioContext で行い(再生と同じ voice() と音量の比)、サーバーは WAV を受け取って書くだけ。
// 録音の長さ・標本化周波数のまま。長い録音で固まらないよう、MIDI の音は一定の区間ごとに予定入れし、その区切りで進み具合を出す
const MIX_CHUNK = 10;   // 秒

async function renderMix(notes, onProgress) {
  const buf = S.audioBuf, sr = buf.sampleRate, ch = Math.min(2, buf.numberOfChannels), len = buf.length;
  const ctx = new OfflineAudioContext(ch, len, sr);
  const comp = ctx.createDynamicsCompressor(); comp.connect(ctx.destination);
  const synth = ctx.createGain(); synth.gain.value = +$('vol-midi').value; synth.connect(comp);
  const rec = ctx.createGain(); rec.gain.value = +$('vol-audio').value; rec.connect(ctx.destination);
  const src = ctx.createBufferSource(); src.buffer = buf; src.connect(rec); src.start(0);
  const sorted = notes.filter((n) => n.on < buf.duration).sort((a, b) => a.on - b.on);
  let qi = 0;
  const schedule = (until) => {
    while (qi < sorted.length && sorted[qi].on < until) {
      const n = sorted[qi++];
      voice(Math.max(0, n.on), n.off - n.on, n.pitch, n.vel, synth, ctx);
    }
  };
  schedule(MIX_CHUNK);
  const total = buf.duration;
  for (let t = MIX_CHUNK; t < total - 0.1; t += MIX_CHUNK) {
    ctx.suspend(t).then(() => { schedule(t + MIX_CHUNK); onProgress(t / total); ctx.resume(); });
  }
  const out = await ctx.startRendering();
  onProgress(1);
  return out;
}

// 16bit の WAV にする。振幅が 1 を超えるときは、全体を 1 に収まるように小さくする(戻り値の scale)
function encodeWav16(ab) {
  const ch = ab.numberOfChannels, n = ab.length, data = [];
  let peak = 0;
  for (let c = 0; c < ch; c++) {
    const x = ab.getChannelData(c); data.push(x);
    for (let i = 0; i < n; i++) { const a = Math.abs(x[i]); if (a > peak) peak = a; }
  }
  const scale = peak > 1 ? 1 / peak : 1;
  const out = new DataView(new ArrayBuffer(44 + n * ch * 2));
  const str = (o, t) => { for (let i = 0; i < t.length; i++) out.setUint8(o + i, t.charCodeAt(i)); };
  str(0, 'RIFF'); out.setUint32(4, 36 + n * ch * 2, true); str(8, 'WAVE'); str(12, 'fmt ');
  out.setUint32(16, 16, true); out.setUint16(20, 1, true); out.setUint16(22, ch, true);
  out.setUint32(24, ab.sampleRate, true); out.setUint32(28, ab.sampleRate * ch * 2, true);
  out.setUint16(32, ch * 2, true); out.setUint16(34, 16, true); str(36, 'data'); out.setUint32(40, n * ch * 2, true);
  let o = 44;
  for (let i = 0; i < n; i++) for (let c = 0; c < ch; c++) {
    out.setInt16(o, Math.max(-32768, Math.min(32767, Math.round(data[c][i] * scale * 32767))), true); o += 2;
  }
  return { blob: new Blob([out.buffer], { type: 'audio/wav' }), scale };
}

async function exportMix() {
  if (!S.name) return;
  if (!S.audioBuf) { status('録音が読み込まれていません。'); return; }
  if (player.playing) player.stop();
  const name = S.name;
  let path = S.mixPath, wav = null;
  while (true) {
    path = await askExportPath(path, S.dirty, 'mix');
    if (!path) return;
    if (!wav) {
      const ov = $('overlay');
      ov.hidden = false;
      try {
        $('overlay-msg').textContent = '合成音源を作っています';
        $('overlay-detail').textContent = `録音 ${Math.round(S.audioBuf.duration)} 秒、MIDI ${S.notes.length} 音。ブラウザの中で合成します。`;
        $('overlay-progress').value = 0;
        wav = encodeWav16(await renderMix(S.notes, (p) => { $('overlay-progress').value = p; }));
      } catch (err) { status('合成できませんでした: ' + err.message); return; } finally { ov.hidden = true; }
    }
    let again = false;
    try {
      const url = `/api/projects/${encodeURIComponent(name)}/export_mix?path=`;
      const res = await sendChecked((o) => fetch(url + encodeURIComponent(path) +
        (o.rename ? '&rename=' + encodeURIComponent(o.rename) : '') + (o.overwrite ? '&overwrite=1' : ''),
      { method: 'POST', headers: { 'Content-Type': 'audio/wav' }, body: wav.blob }),
      { labels: { rename: '別名で書き出す', overwrite: '上書き', cancel: '書き出し先を選び直す' },
        onCancel: () => { again = true; } });
      if (!res) { if (again) continue; return; }
      const r = await res.json();
      S.mixPath = r.path;
      S.meta = { ...S.meta, mix_exports: [...((S.meta || {}).mix_exports || []), r] };
      status(`合成音源を書き出しました(${r.seconds} 秒、${r.sr} Hz${wav.scale < 1 ? `、音が大きすぎたので ${wav.scale.toFixed(2)} 倍に` : ''}${S.dirty ? '、保存していない変更を含む' : ''}): ${r.path}`);
      return;
    } catch (err) { status('書き出せませんでした: ' + err.message); }
  }
}

// ---- 共有用 HTML の書き出し(見るだけの1枚の HTML。T15)
// 今の画面の音符・ペダル・判定を送り、サーバーが照合(楽譜があるとき)して view.py で組み立てる。録音の埋め込みは任意
async function exportView() {
  if (!S.name) return;
  if (player.playing) player.stop();
  const name = S.name, info = S.viewInfo || {};
  let path = S.viewPath;
  $('export-audio').checked = false;
  $('export-audio-size').textContent = `録音は ${fmtSize(info.audio_bytes)} の WAV です。` + (info.ffmpeg
    ? 'ffmpeg で mp3 に縮めて埋め込みます(縮めた後の大きさは書き出した後に表示します)。'
    : 'ffmpeg がないので、WAV のまま埋め込みます(この大きさの約 1.33 倍の HTML になります。brew install ffmpeg で縮められます)。');
  while (true) {
    path = await askExportPath(path, S.dirty, 'view');
    if (!path) return;
    const withAudio = $('export-audio').checked;
    let again = false;
    const ov = $('overlay');
    try {
      const res = await sendChecked(async (o) => {
        ov.hidden = false;
        $('overlay-msg').textContent = '共有用 HTML を作っています';
        $('overlay-detail').textContent = (S.score ? '楽譜と照合して楽譜を描いています。' : '') + (withAudio ? '録音を埋め込みます。' : '') + 'しばらくお待ちください。';
        $('overlay-progress').removeAttribute('value');
        try {
          return await fetch(`/api/projects/${encodeURIComponent(name)}/export_view`, {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ notes: S.notes, pedal: S.pedal, judgments: S.judg, onset_checks: S.onsetChecks,
                                   include_audio: withAudio, dirty: S.dirty, path, ...o }) });
        } finally { ov.hidden = true; }
      },
      { labels: { rename: '別名で書き出す', overwrite: '上書き', cancel: '書き出し先を選び直す' },
        onCancel: () => { again = true; } });
      if (!res) { if (again) continue; return; }
      const r = await res.json();
      S.viewPath = r.path;
      S.meta = { ...S.meta, view_exports: [...((S.meta || {}).view_exports || []), r] };
      status(`共有用 HTML を書き出しました(${r.notes} 音、${fmtSize(r.bytes)}${r.audio ? `、録音を ${r.audio} で埋め込み` : '、録音なし'}${S.dirty ? '、保存していない変更を含む' : ''}): ${r.path}`);
      return;
    } catch (err) { status('書き出せませんでした: ' + err.message); }
  }
}

// ---- 録音の波形(目盛りの下の帯)
// 256 標本ごとの最小・最大をあらかじめ求めておき、縮小表示ではそれを、拡大表示では標本そのものを使う
function buildPeaks() {
  const x = S.audioBuf.getChannelData(0), B = 256, n = Math.ceil(x.length / B);
  const mn = new Float32Array(n), mx = new Float32Array(n);
  let peak = 1e-6;
  for (let i = 0; i < n; i++) {
    let a = 1, b = -1;
    for (let j = i * B, e = Math.min(x.length, j + B); j < e; j++) { const v = x[j]; if (v < a) a = v; if (v > b) b = v; }
    mn[i] = a; mx[i] = b; peak = Math.max(peak, -a, b);
  }
  // 縦の倍率の基準は、256 標本ごとの山の 99.5% 点(1つだけ飛び抜けた山で全体が小さくならないように)
  const amps = Float32Array.from(mx, (v, i) => Math.max(v, -mn[i])).sort();
  const ref = Math.max(1e-6, amps[Math.min(amps.length - 1, Math.floor(amps.length * 0.995))] || peak);
  S.peaks = { B, mn, mx, peak, ref, sr: S.audioBuf.sampleRate, x };
}

// 波形の倍率を1段ずつ変える(dB は一番上の次)
let waveStepAt = 0;
function stepWaveGain(d) {
  const now = performance.now();
  if (now - waveStepAt < 120) return;   // トラックパッドで一度に何段も動かないように
  waveStepAt = now;
  const sel = $('wave-gain'), i = Math.min(sel.options.length - 1, Math.max(0, sel.selectedIndex + d));
  if (i !== sel.selectedIndex) { sel.selectedIndex = i; draw(); status(`波形の縦の倍率: ${sel.options[i].textContent}`); }
}

function drawWave() {
  const y0 = RULER, h = WAVE, mid = y0 + h / 2;
  ctx2.fillStyle = '#fff'; ctx2.fillRect(KEYW, y0, W - KEYW, h);
  ctx2.fillStyle = COLOR.grid; ctx2.fillRect(KEYW, y0 + h - 1, W - KEYW, 1);
  // 選んだ音・違いの時間範囲を薄く示す
  const spans = S.notes.filter((n) => S.sel.has(n.id)).map((n) => [n.on, n.off]);
  if (S.ghost) spans.push([S.ghost.on, S.ghost.off]);
  if (S.pedalSel !== null) spans.push(S.pedal[S.pedalSel]);
  ctx2.fillStyle = 'rgba(237, 161, 0, .22)';
  for (const [a, b] of spans) ctx2.fillRect(xOf(a), y0, Math.max(2, (b - a) * S.view.pps), h - 1);
  if (S.score && S.measures.length) {
    ctx2.fillStyle = MEASURE_COLOR;
    for (const m of S.measures) { const x = Math.round(xOf(m.t0)); if (x >= KEYW && x <= W) ctx2.fillRect(x, y0, 1, h); }
  }
  if (!S.peaks) return;
  // 縦の倍率: ×1 は録音のほぼ全体(山の 99.5%)が収まる。×4・×16 は弱い音を見るため。収まらない所は上下の端を赤くする。
  // dB は録音全体の最大からの dB(-40dB で 0)で、強い音の山と弱い音を一度に見る
  const P = S.peaks, mode = $('wave-gain').value, gain = mode === 'db' ? 1 : +mode, amp = (h / 2 - 3) * gain / P.ref;
  const DB = 40, dbv = (v) => { const r = Math.abs(v) / P.peak; return r <= 0 ? 0 : Math.sign(v) * Math.max(0, 1 + 20 * Math.log10(r) / DB); };
  const yOfV = mode === 'db' ? (v) => mid - dbv(v) * (h / 2 - 3) : (v) => mid - v * amp;
  const clipped = [];
  const spp = P.sr / S.view.pps;   // 1 画素あたりの標本数
  ctx2.fillStyle = COLOR.text2;
  for (let px = KEYW; px < W; px++) {
    const s0 = Math.floor(tOf(px) * P.sr), s1 = Math.floor(tOf(px + 1) * P.sr);
    if (s1 <= 0 || s0 >= P.x.length) continue;
    let a = 1, b = -1;
    if (spp >= P.B) {
      for (let i = Math.max(0, Math.floor(s0 / P.B)), e = Math.min(P.mn.length, Math.ceil(s1 / P.B)); i < e; i++) {
        if (P.mn[i] < a) a = P.mn[i]; if (P.mx[i] > b) b = P.mx[i];
      }
    } else {
      for (let j = Math.max(0, s0), e = Math.min(P.x.length, Math.max(s1, s0 + 1)); j < e; j++) { const v = P.x[j]; if (v < a) a = v; if (v > b) b = v; }
    }
    if (b < a) continue;
    const yt0 = yOfV(b), yb0 = yOfV(a);
    const yt = Math.max(y0 + 1, yt0), yb = Math.min(y0 + h - 2, yb0);
    ctx2.fillRect(px, yt, 1, Math.max(1, yb - yt));
    if (yt0 < y0 + 1 || yb0 > y0 + h - 2) clipped.push(px);
  }
  if (clipped.length) {   // 表示の枠に収まらない(切れている)所
    ctx2.fillStyle = COLOR.weak;
    for (const px of clipped) { ctx2.fillRect(px, y0, 1, 2); ctx2.fillRect(px, y0 + h - 3, 1, 2); }
  }
  // 倍率の表示
  ctx2.fillStyle = COLOR.text2; ctx2.font = '10px "Hiragino Sans", sans-serif'; ctx2.textBaseline = 'top';
  ctx2.fillText(mode === 'db' ? `dB(最大 0 〜 -${DB})` : `×${gain}`.replace('×0.5', '×½'), KEYW + 4, y0 + 2);
}

// ---- 楽譜との照合
const KIND_LABEL = { missing: '抜け', extra: '余分', pitch: '弾き間違い', rhythm: 'リズム' };
const KIND_COLOR = { missing: '#E34948', extra: '#E34948', pitch: '#EB6834', rhythm: '#6250D6' };
const JUDG_LABEL = { fixed: '採譜を修正', performance: '演奏どおり', unknown: '不明' };
const kindsShown = new Set(['missing', 'extra', 'pitch', 'rhythm']);
let compareTimer = null, comparing = false, compareAgain = false;

function scheduleCompare() {
  if (!S.score || !$('auto-compare').checked) return;
  clearTimeout(compareTimer);
  compareTimer = setTimeout(compareScore, 1500);
}

async function compareScore() {
  if (!S.name || !S.score) return;
  if (comparing) { compareAgain = true; return; }
  comparing = true;
  status('楽譜と照合中…');
  try {
    const notes = S.notes.map((n) => ({ id: n.id, on: n.on, off: n.off, pitch: n.pitch, vel: n.vel }));
    const r = await (await api(`/api/projects/${encodeURIComponent(S.name)}/compare`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ notes }) })).json();
    S.diffs = r.diffs; S.measures = r.measures; lastFollow = null;
    setLinks(r.links); setStrip(r.strip_svg);
    for (const [id, svg] of [['sheet-orig', r.original_svg], ['sheet-perf', r.performance_svg]]) {
      const el = $(id), top = el.scrollTop;
      el.innerHTML = svg; el.scrollTop = top;
    }
    if (S.active && !S.diffs.some((d) => d.key === S.active)) { S.active = null; S.ghost = null; }
    renderDiffs(); draw();
    if (!HARM.loaded && !HARM.loading) loadHarm(); else if (harmLayout()) resize();   // 楽譜分析の帯(小節の時刻が要る)
    const todo = S.diffs.filter((d) => !S.judg[d.key]).length;
    status(`楽譜と照合しました(${r.seconds} 秒): 違い ${S.diffs.length} 件、うち未判定 ${todo} 件。J / K で順に見られます。`);
  } catch (err) { status('楽譜と照合できませんでした: ' + err.message); }
  comparing = false;
  if (compareAgain) { compareAgain = false; scheduleCompare(); }
}

// ピアノロールとページの楽譜の高さの比(ページの楽譜の割合)。境目のドラッグで変え、localStorage に覚える
const SPLIT_KEY = 'annotator.pageRatio';
const pageRatio = () => { const v = parseFloat(localStorage.getItem(SPLIT_KEY)); return Number.isFinite(v) ? Math.min(0.85, Math.max(0.1, v)) : 0.35; };   // 既定: ピアノロール(目盛り・波形・ペダルを含む)が約 2/3
function layoutSplit() {
  // 発音時刻の確認の欄を開いている間は、ページの楽譜を隠す(縦に収まらず、下の状態の行に重なるので)
  const panel = $('score-panel'), show = S.score && $('show-page').checked && $('onset-panel').hidden;
  panel.hidden = !show; $('split').hidden = !show;
  if (!show) return;
  const c = $('center'), fixed = [$('strip'), $('harm'), $('onset-panel'), $('split')].reduce((a, e) => a + (e.hidden ? 0 : e.offsetHeight), 0);
  panel.style.height = Math.round((c.clientHeight - fixed) * pageRatio()) + 'px';
}
function showScorePanel() {
  $('strip').hidden = !S.score || !$('show-strip').checked || !STRIP.svg;
  $('diff-empty').hidden = S.score;
  $('diff-tools').hidden = !S.score;
  $('score-tools').hidden = !S.score;
  $('btn-score').textContent = S.score ? '楽譜を変更…' : '楽譜を指定…';
  $('btn-score').classList.toggle('primary', !S.score && !!S.name);
  resize();
}

const activeDiff = () => S.diffs.find((d) => d.key === S.active);

function shownDiffs() {
  const st = $('diff-status').value;
  let ds = S.diffs.filter((d) => kindsShown.has(d.kind));
  if (st === 'todo') ds = ds.filter((d) => !S.judg[d.key]);
  if (st === 'done') ds = ds.filter((d) => S.judg[d.key]);
  if ($('diff-sort').value === 'doubt') {
    // 確認が必要な順: 提案の確からしさが 0.5 に近いもの(どちらとも言えないもの)から
    const doubt = (d) => d.confidence === null || d.confidence === undefined ? 1 : Math.abs(d.confidence - 0.5);
    ds = ds.slice().sort((a, b) => doubt(a) - doubt(b));
  }
  return ds;
}

function renderDiffs() {
  if (!S.score) { $('diff-list').innerHTML = ''; $('diff-detail').hidden = true; return; }
  const cnt = (k) => S.diffs.filter((d) => d.kind === k).length;
  const done = S.diffs.filter((d) => S.judg[d.key]).length;
  $('diff-summary').textContent = `違い ${S.diffs.length} 件(判定済み ${done})`;
  $('diff-kinds').innerHTML = Object.keys(KIND_LABEL).map((k) =>
    `<label><input type="checkbox" data-k="${k}" ${kindsShown.has(k) ? 'checked' : ''}><span style="color:${KIND_COLOR[k]}">●</span>${KIND_LABEL[k]} ${cnt(k)}</label>`).join('');
  $('diff-kinds').querySelectorAll('input').forEach((el) => {
    el.onchange = () => { el.checked ? kindsShown.add(el.dataset.k) : kindsShown.delete(el.dataset.k); renderDiffs(); };
  });
  const ol = $('diff-list');
  ol.innerHTML = '';
  for (const d of shownDiffs().slice(0, 500)) {
    const li = document.createElement('li');
    const j = S.judg[d.key];
    li.className = d.key === S.active ? 'active' : '';
    li.innerHTML = `<div class="head"><span class="kind" style="color:${KIND_COLOR[d.kind]}">● ${KIND_LABEL[d.kind]}</span>` +
      `<span class="m">${d.measure}小節 ${(d.beat + 1).toFixed(2).replace(/\.?0+$/, '')}拍</span>` +
      `<span class="badge ${j ? j.status : ''}">${j ? JUDG_LABEL[j.status] : '未判定'}</span></div>` +
      `<div class="desc"></div><div class="why"></div>`;
    li.querySelector('.desc').textContent = d.desc;
    li.querySelector('.why').textContent = d.reason;
    li.onclick = () => selectDiff(d);
    ol.appendChild(li);
  }
  renderDetail();
}

function renderDetail() {
  const d = activeDiff(), box = $('diff-detail');
  if (!d) { box.hidden = true; return; }
  box.hidden = false;
  const j = S.judg[d.key];
  box.innerHTML = `<div class="title"></div><div class="why"></div><div class="acts"></div>`;
  box.querySelector('.title').textContent = `${KIND_LABEL[d.kind]} ${d.measure}小節: ${d.desc}` + (j ? `(${JUDG_LABEL[j.status]})` : '');
  box.querySelector('.why').textContent = d.reason;
  const acts = box.querySelector('.acts');
  const btn = (label, title, fn, rec) => {
    const b = document.createElement('button'); b.textContent = label + (rec ? '・おすすめ' : ''); b.title = title; b.onclick = fn;
    if (rec) b.classList.add('rec');
    acts.appendChild(b);
  };
  // 録音に手がかりのない抜けは、足して正しいのが約 3 割なので「演奏どおり」を先に勧める(T24・T28)
  const recPerf = d.recommend === 'performance';
  const perf = () => btn('演奏どおり(O)', '奏者がそのように弾いた。MIDI は直さない', () => judge(d, 'performance'), recPerf);
  if (recPerf) perf();
  if (d.suggestion) btn(d.suggestion.label + '(A)', '採譜の誤りとして、提案どおりに MIDI を直す', () => applySuggestion(d));
  if (!recPerf) perf();
  btn('不明(U)', '録音を聴いても判断できない', () => judge(d, 'unknown'));
  btn('前後を再生(P)', '録音と MIDI をこの付近で再生する', () => playAroundDiff());
  if (j) btn('判定を取り消す', '', () => judge(d, null));
}

function diffTime(d) {
  if (d.time !== undefined && d.time !== null) return d.time;
  const m = S.measures.find((x) => String(x.n) === String(d.measure));
  return m ? m.t0 : S.cursor;
}

function selectDiff(d) {
  S.active = d.key;
  S.ghost = d.suggestion && d.suggestion.action === 'add' ? d.suggestion.note : null;
  const t = diffTime(d);
  const span = (W - KEYW) / S.view.pps;
  S.view.t0 = t - span * 0.35; S.cursor = Math.max(0, t - 0.5);
  const pitch = d.suggestion && d.suggestion.note ? d.suggestion.note.pitch
    : (S.notes.find((n) => n.id === d.note_id) || {}).pitch;
  if (pitch) S.view.y0 = (HI - pitch) * S.view.rowH - (rollBottom() - TOP) / 2;
  S.sel = new Set(d.note_id && S.notes.some((n) => n.id === d.note_id) ? [d.note_id] : []);
  S.pedalSel = null;
  clampView();
  revealMeasure($('sheet-orig'), d.measure, true);
  revealMeasure($('sheet-perf'), d.measure, true);
  updatePanel(); renderDiffs(); draw();
  const li = $('diff-list').querySelector('li.active');
  if (li) li.scrollIntoView({ block: 'nearest' });
}

function stepDiff(k) {
  const ds = shownDiffs();
  if (!ds.length) return;
  const i = ds.findIndex((d) => d.key === S.active);
  selectDiff(ds[Math.min(ds.length - 1, Math.max(0, i < 0 ? 0 : i + k))]);
}

function judge(d, status) {
  if (!d) return;
  pushUndo(false);
  if (status) S.judg[d.key] = { status, kind: d.kind, measure: d.measure, desc: d.desc, at: new Date().toISOString() };
  else delete S.judg[d.key];
  renderDiffs();
  if (status && $('diff-status').value === 'todo') stepDiff(0);
}

// 提案を当てはめる。足す音は録音から求めた発音時刻・ベロシティ(方法 A)・離鍵で置く
async function applySuggestion(d, quiet = false) {
  if (!d || !d.suggestion) return;
  const sg = d.suggestion;
  if (!quiet) pushUndo();
  if (sg.action === 'add') {
    const n = { id: 's' + S.nextId++, on: sg.note.on, off: sg.note.off, pitch: sg.note.pitch, vel: sg.note.vel,
                src: 'score', edited: true, refined: !sg.note.weak, weak: !!sg.note.weak, from_diff: d.key };
    S.notes.push(n);
  } else if (sg.action === 'delete') {
    const n = S.notes.find((x) => x.id === d.note_id);
    if (n && isBase(n)) S.deleted.push({ id: n.id, on: n.on, off: n.off, pitch: n.pitch, vel: n.vel, from_diff: d.key });
    S.notes = S.notes.filter((x) => x.id !== d.note_id);
    pruneOnsetChecks();
  } else if (sg.action === 'set_pitch') {
    const n = S.notes.find((x) => x.id === d.note_id);
    if (n) { n.pitch = sg.pitch; markEdited(n); n.from_diff = d.key; }
  } else if (sg.action === 'merge') {   // 割れた音: 前後の同じ音とつなぐ(相手がもうなければ、この音を消すだけ)
    const other = S.notes.find((x) => x.id === sg.into), n = S.notes.find((x) => x.id === d.note_id);
    if (other && n) { const k = mergeNotes([other.id, n.id], true); if (k) k.from_diff = d.key; }
    else if (n) {
      if (isBase(n)) S.deleted.push({ id: n.id, on: n.on, off: n.off, pitch: n.pitch, vel: n.vel, from_diff: d.key });
      S.notes = S.notes.filter((x) => x.id !== d.note_id);
      pruneOnsetChecks();
    }
  }
  S.judg[d.key] = { status: 'fixed', kind: d.kind, measure: d.measure, desc: d.desc, action: sg.action, at: new Date().toISOString() };
  if (quiet) return;
  S.ghost = null;
  if (sg.action === 'set_pitch') await refine([d.note_id]);   // 新しい音高で録音に合わせ直す
  updatePanel(); renderDiffs(); draw();
  if ($('diff-status').value === 'todo') stepDiff(0);
}

const SURE = 0.9;   // まとめて当てはめてよい提案の信頼度(検証での正しさ)
async function applyShown() {
  // まとめて当てはめるのは、検証で 9 割以上正しかった段の提案だけ(余分な音で発音の出力の山が 0.7 未満の削除・つなぐ 98% など。
  // 抜けた音を足す提案は最良の段でも 75% 程度なので、1件ずつ確かめる。T26)
  const pending = shownDiffs().filter((d) => d.suggestion && !S.judg[d.key]);
  const ds = pending.filter((d) => (d.confidence || 0) >= SURE);
  if (!ds.length) { status(`確かな提案(検証で ${SURE * 100}% 以上正しい段)で未判定のものはありません。残りは1件ずつ確かめてください。`); return; }
  const n = { add: 0, delete: 0, set_pitch: 0, merge: 0 };
  ds.forEach((d) => n[d.suggestion.action]++);
  if (!confirm(`一覧に出ている未判定の提案のうち、確かなもの ${ds.length} 件を当てはめます(消す ${n.delete}、つなぐ ${n.merge}、` +
               `足す ${n.add}、音高を直す ${n.set_pitch})。\n` +
               `確かでない ${pending.length - ds.length} 件は残します(1件ずつ確かめてください)。よろしいですか?`)) return;
  pushUndo();
  for (const d of ds) await applySuggestion(d, true);
  const ids = ds.filter((d) => d.suggestion.action === 'set_pitch').map((d) => d.note_id);
  if (ids.length) await refine(ids);
  S.ghost = null;
  updatePanel(); renderDiffs(); draw();
  status(`${ds.length} 件の提案を当てはめました。元に戻す(⌘/Ctrl+Z)で取り消せます。`);
}

function playAroundDiff() {
  const d = activeDiff();
  if (!d) return;
  S.cursor = Math.max(0, diffTime(d) - 1.0);
  player.play(S.cursor, 2.5);
}

// ---- 楽譜の表示: 小節の位置、強調、クリックでその時刻へ、再生に追従
function measureEl(sheet, n) { return sheet.querySelector(`g.measure[data-n="${CSS.escape(String(n))}"]`); }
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
  el.style.left = (r.left - sr.left - 4) + 'px';
  el.style.top = (r.top - sr.top + sheet.scrollTop - 4) + 'px';
  el.style.width = (r.width + 8) + 'px';
  el.style.height = (r.height + 8) + 'px';
  return el;
}
function revealMeasure(sheet, n, flash) {
  const m = measureEl(sheet, n);
  if (!m || $('score-panel').hidden) return;
  const sr = sheet.getBoundingClientRect(), mr = measureRect(m);
  if (mr.top < sr.top + 10 || mr.bottom > sr.bottom - 10) sheet.scrollTop += mr.top - sr.top - 20;
  if (flash) {
    const el = placeBox(sheet, m, '');
    setTimeout(() => { el.style.opacity = 0; }, 1200);
    setTimeout(() => el.remove(), 2600);
  }
}
let lastFollow = null;
function followScore() {
  if (!S.score || !S.measures.length || $('score-panel').hidden) return;
  const m = S.measures.find((x) => S.cursor >= x.t0 && S.cursor < x.t1);
  if (!m || m.n === lastFollow) return;
  lastFollow = m.n;
  for (const sheet of [$('sheet-orig'), $('sheet-perf')]) {
    revealMeasure(sheet, m.n, false);
    const el = measureEl(sheet, m.n);
    if (el) placeBox(sheet, el, 'cur');
  }
}
for (const id of ['sheet-orig', 'sheet-perf']) {
  $(id).addEventListener('click', (e) => {
    if (id === 'sheet-orig' && clickScoreNote(e)) return;
    const g = e.target.closest('g.measure');
    if (!g) return;
    const m = S.measures.find((x) => String(x.n) === g.dataset.n);
    if (!m) return;
    const span = (W - KEYW) / S.view.pps;
    S.cursor = m.t0; S.view.t0 = m.t0 - span * 0.1; clampView();
    lastFollow = null; followScore(); draw();
    if (player.playing) player.play(S.cursor);
  });
}

// ---- 1段の楽譜(波形の上の帯)と、楽譜の音符と演奏の音の対応(照合の結果)
// 楽譜は横に送って、表示している時間の中央で、楽譜の位置と録音の時刻が揃うように置く。
// 倍率は、表示している時間の範囲の楽譜がおおよそ画面の幅に入るように選ぶ(ただし読める範囲に限る)。
// 楽譜と時刻の対応は、照合で対応した音符の「楽譜の横位置 -> 演奏の発音時刻」を、横位置も時刻も増える点だけ残して結ぶ。
const STRIP = { text: '', svg: null, vbW: 0, vbH: 0, k0: 1, noteX: new Map(), anchors: [], seq: -1, k: 1, left: 0, selKey: '' };
const STRIP_H = 110, LINK_H = 26;
const STRIP_RATIO = 120 / 110;   // 楽譜の幅は 1秒 = 段の高さ × これ(サーバーの描画と同じ。score.py の STRIP_RATIO)
const LINK = { list: [], byNote: new Map(), byScore: new Map() };
const pushMap = (m, k, v) => { if (!m.has(k)) m.set(k, []); m.get(k).push(v); };

function setLinks(links) {
  LINK.list = links || []; LINK.byNote = new Map(); LINK.byScore = new Map();
  for (const l of LINK.list) { pushMap(LINK.byNote, l.n, l.s); pushMap(LINK.byScore, l.s, l.n); }
  STRIP.seq = -1; STRIP.selKey = ''; playKey = '';   // 楽譜の SVG を描き直すので、色を付け直す
}

function setStrip(text) {
  STRIP.text = text || '';
  const view = $('strip-view');
  view.innerHTML = STRIP.text;
  STRIP.svg = view.querySelector('svg');
  const wasHidden = $('strip').hidden;
  $('strip').hidden = !S.score || !$('show-strip').checked || !STRIP.svg;
  if (wasHidden !== $('strip').hidden) { resize(); fitPitch(); }   // ピアノロールの高さが変わるので音域を合わせ直す
  STRIP.noteX = new Map(); STRIP.seq = -1; STRIP.selKey = '';
  if (!STRIP.svg || $('strip').hidden) return;
  const svg = STRIP.svg;
  const vb = svg.getAttribute('viewBox').split(/\s+/).map(Number);
  STRIP.vbW = vb[2]; STRIP.vbH = vb[3]; STRIP.k0 = (STRIP_H - 12) / STRIP.vbH;   // 上下に余白(符尾・連桁が切れないように)
  // 1 単位 = 1 画素で置いて、音符の横位置(符頭の中央)を測る
  svg.style.width = STRIP.vbW + 'px'; svg.style.height = STRIP.vbH + 'px'; svg.style.left = '0px';
  const base = svg.getBoundingClientRect().left;
  for (const g of svg.querySelectorAll('g.note[id^="n-"]')) {
    const r = (g.querySelector('.notehead') || g).getBoundingClientRect();
    if (r.width) STRIP.noteX.set(g.id.slice(2), r.left - base + r.width / 2);
  }
  draw();
}

// 楽譜の横位置(単位)と時刻の対応点。音を直すと変わるので、編集のたびに作り直す
function stripAnchors() {
  if (STRIP.seq === (S.editSeq || 0)) return STRIP.anchors;
  const on = new Map(S.notes.map((n) => [n.id, n.on]));
  const pts = [];
  for (const l of LINK.list) {
    const x = STRIP.noteX.get(l.s), t = on.get(l.n);
    if (x !== undefined && t !== undefined) pts.push([t, x]);
  }
  pts.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  const out = [];
  for (const p of pts) {   // 時刻も横位置も増える点だけ(和音のずれ・装飾音で戻る点は除く)
    const q = out[out.length - 1];
    if (!q || (p[0] > q[0] + 0.02 && p[1] > q[1] + 1)) out.push(p);
  }
  STRIP.anchors = out; STRIP.seq = S.editSeq || 0;
  return out;
}
// 時刻 -> 楽譜の横位置(対応点の間は直線で結ぶ。外側は既定の比 STRIP_RATIO で延ばす)
function stripX(t) {
  const a = STRIP.anchors, n = a.length;
  const r = STRIP.vbH * STRIP_RATIO;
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
  stripAnchors();
  const vw = W - KEYW, tl = S.view.t0, tr = tOf(W), tc = (tl + tr) / 2;
  const span = Math.max(1, stripX(tr) - stripX(tl));
  const k = Math.min(STRIP.k0, Math.max(STRIP.k0 * 0.45, vw / span));   // 段が帯より高くならず、小さすぎない
  const left = vw / 2 - stripX(tc) * k;
  STRIP.k = k; STRIP.left = left;
  const st = STRIP.svg.style;
  st.width = STRIP.vbW * k + 'px'; st.height = STRIP.vbH * k + 'px';
  st.left = left + 'px'; st.top = (STRIP_H - STRIP.vbH * k) / 2 + 'px';
  drawLinks();
}

// 楽譜の音符の色: 選んだ音に対応する音符(オレンジ)と、再生中に鳴っている音の音符(青)。1段の楽譜とページの元の楽譜
function markScoreNotes() {
  if (!S.score) return;
  markPlaying();
  const selKey = [...S.sel].join(',');
  if (selKey !== STRIP.selKey) {
    STRIP.selKey = selKey;
    for (const box of [$('strip-view'), $('sheet-orig')]) {
      for (const g of box.querySelectorAll('g.note.sel')) g.classList.remove('sel');
      for (const id of S.sel) for (const sid of LINK.byNote.get(id) || []) {
        const g = box.querySelector(`[id="n-${CSS.escape(sid)}"]`);
        if (g) g.classList.add('sel');
      }
    }
  }
}

// 再生中に鳴っている音(発音から離鍵まで)に対応する楽譜の音符を青くする(1段の楽譜とページの元の楽譜)
let playKey = '';
function markPlaying() {
  const t = S.cursor;
  const ids = player.playing ? S.notes.filter((n) => n.on <= t && t < n.off).flatMap((n) => LINK.byNote.get(n.id) || []) : [];
  const key = ids.join(',');
  if (key === playKey) return;
  playKey = key;
  for (const box of [$('strip-view'), $('sheet-orig')]) {
    for (const g of box.querySelectorAll('g.note.play')) g.classList.remove('play');
    for (const sid of ids) { const g = box.querySelector(`[id="n-${CSS.escape(sid)}"]`); if (g) g.classList.add('play'); }
  }
}

// 楽譜の音符(帯の下端)と演奏の音の発音時刻(目盛りの上端)を結ぶ線
function drawLinks() {
  const c = $('strip-links'), dpr = window.devicePixelRatio || 1;
  const w = c.clientWidth, h = LINK_H;
  if (c.width !== Math.round(w * dpr)) { c.width = Math.round(w * dpr); c.height = Math.round(h * dpr); }
  const g = c.getContext('2d');
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, w, h);
  const byId = new Map(S.notes.map((n) => [n.id, n]));
  const sx = (x) => KEYW + STRIP.left + x * STRIP.k;
  const sel = [];
  g.lineWidth = 1;
  for (const l of LINK.list) {
    const x = STRIP.noteX.get(l.s), n = byId.get(l.n);
    if (x === undefined || !n) continue;
    const a = sx(x), b = xOf(n.on);
    if ((a < KEYW && b < KEYW) || (a > w && b > w)) continue;
    if (S.sel.has(n.id)) { sel.push([a, b]); continue; }
    g.strokeStyle = l.err ? 'rgba(235,104,52,.8)' : 'rgba(82,81,78,.35)';
    g.beginPath(); g.moveTo(a, 0); g.lineTo(b, h); g.stroke();
  }
  g.strokeStyle = COLOR.user; g.lineWidth = 2;
  for (const [a, b] of sel) { g.beginPath(); g.moveTo(a, 0); g.lineTo(b, h); g.stroke(); }
  g.fillStyle = '#fff'; g.fillRect(0, 0, KEYW, h);
}

// 楽譜の音符のクリック: 対応する演奏の音を選ぶ。対応する音がなければ、その音符の違い(抜けなど)を開く
function clickScoreNote(e) {
  const g = e.target.closest('g.note[id^="n-"]');
  if (!g) return false;
  const sid = g.id.slice(2);
  const ids = (LINK.byScore.get(sid) || []).filter((id) => S.notes.some((n) => n.id === id));
  if (ids.length) {
    const ns = S.notes.filter((n) => ids.includes(n.id));
    S.sel = new Set(ids); S.pedalSel = null;
    const t = Math.min(...ns.map((n) => n.on)), span = (W - KEYW) / S.view.pps;
    if (t < S.view.t0 || t > S.view.t0 + span) S.view.t0 = t - span * 0.35;
    const p = ns[0].pitch, y = yOf(p);
    if (y < TOP || y + S.view.rowH > rollBottom()) S.view.y0 = (HI - p) * S.view.rowH - (rollBottom() - TOP) / 2;
    S.cursor = Math.max(0, t - 0.3);
    clampView(); updatePanel(); draw();
    status(`楽譜の音符 ${sid} に対応する音を選びました。`);
    return true;
  }
  const d = S.diffs.find((x) => (x.score_ids || []).includes(sid));
  if (d) { selectDiff(d); return true; }
  status(`楽譜の音符 ${sid} には、対応する演奏の音がありません。`);
  return true;
}
$('strip-view').addEventListener('click', (e) => {
  if (clickScoreNote(e)) return;
  const g = e.target.closest('g.measure');   // 音符以外: その小節の始めへ
  const m = g && S.measures.find((x) => String(x.n) === g.dataset.n);
  if (!m) return;
  S.cursor = m.t0; lastFollow = null; followScore(); draw();
  if (player.playing) player.play(S.cursor);
});

// 楽譜を指定する。src は {path}(サーバーの側のパス)か File。すでに楽譜があれば差し替えるかを確かめる
async function setScore(src) {
  if (!S.name) { status('先にプロジェクトを開いてください。'); return; }
  try {
    const url = `/api/projects/${encodeURIComponent(S.name)}/score`;
    const res = await sendChecked(async (o) => {
      if (o.overwrite && S.dirty) await autosave();   // 画面だけにある判定も、履歴に移せるように先に保存する
      return src instanceof Blob
      ? fetch(`${url}?name=${encodeURIComponent(src.name)}${o.overwrite ? '&overwrite=1' : ''}`, { method: 'POST', body: src })
      : fetch(url, { method: 'POST', body: JSON.stringify({ path: src.path, overwrite: !!o.overwrite }) });
    },
    { labels: { overwrite: '差し替える', cancel: 'やめる' }, onCancel: () => status('楽譜は差し替えませんでした。') });
    if (!res) return;
    const r = await res.json();
    if (r.judgments_history) {   // 差し替えで、前の楽譜への判定が履歴に移った
      S.judgHist = r.judgments_history; S.judg = {}; S.savedMtime = r.saved_mtime;
      renderDiffs();
    }
    S.score = true; resetHarm(); showScorePanel(); updateViewerLink();
    status(`楽譜を指定しました(${r.measures} 小節、${r.notes} 音)。照合します…`);
    await compareScore();
  } catch (err) { status('楽譜を指定できませんでした: ' + err.message); }
}

// ---- 採譜し直す(T08)
// 流れ: 未保存の変更の確認 -> しきい値とデバイスの画面(#retx)-> 修正があれば「修正を残す / 捨てる / やめる」->
//       サーバーで採譜し直す(進み具合は採譜と同じ #overlay)-> 新しい結果を読み込み直す。
// 修正の引き継ぎは、サーバーが保存してある project.json から行う(annotator/retranscribe.py)。
// そのため未保存の変更は、先に保存するか捨てるかを選んでもらう。

// #confirm を使った選択の画面。choices: [[値, 文言, 主ボタンか], ...]。Esc は 'cancel'
function askChoice(title, detail, choices) {
  const dlg = $('confirm'), btns = $('confirm-buttons');
  $('confirm-msg').textContent = title;
  $('confirm-detail').textContent = detail || '';
  btns.innerHTML = '';
  return new Promise((resolve) => {
    const done = (c) => { dlg.hidden = true; window.removeEventListener('keydown', onKey, true); resolve(c); };
    const onKey = (e) => { e.stopPropagation(); if (e.key === 'Escape') { e.preventDefault(); done('cancel'); } };
    let first = null;
    for (const [v, label, primary] of choices) {
      const b = document.createElement('button');
      b.textContent = label; b.dataset.choice = v;
      if (primary) { b.className = 'primary'; first = b; }
      b.onclick = () => done(v);
      btns.appendChild(b);
    }
    window.addEventListener('keydown', onKey, true);
    dlg.hidden = false;
    (first || btns.lastChild).focus();
  });
}

// しきい値とデバイスの画面。決めたら {onset, cand, device}、やめたら null
function retxDialog(info) {
  const dlg = $('retx'), dev = $('retx-device');
  $('retx-onset').value = info.onset_threshold;
  $('retx-cand').value = info.cand_threshold;
  dev.innerHTML = '';
  const add = (v, label, disabled) => { const o = document.createElement('option'); o.value = v; o.textContent = label; o.disabled = !!disabled; dev.appendChild(o); };
  add('', `変えない(${info.device || '不明'})`, !info.has_output);
  for (const d of info.devices) if (d !== info.device) add(d, d);
  dev.value = info.has_output ? '' : (info.devices[0] || '');
  const hint = () => {
    $('retx-device-hint').textContent = dev.value === ''
      ? '保存してあるモデルの出力から、しきい値だけ変えて決め直す(数秒)'
      : '採譜モデルを走らせ直す(録音の長さに応じて時間がかかる)';
  };
  dev.onchange = hint; hint();
  $('retx-detail').textContent = info.devices.length ? '' : '採譜モデル(torch)がないので、デバイスは変えられません。';
  return new Promise((resolve) => {
    const done = (v) => { dlg.hidden = true; window.removeEventListener('keydown', onKey, true); resolve(v); };
    const ok = () => {
      const onset = +$('retx-onset').value, cand = +$('retx-cand').value;
      if (!(onset > 0 && onset < 1 && cand > 0 && cand < 1)) { $('retx-detail').textContent = 'しきい値は 0 より大きく 1 より小さい値にしてください。'; return; }
      if (cand >= onset) { $('retx-detail').textContent = '見落としの候補のしきい値は、発音のしきい値より低くしてください。'; return; }
      done({ onset, cand, device: dev.value || null });
    };
    const onKey = (e) => {
      e.stopPropagation();   // 画面を開いている間は再生などの操作を受けない
      if (e.key === 'Escape') { e.preventDefault(); done(null); }
      if (e.key === 'Enter') { e.preventDefault(); ok(); }
    };
    $('retx-ok').onclick = ok;
    $('retx-cancel').onclick = () => done(null);
    window.addEventListener('keydown', onKey, true);
    dlg.hidden = false;
    $('retx-onset').focus();
  });
}

async function retranscribeProject() {
  if (!S.name) { status('先にプロジェクトを開いてください。'); return; }
  const name = S.name, url = `/api/projects/${encodeURIComponent(name)}/retranscribe`;
  if (S.dirty) {
    const c = await askChoice('保存していない変更があります',
      '採譜し直すときは、保存してある修正を引き継ぎます。保存していない変更は引き継がれません。',
      [['save', '保存してから続ける', true], ['skip', '保存せずに続ける'], ['cancel', 'やめる']]);
    if (c === 'cancel') return;
    if (c === 'save') { await save(); if (S.dirty) return; }
  }
  let info;
  try { info = await (await api(url)).json(); } catch (err) { status('採譜し直せません: ' + err.message); return; }
  const opt = await retxDialog(info);
  if (!opt) return;
  let keep = true;
  const e = info.edits;
  if (e.has_edits) {
    const parts = [['人が足した音', e.user], ['修正したモデルの音', e.modified], ['受け入れた候補', e.accepted],
                   ['削除した音', e.deleted], ['却下した候補', e.rejected], ['違いの判定', e.judgments], ['発音時刻の確認', e.onset_checks]]
      .filter(([, v]) => v).map(([k, v]) => `${k} ${v}`);
    if (e.pedal_edited) parts.push('ペダルの修正');
    const c = await askChoice('保存してある修正があります', parts.join('、') +
      '\n\n修正を残す: 人が足した・修正した音はそのまま残し、モデルの出力のままの音だけを新しい結果に入れ替えます。' +
      '削除・却下した音は、新しい結果の同じ音高・近い時刻(±50ms)の音も消します。\n' +
      '修正を捨てる: 新しい結果だけにします。\nどちらでも、前の結果は model.npz.bak と project.json.bak に残ります。',
      [['keep', '修正を残す', true], ['discard', '修正を捨てる'], ['cancel', 'やめる']]);
    if (c === 'cancel') return;
    keep = c === 'keep';
  }
  const before = S.notes.length;
  try {
    const res = await sendChecked((o) => fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ onset_threshold: opt.onset, cand_threshold: opt.cand, device: opt.device, keep,
                             base_mtime: S.savedMtime, overwrite: !!o.overwrite }) }),
    { labels: { overwrite: 'このまま採譜し直す', cancel: 'やめる' }, onCancel: () => status('採譜し直すのをやめました。') });
    if (!res) return;
    setDirty(false);   // 「保存せずに続ける」を選んだ変更は捨てる
    await openProject(name);
    const tr = (S.meta || {}).transcription || {};
    if (tr.at && S.name === name) {
      const r = tr.retranscribe || {};
      status(`採譜し直しました(発音のしきい値 ${tr.model_threshold}、候補 ${tr.cand_threshold}、` +
             `${tr.reused_output ? 'モデルの出力から決め直し' : `${tr.device} で採譜`}、${tr.elapsed_seconds} 秒): ` +
             `${before} 音 → ${S.notes.length} 音(モデルの音 ${tr.notes}、候補 ${tr.candidates})` +
             (r.project && r.keep ? `。残した修正 ${r.kept} 音、引き継いだ削除 ${r.deleted_carried + r.rejected_carried}` : '') +
             (r.project && !r.keep ? '。修正は捨てました' : ''));
    }
  } catch (err) { status('採譜し直せませんでした: ' + err.message); }
}

// ---- 発音時刻の確認(T10b): 選んだ1音の発音の前後を、拡大した波形とスペクトログラムで確かめて直す
// 波形は画面が持っている録音(S.peaks.x)から描く。スペクトログラムと手法ごとの候補時刻はサーバー(onset_check.py)から受け取る。
// 確認の印は S.onsetChecks[id] = {before, after, candidates, info, unclear, how, checked_at}。保存の本文の onset_checks に入れる
// (保存のときにサーバーが音高・ベロシティ・録音の識別を補う。記録の形は onset_eval.py)。時刻を直す操作と印は、
// ピアノロールと同じ元に戻す / やり直しの履歴に入る。確認の後にピアノロールで動かした音は「確認の後に動いた」として
// 未確認と同じに扱う(サーバーは after を今の時刻にし、moved_after_check と checked_after を付けて評価から除く)
const ONSET = {
  WAVE_H: 80, SPEC_H: 190, AXIS_H: 18, LEFT: KEYW,    // 左の余白は周波数の目盛り
  HALF: 0.4, MIN_W: 0.04, MAX_W: 4, PLAY: 0.5, NUDGE: 0.001, NUDGE_BIG: 0.01, MIN_LEN: 0.01,
  METHODS: ['partial_flux', 'kong_peak', 'broadband_flux'],   // 凡例の並び(実録音で正確だった順)
  COLORS: { partial_flux: '#1baf7a', kong_peak: '#2a78d6', broadband_flux: '#eda100' },
  HOW: { click: 'クリック', arrow: '矢印', ok: '今のまま', before: '確認前に戻す', unclear: '判定できない' },
};
const O = {
  open: false, id: null, win: null, spec: null, specSeq: 0, specTimer: null,
  cands: {},    // 音の ID → {pitch, t, res, loading, error}(候補はその音高・時刻で計算したもの)
  labels: {},   // 手法の名前(サーバーの METHOD_LABELS)
  orig: {},     // 音の ID → 欄で初めて見たときの発音時刻(確認前の時刻)
  peakKey: null, peak: 1,
};
S.onsetChecks = {};
const onsetPanel = $('onset-panel'), onsetView = $('onset-view'), onsetCanvas = $('onset-canvas');

function onsetTarget() {
  if (S.sel.size !== 1) return null;
  const id = [...S.sel][0];
  return S.notes.find((n) => n.id === id) || null;
}
const onsetW = () => Math.max(300, onsetView.clientWidth);
const onsetX = (t, w) => ONSET.LEFT + (t - O.win.t0) / (O.win.t1 - O.win.t0) * (w - ONSET.LEFT);
const onsetT = (x, w) => O.win.t0 + (x - ONSET.LEFT) / (w - ONSET.LEFT) * (O.win.t1 - O.win.t0);
const fmtMs = (d) => (d >= 0 ? '+' : '−') + Math.abs(d * 1000).toFixed(1) + 'ms';

function toggleOnset(open = !O.open) {
  O.open = open;
  onsetPanel.hidden = !open;
  $('btn-onset').classList.toggle('on', open);
  O.id = null;
  resize();   // ピアノロールの高さが変わる
  if (open) onsetSync();
}

// 選択が変わったとき・音が変わったとき(updatePanel から呼ぶ)
function onsetSync() {
  if (!O.open) return;
  const n = onsetTarget();
  $('onset-empty').hidden = !!n;
  $('onset-body').hidden = !n;
  if (!n) { O.id = null; renderOnsetInfo(null); return; }
  if (n.id !== O.id) {
    O.id = n.id;
    if (!(n.id in O.orig)) O.orig[n.id] = n.on;
    setOnsetWin(n.on - ONSET.HALF, n.on + ONSET.HALF);
  } else if (O.win && (n.on < O.win.t0 || n.on > O.win.t1)) {
    const w = O.win.t1 - O.win.t0;
    setOnsetWin(n.on - w / 2, n.on + w / 2);
  }
  ensureOnsetCands(n);
  renderOnsetInfo(n);
  scheduleOnsetRender();
}

// ---- 表示範囲とスペクトログラム
function setOnsetWin(t0, t1) {
  let w = Math.max(ONSET.MIN_W, Math.min(ONSET.MAX_W, t1 - t0));
  if (S.duration) w = Math.min(w, Math.max(ONSET.MIN_W, S.duration));
  t0 = Math.max(0, Math.min(t0, Math.max(0, S.duration - w)));
  O.win = { t0, t1: t0 + w };
  scheduleOnsetRender();   // 取り直すまでは手元のスペクトログラムを引き伸ばして描く
  clearTimeout(O.specTimer);
  O.specTimer = setTimeout(loadOnsetSpec, 150);
}

function zoomOnset(f, tc) {
  if (!O.win) return;
  const { t0, t1 } = O.win, n = onsetTarget();
  if (tc == null) tc = n && n.on >= t0 && n.on <= t1 ? n.on : (t0 + t1) / 2;
  const w = Math.max(ONSET.MIN_W, Math.min(ONSET.MAX_W, (t1 - t0) * f)), rel = (tc - t0) / (t1 - t0);
  setOnsetWin(tc - rel * w, tc - rel * w + w);
}
function resetOnsetZoom() { const n = onsetTarget(); if (n) setOnsetWin(n.on - ONSET.HALF, n.on + ONSET.HALF); }

async function loadOnsetSpec() {
  if (!O.open || !O.win || !S.name) return;
  const seq = ++O.specSeq, { t0, t1 } = O.win, name = S.name;
  const hop = Math.min(0.005, Math.max(0.001, (t1 - t0) / (onsetW() - ONSET.LEFT)));   // 1列がおよそ1画素
  try {
    const r = await api(`/api/projects/${encodeURIComponent(name)}/spectrogram?start=${t0.toFixed(4)}&end=${t1.toFixed(4)}&hop=${hop.toFixed(4)}`);
    const bytes = new Uint8Array(await r.arrayBuffer());
    if (seq !== O.specSeq || name !== S.name) return;
    const h = (k) => +r.headers.get(k);
    const sp = { frames: h('X-Frames'), bins: h('X-Bins'), start: h('X-Start'), hop: h('X-Hop'),
                 fmin: h('X-Fmin'), fmax: h('X-Fmax'), bpo: h('X-Bins-Per-Octave'), img: null };
    if (sp.frames && sp.bins) {
      const c = document.createElement('canvas'); c.width = sp.frames; c.height = sp.bins;
      const g = c.getContext('2d'), img = g.createImageData(sp.frames, sp.bins);
      for (let j = 0; j < sp.bins; j++) {
        const row = sp.bins - 1 - j;   // 高い周波数を上に
        for (let i = 0; i < sp.frames; i++) {
          const v = 255 - bytes[j * sp.frames + i], o = (row * sp.frames + i) * 4;
          img.data[o] = v; img.data[o + 1] = v; img.data[o + 2] = v; img.data[o + 3] = 255;
        }
      }
      g.putImageData(img, 0, 0);
      sp.img = c;
    }
    O.spec = sp;
    scheduleOnsetRender();
  } catch (err) { if (seq === O.specSeq) status('スペクトログラムを読めませんでした: ' + err.message); }
}

// ---- 候補時刻(音高か時刻が大きく変わったら計算し直す)
async function ensureOnsetCands(n) {
  const c = O.cands[n.id];
  if (c && c.pitch === n.pitch && Math.abs(c.t - n.on) <= 0.15 && !c.error) return;
  const req = { pitch: n.pitch, t: n.on, res: null, loading: true };
  O.cands[n.id] = req;
  // 近くで鳴っているほかの音(倍音の重なりを除くのに使う)だけを送る
  const notes = S.notes.filter((m) => m.on <= n.on + 1 && m.off >= n.on - 1)
    .map((m) => ({ id: m.id, on: m.on, off: m.off, pitch: m.pitch, vel: m.vel }));
  try {
    const r = await (await api(`/api/projects/${encodeURIComponent(S.name)}/onset_candidates`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ notes, ids: [n.id] }) })).json();
    if (O.cands[n.id] !== req) return;
    O.labels = r.labels || {};
    req.res = r.notes[n.id] || {};
  } catch (err) { req.error = err.message; }
  req.loading = false;
  if (O.cands[n.id] === req && O.id === n.id) { renderOnsetInfo(onsetTarget()); scheduleOnsetRender(); }
}
function onsetCandTimes(id) {
  const c = O.cands[id];
  if (!c || !c.res) return null;
  const o = { model: c.res.model ?? null };
  for (const m of ONSET.METHODS) o[m] = c.res[m] ?? null;
  return o;
}

// ---- 直す操作(発音時刻だけを動かす。離鍵はそのまま。離鍵より後にはできない)
function markOnsetChecked(n, how) {
  const prev = S.onsetChecks[n.id], ts = onsetCandTimes(n.id), cc = O.cands[n.id];
  // 新しい記録にする(確認の後に動いた印は消える)
  S.onsetChecks[n.id] = { before: prev ? prev.before : (O.orig[n.id] ?? n.on), after: n.on,
                          candidates: ts || (prev && prev.candidates) || null,
                          info: ts ? ((cc.res && cc.res.info) || null) : ((prev && prev.info) || null),
                          unclear: prev ? !!prev.unclear : false, how, checked_at: new Date().toISOString() };
}
// 確認の後に、欄の外(ドラッグ・矢印・再調整など)で発音時刻が動いたか
function onsetMoved(n, c = S.onsetChecks[n.id]) {
  if (!c) return false;
  const t = c.checked_after ?? c.after;
  return t != null && Math.abs(n.on - t) > 0.0005;
}
const onsetDone = (n) => !!S.onsetChecks[n.id] && !onsetMoved(n);
function setOnset(t, how) {
  const n = onsetTarget();
  if (!n || n.id !== O.id) return;
  t = Math.round(Math.max(0, Math.min(n.off - ONSET.MIN_LEN, t)) * 10000) / 10000;   // 0.1ms に丸める
  pushUndo();
  n.on = t; n.edited = true;   // 再調整の状態と「手がかりなし」の印はそのまま(R で再調整しても確認した時刻は残る)
  markOnsetChecked(n, how);
  updatePanel(); draw();
}
function adoptOnsetCand(m) {
  const n = onsetTarget(), ts = n && onsetCandTimes(n.id);
  if (ts && ts[m] != null) setOnset(ts[m], 'candidate:' + m);
}
function nudgeOnset(d) { const n = onsetTarget(); if (n) setOnset(n.on + d, 'arrow'); }
function onsetOk() {
  const n = onsetTarget();
  if (!n) return;
  pushUndo(false); markOnsetChecked(n, 'ok');
  status(`${pitchName(n.pitch)} の発音時刻を確認しました(${n.on.toFixed(3)} 秒)。. で次の音へ。`);
  updatePanel(); draw();
}
function setOnsetUnclear(v) {
  const n = onsetTarget();
  if (!n) return;
  pushUndo(false);
  const c = S.onsetChecks[n.id];
  if (!v && c && c.how === 'unclear') delete S.onsetChecks[n.id];   // 印だけのために作った記録は消す
  else if (c) { c.unclear = v; c.checked_at = new Date().toISOString(); }
  else { markOnsetChecked(n, 'unclear'); S.onsetChecks[n.id].unclear = v; }
  updatePanel();
}
// 消した音の確認を除く(保存の前と、音を消したとき)
function pruneOnsetChecks() {
  const ids = new Set(S.notes.map((n) => n.id));
  for (const id of Object.keys(S.onsetChecks)) if (!ids.has(id)) delete S.onsetChecks[id];
}

// ---- 確認の対象の並びと移動(. と ,)
const onsetCmp = (a, b) => a.on - b.on || a.pitch - b.pitch || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0);
function onsetOrder() {
  const k = $('onset-order').value;
  const diffIds = new Set(S.diffs.map((d) => d.note_id).filter(Boolean));
  const f = { all: () => true, edited: (n) => n.src !== 'model' || n.edited, weak: (n) => n.weak,
              diff: (n) => diffIds.has(n.id) || !!n.from_diff, unchecked: (n) => !onsetDone(n) }[k] || (() => true);
  return S.notes.filter(f).sort(onsetCmp);
}
function stepOnset(dir) {
  const list = onsetOrder(), cur = onsetTarget();
  if (!list.length) { status('この並びに当てはまる音がありません。'); return; }
  let next;
  if (!cur) next = dir > 0 ? list[0] : list[list.length - 1];
  else next = dir > 0 ? list.find((n) => n !== cur && onsetCmp(n, cur) > 0)
                      : list.slice().reverse().find((n) => n !== cur && onsetCmp(n, cur) < 0);
  if (!next) { status(dir > 0 ? '並びの最後の音です。' : '並びの最初の音です。'); return; }
  S.sel = new Set([next.id]); S.pedalSel = null;
  // ピアノロールにもその音を出す
  const span = (W - KEYW) / S.view.pps;
  if (next.on < S.view.t0 + span * 0.05 || next.on > S.view.t0 + span * 0.9) S.view.t0 = next.on - span * 0.35;
  const y = yOf(next.pitch);
  if (y < TOP || y + S.view.rowH > rollBottom()) S.view.y0 = (HI - next.pitch) * S.view.rowH - (rollBottom() - TOP) / 2;
  clampView(); updatePanel(); draw();
}

// ---- 再生(録音だけ / 録音 + その音の合成音)。再生位置は欄の中の線で示す
function playOnset(kind) {
  const n = onsetTarget();
  if (!n || !O.win) return;
  const [a, b] = kind === 'before' ? [n.on - ONSET.PLAY, n.on] : kind === 'after' ? [n.on, n.on + ONSET.PLAY] : [O.win.t0, O.win.t1];
  const from = Math.max(0, a), withNote = document.querySelector('input[name=onset-play]:checked').value === 'note';
  if (b <= from) return;
  player.play(from, b - from, { mode: withNote ? 'both' : 'audio', notes: withNote ? [n] : [] });
}
function onsetPlayCursor() {   // render(ピアノロールの描画)の最後に呼ぶ
  const el = $('onset-cursor');
  if (!O.open || !O.win || !player.playing || S.cursor < O.win.t0 || S.cursor > O.win.t1) { el.hidden = true; return; }
  el.hidden = false;
  el.style.left = onsetX(S.cursor, onsetW()) + 'px';
}

// ---- 描画
let onsetRaf = null;
function scheduleOnsetRender() {
  if (onsetRaf || !O.open) return;
  onsetRaf = requestAnimationFrame(() => { onsetRaf = null; renderOnsetView(); });
}

function renderOnsetView() {
  const n = onsetTarget();
  if (!O.open || !O.win || !n) return;
  const w = onsetW(), H1 = ONSET.WAVE_H, H2 = ONSET.WAVE_H + ONSET.SPEC_H, h = H2 + ONSET.AXIS_H, L = ONSET.LEFT;
  const dpr = window.devicePixelRatio || 1;
  onsetCanvas.width = Math.round(w * dpr); onsetCanvas.height = Math.round(h * dpr);
  onsetCanvas.style.height = h + 'px';
  const g = onsetCanvas.getContext('2d');
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.fillStyle = '#fff'; g.fillRect(0, 0, w, h);
  const X = (t) => onsetX(t, w);
  const font = (b) => { g.font = (b ? 'bold ' : '') + '10px "Hiragino Sans", sans-serif'; };
  font(false); g.textBaseline = 'middle';
  // スペクトログラム(フレーム i の中心は start + i * hop。各列を中心 ± hop/2 に描く)
  const sp = O.spec;
  g.save(); g.beginPath(); g.rect(L, 0, w - L, h); g.clip();
  if (sp && sp.img) {
    const xa = X(sp.start - sp.hop / 2), xb = X(sp.start + (sp.frames - 0.5) * sp.hop);
    g.imageSmoothingEnabled = true;
    g.drawImage(sp.img, xa, H1, xb - xa, ONSET.SPEC_H);
  }
  drawOnsetWave(g, w);
  g.fillStyle = COLOR.grid; g.fillRect(L, H1, w - L, 1); g.fillRect(L, H2, w - L, 1);
  // 選んだ音の倍音の位置(横の目印、番号は倍音の次数)
  const fy = sp && sp.bins ? (f) => H2 - (sp.bpo * Math.log2(f / sp.fmin) + 0.5) / sp.bins * ONSET.SPEC_H : null;
  if (fy) {
    const f0 = 440 * Math.pow(2, (n.pitch - 69) / 12);
    g.setLineDash([2, 4]); g.lineWidth = 1;
    for (let k = 1; k <= 8 && k * f0 <= sp.fmax; k++) {
      const y = Math.round(fy(k * f0)) + 0.5;
      g.strokeStyle = 'rgba(235, 104, 52, .75)';
      g.beginPath(); g.moveTo(L, y); g.lineTo(w, y); g.stroke();
      g.fillStyle = COLOR.user; g.fillText(String(k), L + 3, y - 5);
    }
    g.setLineDash([]);
  }
  const vline = (t, color, width, dash) => {
    const x = Math.round(X(t)) + 0.5;
    g.strokeStyle = color; g.lineWidth = width; g.setLineDash(dash || []);
    g.beginPath(); g.moveTo(x, 0); g.lineTo(x, H2); g.stroke(); g.setLineDash([]);
    return x;
  };
  // 近くのほかの音の発音時刻(細線、音名つき)
  let k = 0;
  for (const m of S.notes.slice().sort(onsetCmp)) {
    if (m === n || m.on < O.win.t0 || m.on > O.win.t1) continue;
    const x = vline(m.on, 'rgba(82, 81, 78, .55)', 1);
    g.fillStyle = COLOR.text2; g.fillText(pitchName(m.pitch), x + 2, 8 + (k++ % 3) * 11);
  }
  // 離鍵(発音時刻はこれより後にはできない)
  if (n.off >= O.win.t0 && n.off <= O.win.t1) {
    const x = vline(n.off, COLOR.text2, 1, [6, 3]);
    g.fillStyle = COLOR.text2; g.fillText('離鍵', x + 2, H1 - 8);
  }
  // 確認前の時刻(点線)
  const chk = S.onsetChecks[n.id], before = chk ? chk.before : O.orig[n.id];
  if (before != null && Math.abs(before - n.on) > 0.0005) vline(before, COLOR.text2, 1.5, [2, 3]);
  // 候補(手法ごとの色の破線、凡例と同じ番号)
  const ts = onsetCandTimes(n.id);
  font(true);
  ONSET.METHODS.forEach((m, i) => {
    if (!ts || ts[m] == null) return;
    const x = vline(ts[m], ONSET.COLORS[m], 1.5, [5, 4]);
    g.fillStyle = ONSET.COLORS[m]; g.fillText(String(i + 1), x + 3, H1 + 10 + i * 11);
  });
  // 今の発音時刻(太線)
  const xn = vline(n.on, COLOR.text, 2.5);
  g.fillStyle = COLOR.text; g.fillText(pitchName(n.pitch), xn + 4, H1 - 20);
  font(false);
  // 時間軸(録音の先頭からの秒。表示幅に応じた刻み)
  const dur = O.win.t1 - O.win.t0;
  const step = [0.001, 0.002, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1].find((s) => s * (w - L) / dur >= 70) || 1;
  const digits = step < 0.01 ? 3 : step < 0.1 ? 2 : 1;
  g.fillStyle = COLOR.text2; g.textAlign = 'center';
  for (let i = Math.ceil(O.win.t0 / step - 1e-9); i * step <= O.win.t1; i++) {
    const x = Math.round(X(i * step));
    if (x < L + 16 || x > w - 16) continue;   // 端で文字が切れる目盛りは出さない
    g.fillRect(x, H2, 1, 4);
    g.fillText((i * step).toFixed(digits), x, H2 + 11);
  }
  g.textAlign = 'left';
  g.restore();
  // 左の余白: 欄の名前と周波数の目盛り
  g.fillStyle = '#fff'; g.fillRect(0, 0, L, h);
  g.fillStyle = COLOR.grid; g.fillRect(L - 1, 0, 1, H2);
  g.fillStyle = COLOR.text2;
  g.fillText('波形', 6, H1 / 2);
  if (fy) {
    g.textAlign = 'right';
    for (const [f, lb] of [[55, '55'], [110, '110'], [220, '220'], [440, '440'], [880, '880'], [1760, '1.8k'], [3520, '3.5k'], [7040, '7k']]) {
      if (f > sp.fmax) continue;
      const y = fy(f);
      g.fillRect(L - 5, Math.round(y), 4, 1);
      g.fillText(lb, L - 7, y);
    }
    g.textAlign = 'left';
    g.fillText('Hz', 4, H2 - 6);
  }
  $('onset-zoom-info').textContent = `表示 ${dur < 1 ? Math.round(dur * 1000) + 'ms' : dur.toFixed(2) + ' 秒'}(${(2 * ONSET.HALF / dur).toFixed(dur < 0.08 ? 0 : 1)} 倍)`;
  onsetPlayCursor();
}

function drawOnsetWave(g, w) {
  const P = S.peaks, L = ONSET.LEFT, H1 = ONSET.WAVE_H;
  if (!P) { g.fillStyle = COLOR.muted; g.fillText('録音を読み込み中…', L + 8, H1 / 2); return; }
  const { t0, t1 } = O.win, x = P.x, sr = P.sr;
  // 縦の基準は表示範囲の前後 0.5 秒の最大振幅(拡大しても基準が変わりにくいように)。縦の倍率はそれに掛ける
  const key = `${S.name}:${t0.toFixed(3)}:${t1.toFixed(3)}`;
  if (O.peakKey !== key) {
    let pk = 1e-6;
    for (let i = Math.max(0, Math.floor((t0 - 0.5) * sr)), e = Math.min(x.length, Math.ceil((t1 + 0.5) * sr)); i < e; i++) pk = Math.max(pk, Math.abs(x[i]));
    O.peak = pk; O.peakKey = key;
  }
  const mid = H1 / 2, avail = mid - 3, scale = avail / O.peak * +$('onset-gain').value;
  const Y = (v) => mid - Math.max(-avail, Math.min(avail, v * scale));
  const i0 = Math.max(0, Math.floor(t0 * sr)), i1 = Math.min(x.length, Math.ceil(t1 * sr));
  g.fillStyle = COLOR.grid; g.fillRect(L, mid, w - L, 1);
  if ((i1 - i0) / (w - L) < 2) {   // 1画素に2標本未満まで拡大したら、標本を結んだ線で描く
    g.strokeStyle = COLOR.text2; g.lineWidth = 1.2; g.beginPath();
    const a = Math.max(0, i0 - 1), b = Math.min(x.length, i1 + 1);
    for (let i = a; i < b; i++) { const px = onsetX(i / sr, w); i === a ? g.moveTo(px, Y(x[i])) : g.lineTo(px, Y(x[i])); }
    g.stroke();
    return;
  }
  g.fillStyle = COLOR.text2;
  for (let px = L; px < w; px++) {
    const a = Math.floor(onsetT(px, w) * sr), b = Math.max(a + 1, Math.floor(onsetT(px + 1, w) * sr));
    if (b <= 0 || a >= x.length) continue;
    let mn = 0, mx = 0;
    for (let i = Math.max(0, a); i < b && i < x.length; i++) { const v = x[i]; if (v < mn) mn = v; if (v > mx) mx = v; }
    const top = Y(mx), bot = Y(mn);
    g.fillRect(px, top, 1, Math.max(1, bot - top));
  }
}

// 見出し(対象の音・状態・並びの位置)と凡例(候補の時刻と今の時刻との差。クリックでその時刻にする)
function renderOnsetInfo(n) {
  const list = O.open ? onsetOrder() : [];
  const done = S.notes.filter(onsetDone).length;
  const i = n ? list.indexOf(n) : -1;
  $('onset-progress').textContent = `並び ${i >= 0 ? i + 1 : '−'}/${list.length}・確認 ${done}/${S.notes.length} 音`;
  if (!n) { $('onset-title').textContent = ''; return; }
  const c = S.onsetChecks[n.id];
  const st = !c ? '未確認' : onsetMoved(n, c) ? '確認の後に動いた(未確認)' : c.unclear ? '判定できない' : `確認済み(${ONSET.HOW[c.how] || (c.how.startsWith('candidate:') ? '候補' : c.how)})`;
  $('onset-title').textContent = `${pitchName(n.pitch)}(${n.pitch}) 発音 ${n.on.toFixed(3)} 秒・離鍵 ${n.off.toFixed(3)} 秒・${st}`;
  $('onset-unclear').checked = !!(c && c.unclear);
  const box = $('onset-cands');
  box.innerHTML = '';
  const chip = (label, color, cls, t, key, onClick) => {
    const b = document.createElement('button');
    b.className = 'onset-chip';
    b.innerHTML = `<span class="line ${cls}" style="border-top-color:${color}"></span>` + (key ? `<span class="key">${key}</span>` : '');
    let text = `${label} ${t == null ? '候補なし' : t.toFixed(4) + ' 秒'}`;
    if (t != null && onClick) text += `(${fmtMs(t - n.on)})`;
    b.appendChild(document.createTextNode(text));
    if (onClick && t != null) b.onclick = onClick; else b.disabled = true;
    box.appendChild(b);
  };
  chip('今の時刻', COLOR.text, 'solid', n.on, '', null);
  const before = c ? c.before : O.orig[n.id];
  if (before != null && Math.abs(before - n.on) > 0.0005) chip('確認前', COLOR.text2, 'dotted', before, '', () => setOnset(before, 'before'));
  const cc = O.cands[n.id], ts = onsetCandTimes(n.id);
  ONSET.METHODS.forEach((m, k) => chip(O.labels[m] || m, ONSET.COLORS[m], '', ts ? ts[m] : null, String(k + 1), ts ? () => adoptOnsetCand(m) : null));
  const note = (msg) => { const s = document.createElement('span'); s.className = 'note'; s.textContent = msg; box.appendChild(s); };
  if (cc && cc.loading) note('候補を計算中…');
  if (cc && cc.error) note('候補を計算できませんでした: ' + cc.error);
}

// ---- キー操作(全体の keydown の最初で呼ぶ。扱ったら true)
function onsetKey(e) {
  if (e.metaKey || e.ctrlKey || e.altKey) return false;
  if (e.key === 't' || e.key === 'T') { e.preventDefault(); toggleOnset(); return true; }
  if (!O.open) return false;
  const focused = onsetPanel.contains(document.activeElement), n = onsetTarget();
  let handled = true;
  switch (e.key) {
    case '.': stepOnset(1); break;
    case ',': stepOnset(-1); break;
    case '+': case '=': zoomOnset(0.5); break;
    case '-': case '_': zoomOnset(2); break;
    case '0': resetOnsetZoom(); break;
    case 'ArrowLeft': case 'ArrowRight':   // 欄に焦点があるときだけ(ないときはピアノロールの ±10ms)
      if (!focused || !n) { handled = false; break; }
      nudgeOnset((e.key === 'ArrowRight' ? 1 : -1) * (e.shiftKey ? ONSET.NUDGE_BIG : ONSET.NUDGE)); break;
    case 'Enter': if (n) onsetOk(); else handled = false; break;
    default: {
      const k = parseInt(e.key, 10);
      if (n && k >= 1 && k <= ONSET.METHODS.length) adoptOnsetCand(ONSET.METHODS[k - 1]); else handled = false;
    }
  }
  if (handled) e.preventDefault();
  return handled;
}

// ---- 欄の操作
onsetView.addEventListener('mousedown', (e) => {
  e.preventDefault();
  onsetPanel.focus({ preventScroll: true });
  const n = onsetTarget();
  if (!O.win || !n) return;
  const w = onsetW(), x = e.clientX - onsetView.getBoundingClientRect().left;
  if (x < ONSET.LEFT) return;
  // 候補の線の近く(±4 画素)なら、その候補の時刻にする
  const ts = onsetCandTimes(n.id);
  let best = null, bd = 4;
  if (ts) for (const m of ONSET.METHODS) if (ts[m] != null && Math.abs(onsetX(ts[m], w) - x) <= bd) { bd = Math.abs(onsetX(ts[m], w) - x); best = m; }
  if (best) adoptOnsetCand(best); else setOnset(onsetT(x, w), 'click');
});
onsetView.addEventListener('mousemove', (e) => {
  const n = onsetTarget();
  if (!O.win || !n) return;
  const x = e.clientX - onsetView.getBoundingClientRect().left;
  if (x < ONSET.LEFT) { $('onset-hover').textContent = ''; return; }
  const t = onsetT(x, onsetW());
  $('onset-hover').textContent = `カーソル ${t.toFixed(4)} 秒(今の時刻から ${fmtMs(t - n.on)})`;
});
onsetView.addEventListener('mouseleave', () => { $('onset-hover').textContent = ''; });
onsetView.addEventListener('wheel', (e) => {
  if (!O.win) return;
  const w = onsetW(), x = e.clientX - onsetView.getBoundingClientRect().left;
  if (e.ctrlKey || e.metaKey) {
    e.preventDefault();
    zoomOnset(Math.exp(Math.max(-1, Math.min(1, e.deltaY * 0.01))), x >= ONSET.LEFT ? onsetT(x, w) : null);
  } else if (e.shiftKey || Math.abs(e.deltaX) > Math.abs(e.deltaY)) {
    e.preventDefault();
    const d = (Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY) / (w - ONSET.LEFT) * (O.win.t1 - O.win.t0);
    setOnsetWin(O.win.t0 + d, O.win.t1 + d);
  }
}, { passive: false });
// ボタン・選択肢を使った後も欄に焦点を残す(← → と Enter を欄で受けるため)
onsetPanel.addEventListener('click', (e) => { if (e.target.closest('button')) onsetPanel.focus({ preventScroll: true }); });
onsetPanel.addEventListener('change', () => onsetPanel.focus({ preventScroll: true }));
$('btn-onset').onclick = () => toggleOnset();
$('onset-close').onclick = () => toggleOnset(false);
$('onset-prev').onclick = () => stepOnset(-1);
$('onset-next').onclick = () => stepOnset(1);
$('onset-order').onchange = () => onsetSync();
$('onset-ok').onclick = onsetOk;
$('onset-unclear').onchange = (e) => setOnsetUnclear(e.target.checked);
$('onset-play-before').onclick = () => playOnset('before');
$('onset-play-after').onclick = () => playOnset('after');
$('onset-play-all').onclick = () => playOnset('all');
$('onset-zoom-in').onclick = () => zoomOnset(0.5);
$('onset-zoom-out').onclick = () => zoomOnset(2);
$('onset-zoom-reset').onclick = resetOnsetZoom;
$('onset-gain').oninput = scheduleOnsetRender;
window.addEventListener('resize', scheduleOnsetRender);

// ---- ボタン類
$('btn-retranscribe').onclick = retranscribeProject;
$('btn-play').onclick = () => { ensureAudio(); player.playing ? player.stop() : player.play(S.cursor); };
$('vol-audio').oninput = (e) => { if (audioGain) audioGain.gain.value = +e.target.value; };
$('vol-midi').oninput = (e) => { if (synthGain) synthGain.gain.value = +e.target.value; };
document.querySelectorAll('input[name=mode]').forEach((r) => { r.onchange = () => { if (player.playing) player.play(S.cursor); }; });
const zoom = (f) => { const tc = tOf((KEYW + W) / 2); S.view.pps = Math.min(4000, Math.max(5, S.view.pps * f)); S.view.t0 = tc - (W - KEYW) / 2 / S.view.pps; clampView(); draw(); };
$('btn-zoom-in').onclick = () => zoom(1.5);
$('btn-zoom-out').onclick = () => zoom(1 / 1.5);
$('show-roll').onchange = (e) => { S.showRoll = e.target.checked; draw(); };
$('show-cand').onchange = (e) => { S.showCand = e.target.checked; draw(); };
$('btn-refine-sel').onclick = refineSelected;
$('btn-refine-all').onclick = refineAll;
$('btn-refine-pedal').onclick = refinePedal;
$('btn-undo').onclick = undo;
$('btn-redo').onclick = redoAct;
$('btn-save').onclick = save;
$('btn-export').onclick = exportMidi;
$('btn-export-mix').onclick = exportMix;
$('btn-export-view').onclick = exportView;
$('btn-compare').onclick = compareScore;
$('auto-compare').onchange = (e) => { if (e.target.checked) scheduleCompare(); };
$('show-page').onchange = showScorePanel;
$('split').addEventListener('pointerdown', (e) => {
  const sp = $('split'), c = $('center');
  sp.setPointerCapture(e.pointerId); sp.classList.add('drag');
  const move = (ev) => {
    const fixed = [$('strip'), $('onset-panel'), sp].reduce((a, el) => a + (el.hidden ? 0 : el.offsetHeight), 0);
    const r = c.getBoundingClientRect();
    localStorage.setItem(SPLIT_KEY, String((r.bottom - ev.clientY) / (c.clientHeight - fixed)));
    resize();
  };
  const up = () => { sp.classList.remove('drag'); sp.removeEventListener('pointermove', move); sp.removeEventListener('pointerup', up); };
  sp.addEventListener('pointermove', move); sp.addEventListener('pointerup', up);
});
$('split').addEventListener('dblclick', () => { localStorage.removeItem(SPLIT_KEY); resize(); });
// 右の「操作」の欄で、マウスのある場所の欄を強調する
let hotArea = null;
function setHotArea(a) {
  if (a === hotArea) return;
  hotArea = a;
  for (const el of document.querySelectorAll('.keys-area')) el.classList.toggle('hot', el.dataset.area === a);
}
canvas.addEventListener('mousemove', (e) => {
  const y = e.clientY - canvas.getBoundingClientRect().top;
  setHotArea(y < PEDAL_Y ? 'wave' : y < TOP ? 'pedal' : 'roll');
});
for (const [id, a] of [['strip', 'score'], ['score-panel', 'score'], ['diff-aside', 'diffs'], ['onset-panel', 'onset']]) {
  $(id).addEventListener('mouseenter', () => setHotArea(a));
}
for (const id of ['roll', 'strip', 'score-panel', 'diff-aside', 'onset-panel']) $(id).addEventListener('mouseleave', () => setHotArea(null));
$('btn-rewind').onclick = rewind;
$('btn-merge').onclick = () => mergeNotes([...S.sel]);
$('btn-vzoom-in').onclick = () => vzoom(1.25);
$('btn-vzoom-out').onclick = () => vzoom(1 / 1.25);
$('btn-vfit').onclick = () => { fitPitch(); draw(); };
$('show-strip').onchange = () => { showScorePanel(); setStrip(STRIP.text); };
$('wave-gain').onchange = draw;
$('diff-status').onchange = renderDiffs;
$('diff-sort').onchange = renderDiffs;
$('btn-apply-shown').onclick = applyShown;
$('score-file').onchange = (e) => { const f = e.target.files[0]; if (f) { closeBrowse(); setScore(f); } e.target.value = ''; };
$('btn-score').onclick = $('btn-score2').onclick = () => openBrowse('set-score');
$('browse-close').onclick = closeBrowse;
$('btn-open').onclick = showOpen;
$('open-close').onclick = closeOpen;
$('pick-dir').onclick = () => openBrowse('folder', OPEN.dir);
$('browse-pick-dir').onclick = () => pickFile($('browse-dir').textContent);
$('pick-audio').onclick = () => openBrowse('audio', OPEN.dir);
$('pick-score').onclick = () => openBrowse('score', OPEN.dir);
$('pick-midi').onclick = () => openBrowse('midi', OPEN.dir);
$('clear-score').onclick = () => setPick('score', '');
$('clear-midi').onclick = () => { setPick('midi', ''); updateOpenButton(); };
// 書き出しのメニュー(項目を選ぶか、外をクリックすると閉じる)
const exportMenu = (open) => { $('export-menu').hidden = !open; $('btn-export-menu').setAttribute('aria-expanded', String(open)); };
$('btn-export-menu').onclick = (e) => { e.stopPropagation(); exportMenu($('export-menu').hidden); };
$('export-menu').addEventListener('click', () => exportMenu(false));
window.addEventListener('click', () => exportMenu(false));
$('btn-open-path').onclick = () => createFromPath();
async function createFromPath() {
  const path = OPEN.audio;
  if (!path) return;
  try {
    const score = OPEN.score || undefined;
    const midi = OPEN.midi || undefined;
    let name = null;
    const res = await sendChecked((o) => fetch('/api/open', { method: 'POST', headers: { 'Content-Type': 'application/json' },
                                                               body: JSON.stringify({ path, score, midi, overwrite: !!o.overwrite }) }),
    { labels: { overwrite: '差し替える', cancel: 'やめる' }, onCancel: (info) => { name = info.name; } });
    if (res) name = (await res.json()).name;
    if (name) await openProject(name);
  } catch (err) { status('読み込めませんでした: ' + err.message); }
}
$('wav-file').onchange = async (e) => {
  const f = e.target.files[0];
  if (!f) return;
  try {
    // 数十 MB を送る前に、同じ録音・同じ名前のプロジェクトがあるかを確かめる
    const chk = await (await api(`/api/upload_check?name=${encodeURIComponent(f.name)}&size=${f.size}`)).json();
    if (chk.same.length) {
      const c = await askChoice('同じ録音のプロジェクトがすでにあります', `${chk.same.join('、')}\n送らずに、そのプロジェクトを開きます。`,
                                [['open', '開く', true], ['cancel', 'やめる']]);
      e.target.value = '';
      if (c === 'open') openProject(chk.same[0]);
      else status('録音は送りませんでした。');
      return;
    }
    if (chk.clash) {
      const c = await askChoice('同じ名前のプロジェクトがすでにあります', `${chk.clash}\n別の録音として、別の名前(-2 など)で作ります。`,
                                [['go', '別名で作る', true], ['cancel', 'やめる']]);
      if (c !== 'go') { e.target.value = ''; status('録音は送りませんでした。'); return; }
    }
    status(`${f.name} を送信中…`);
    const r = await (await api(`/api/upload?name=${encodeURIComponent(f.name)}`, { method: 'POST', body: f })).json();
    openProject(r.name);
  } catch (err) { status('読み込めませんでした: ' + err.message); }
  e.target.value = '';
};
// ---- 楽譜分析の帯(T36): 局所の調・ローマ数字・機能・終止・句の頭を、1段の楽譜の下に録音の時刻に合わせて出す
// 推定はサーバーが集める(GET /analysis: 人の修正・専門家・分析の TSV・自動・ほかの手法)。表示する推定を選び、
// 「比べる」でもう1つを下の段に並べて、調・ローマ数字が違う所を赤く、終止・句の頭が片方だけの所に印を付ける。
// 帯をクリックすると和音を選んで直せる(調・和音・機能・終止・句の頭・区切りの追加と削除)。直すと、表示している推定を元に
// プロジェクトの harmony.tsv(人の修正)を書く(POST /analysis)。楽譜の位置 -> 時刻は、照合で対応した音符の発音時刻で結び、
// 対応のない所は小節の時刻(照合の結果)の中で比例させる。
const HARM = { available: false, loaded: false, loading: false, sources: [], source: null, compare: '', data: null, cmp: null,
               measures: [], onsets: [], editedMtime: null, sel: -1, clickQ: null, undo: [], anchors: [], anchorKey: '',
               reason: '' };
const HARM_LANE = 36, HARM_KEY_H = 13;
const FN_COLOR = { T: '#dbe8f8', S: '#dcf2e6', D: '#fbe2d4', '': '#eeede9' };
const FN_EDGE = { T: '#2a78d6', S: '#1baf7a', D: '#eb6834', '': '#8a8983' };
const KIND_JA = { edited: '人の修正', expert: '専門家', auto: '自動', method: 'ほかの手法', error: '読めない' };

function harmVisible() {
  return S.score && $('show-harm').checked && HARM.available && !!HARM.data && S.measures.length > 0;
}
function harmLayout() {
  const el = $('harm'), show = harmVisible();
  if (el.hidden === show) { el.hidden = !show; return true; }
  return false;
}

async function loadHarm(source = HARM.source, compare = HARM.compare) {
  if (!S.name || !S.score) return;
  const name = S.name;
  HARM.loading = true;
  try {
    const q = new URLSearchParams();
    if (source) q.set('source', source);
    if (compare) q.set('compare', compare);
    const r = await (await api(`/api/projects/${encodeURIComponent(name)}/analysis?${q}`)).json();
    if (name !== S.name) return;
    setHarm(r);
  } catch (err) { status('楽譜分析を読めませんでした: ' + err.message); }
  finally { HARM.loading = false; }
}

function setHarm(r) {
  HARM.loaded = true;
  HARM.available = !!r.available; HARM.reason = r.reason || '';
  if (!r.available) { HARM.data = null; if (harmLayout()) resize(); return; }
  const changed = HARM.source !== r.source;
  Object.assign(HARM, { sources: r.sources, source: r.source, data: r.data, compare: r.compare || '', cmp: r.compare_data || null,
                        measures: r.measures, onsets: r.onsets, editedMtime: r.edited_mtime, anchorKey: '',
                        scoreName: r.score_name, sharedPath: r.shared_path });
  if (changed) { HARM.sel = -1; HARM.clickQ = null; }
  if (r.source !== 'edited') HARM.undo = [];
  const opt = (s) => `<option value="${s.id}">${escapeHtml(s.label)}</option>`;
  $('harm-source').innerHTML = HARM.sources.map(opt).join('');
  $('harm-source').value = HARM.source;
  $('harm-compare').innerHTML = '<option value="">なし</option>' + HARM.sources.filter((s) => s.id !== HARM.source).map(opt).join('');
  $('harm-compare').value = HARM.compare;
  const src = HARM.sources.find((s) => s.id === HARM.source) || {};
  const kind = KIND_JA[src.kind] || src.kind || '';
  $('harm-kind').textContent = kind + (HARM.data.phrase_source === 'auto' && HARM.source !== 'auto' ? '(句は自動)' : '');
  $('harm-kind').className = 'hbadge ' + (src.kind || '');
  $('harm-kind').title = src.path || '';
  $('harm-undo').disabled = !HARM.undo.length;
  $('harm-diff').textContent = HARM.cmp ? harmDiffSummary() : '';
  if (harmLayout()) resize(); else draw();
  renderHarmEdit();
}
const escapeHtml = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

// 楽譜の位置(四分音符)と時刻の対応点: 楽譜の音の始まりごとに、対応した演奏の音の最も早い発音。位置も時刻も増える点だけ
function harmAnchors() {
  const key = `${S.editSeq || 0}|${LINK.list.length}|${HARM.onsets.length}`;
  if (key === HARM.anchorKey) return HARM.anchors;
  const on = new Map(S.notes.map((n) => [n.id, n.on]));
  const out = [];
  for (const [q, ids] of HARM.onsets) {
    let t = Infinity;
    for (const sid of ids) for (const nid of LINK.byScore.get(sid) || []) { const x = on.get(nid); if (x !== undefined && x < t) t = x; }
    if (!Number.isFinite(t)) continue;
    const p = out[out.length - 1];
    if (!p || (q > p[0] && t > p[1] + 0.005)) out.push([q, t]);
  }
  HARM.anchors = out; HARM.anchorKey = key;
  return out;
}
// 小節の時刻(照合の結果)の中で比例させた時刻
function harmMeasureT(q) {
  const ms = HARM.measures;
  if (!ms.length || !S.measures.length) return 0;
  let i = 0;
  while (i + 1 < ms.length && ms[i + 1].q <= q + 1e-9) i++;
  const m = ms[i], t = S.measures[Math.min(i, S.measures.length - 1)];
  return t.t0 + (q - m.q) / (m.len || 1) * (t.t1 - t.t0);
}
function harmT(q) {
  const a = harmAnchors(), n = a.length;
  if (n < 2) return harmMeasureT(q);
  if (q <= a[0][0]) return a[0][1] + harmMeasureT(q) - harmMeasureT(a[0][0]);
  if (q >= a[n - 1][0]) return a[n - 1][1] + harmMeasureT(q) - harmMeasureT(a[n - 1][0]);
  let lo = 0, hi = n - 1;
  while (hi - lo > 1) { const m = (lo + hi) >> 1; if (a[m][0] <= q) lo = m; else hi = m; }
  return a[lo][1] + (a[hi][1] - a[lo][1]) * (q - a[lo][0]) / (a[hi][0] - a[lo][0]);
}
// 時刻 -> 楽譜の位置(harmT は増えるので二分法)
function harmQ(t) {
  const ms = HARM.measures;
  let lo = ms.length ? ms[0].q : 0, hi = ms.length ? ms[ms.length - 1].q + ms[ms.length - 1].len : 0;
  for (let k = 0; k < 40; k++) { const m = (lo + hi) / 2; if (harmT(m) < t) lo = m; else hi = m; }
  return (lo + hi) / 2;
}
// 位置 q に最も近い楽譜の音の始まり
function harmSnap(q) {
  let best = q, d = Infinity;
  for (const [x] of HARM.onsets) { const e = Math.abs(x - q); if (e < d) { d = e; best = x; } }
  return best;
}
const harmSegAt = (segs, q) => { let i = -1; for (let k = 0; k < segs.length; k++) if (segs[k].q <= q + 1e-6) i = k; return Math.max(0, i); };
const fmtQ = (s) => `${s.bar} 小節 ${+s.beat.toFixed(2)} 拍`;

// 比べる: 調・ローマ数字が違う長さの割合(四分音符で)と、終止・句の頭の一致の数
function harmDiffRanges() {
  const a = HARM.data.segs, b = HARM.cmp.segs, out = [];
  if (!a.length || !b.length) return out;
  const qs = [...new Set([...a, ...b].flatMap((s) => [s.q, s.end]))].sort((x, y) => x - y);
  for (let i = 0; i + 1 < qs.length; i++) {
    const x = (qs[i] + qs[i + 1]) / 2, sa = a[harmSegAt(a, x)], sb = b[harmSegAt(b, x)];
    const key = sa.key !== sb.key, roman = sa.roman !== sb.roman;
    if (key || roman) out.push({ q0: qs[i], q1: qs[i + 1], key, roman });
  }
  return out;
}
function harmMarks(d) {
  return { cad: d.segs.filter((s) => s.cadence).map((s) => [s.q, s.cadence]), ph: d.phrases };
}
const near = (x, y) => Math.abs(x - y) < 1e-6;
function harmDiffSummary() {
  const segs = HARM.data.segs, total = segs.length ? segs[segs.length - 1].end - segs[0].q : 0;
  const r = harmDiffRanges();
  const len = (k) => r.filter((x) => x[k]).reduce((s, x) => s + x.q1 - x.q0, 0);
  const A = harmMarks(HARM.data), B = harmMarks(HARM.cmp);
  const cadSame = A.cad.filter(([q, k]) => B.cad.some(([p, j]) => near(p, q) && j === k)).length;
  const phSame = A.ph.filter((q) => B.ph.some((p) => near(p, q))).length;
  const pct = (x) => total ? Math.round(100 * x / total) + '%' : '-';
  return `違う所(長さの割合): 調 ${pct(len('key'))}・ローマ数字 ${pct(len('roman'))} / 終止 同じ ${cadSame}(${A.cad.length} と ${B.cad.length})` +
         ` / 句の頭 同じ ${phSame}(${A.ph.length} と ${B.ph.length})`;
}

function drawHarm() {
  if ($('harm').hidden) return;
  const c = $('harm-band'), dpr = window.devicePixelRatio || 1;
  const lanes = HARM.cmp ? 2 : 1, w = c.clientWidth, h = lanes * HARM_LANE + 2;
  if (c.height !== Math.round(h * dpr) || c.width !== Math.round(w * dpr)) {
    c.style.height = h + 'px'; c.width = Math.round(w * dpr); c.height = Math.round(h * dpr);
  }
  const g = c.getContext('2d');
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, w, h);
  g.fillStyle = '#fff'; g.fillRect(0, 0, w, h);
  const t0 = S.view.t0, t1 = tOf(W);
  g.save(); g.beginPath(); g.rect(KEYW, 0, w - KEYW, h); g.clip();
  // 違う所(比べるとき): 両方の段に赤い背景
  if (HARM.cmp) {
    g.fillStyle = 'rgba(227,73,72,.22)';
    for (const r of harmDiffRanges()) {
      const xa = xOf(harmT(r.q0)), xb = xOf(harmT(r.q1));
      if (xb < KEYW || xa > w) continue;
      g.fillRect(xa, 0, xb - xa, h);
    }
  }
  drawHarmLane(g, HARM.data, 0, w, t0, t1, true, HARM.cmp);
  if (HARM.cmp) drawHarmLane(g, HARM.cmp, HARM_LANE + 2, w, t0, t1, false, HARM.data);
  // 選んだ和音と、区切る位置
  if (HARM.sel >= 0 && HARM.data.segs[HARM.sel]) {
    const s = HARM.data.segs[HARM.sel], xa = xOf(harmT(s.q)), xb = xOf(harmT(s.end));
    g.strokeStyle = COLOR.text; g.lineWidth = 2; g.strokeRect(xa + 1, HARM_KEY_H + 1, xb - xa - 2, HARM_LANE - HARM_KEY_H - 3);
  }
  if (HARM.clickQ !== null) {
    const x = Math.round(xOf(harmT(HARM.clickQ)));
    g.fillStyle = COLOR.user; g.fillRect(x - 1, 0, 2, HARM_LANE);
  }
  g.restore();
  g.fillStyle = '#fff'; g.fillRect(0, 0, KEYW, h);
  g.fillStyle = COLOR.text2; g.font = '10px "Hiragino Sans", sans-serif'; g.textBaseline = 'middle';
  g.fillText('調', 6, HARM_KEY_H / 2 + 1); g.fillText('和音', 6, HARM_KEY_H + 11);
  if (HARM.cmp) { g.fillText('比べる', 4, HARM_LANE + 2 + HARM_LANE / 2); }
  // 再生位置
  const xc = xOf(S.cursor);
  if (xc >= KEYW && xc <= w) { g.fillStyle = player.playing ? COLOR.user : COLOR.text; g.fillRect(Math.round(xc), 0, 1.5, h); }
}

// 1 つの推定の段: 上に調(変わる所に名前)、下に和音(機能で色分け、ローマ数字)、終止の印(赤い字)と句の頭(太い線と {)
function drawHarmLane(g, d, y, w, t0, t1, main, other) {
  const kh = HARM_KEY_H, ch = HARM_LANE - kh - 2;
  g.font = '11px "Hiragino Sans", sans-serif'; g.textBaseline = 'middle';
  const otherMarks = other ? harmMarks(other) : null;
  let lastKey = null, first = true;
  for (const s of d.segs) {
    const ta = harmT(s.q), tb = harmT(s.end);
    if (tb < t0 || ta > t1) { lastKey = s.key; continue; }
    const xa = xOf(ta), xb = xOf(tb);
    // 調(長調は薄い黄、短調は薄い紫)
    g.fillStyle = /^[a-g]/.test(s.key) ? '#ece6f8' : '#f8f2dc';
    g.fillRect(xa, y, xb - xa, kh);
    if (s.key !== lastKey || first) {   // 調の変わる所と、見えている最初の和音に調の名前
      g.fillStyle = '#4a3d99'; g.font = '600 10px "Hiragino Sans", sans-serif';
      g.fillText(s.key || '?', Math.max(xa, KEYW) + 3, y + kh / 2 + 1);
      g.fillStyle = '#b9b2dc'; g.fillRect(xa, y, 1, kh);
    }
    lastKey = s.key; first = false;
    // 和音
    g.fillStyle = FN_COLOR[s.function] || FN_COLOR['']; g.fillRect(xa, y + kh + 1, xb - xa, ch);
    g.fillStyle = FN_EDGE[s.function] || FN_EDGE['']; g.fillRect(xa, y + kh + 1, 1, ch);
    if (xb - xa > 14) {
      g.font = '11px "Hiragino Sans", sans-serif'; g.fillStyle = COLOR.text;
      g.save(); g.beginPath(); g.rect(xa + 1, y, xb - xa - 2, HARM_LANE); g.clip();
      g.fillText(s.roman, xa + 3, y + kh + 1 + ch / 2);
      g.restore();
    }
    // 終止(相手にない・種類が違うものは赤い枠)
    if (s.cadence) {
      g.font = '600 10px "Hiragino Sans", sans-serif';
      const lbl = s.cadence, tw = g.measureText(lbl).width + 6;
      const diff = otherMarks && !otherMarks.cad.some(([q, k]) => near(q, s.q) && k === s.cadence);
      g.fillStyle = diff ? '#e34948' : '#b23a39'; g.fillRect(xa - tw, y + kh + 1, tw, 12);
      g.fillStyle = '#fff'; g.fillText(lbl, xa - tw + 3, y + kh + 7);
    }
  }
  // 句の頭
  for (const q of d.phrases) {
    const x = xOf(harmT(q));
    if (x < KEYW - 4 || x > w) continue;
    const diff = otherMarks && !otherMarks.ph.some((p) => near(p, q));
    g.fillStyle = diff ? '#e34948' : '#0b0b0b'; g.fillRect(Math.round(x) - 1, y, 3, HARM_LANE);
    g.font = '700 14px "Hiragino Sans", sans-serif'; g.fillText('{', Math.round(x) + 3, y + kh / 2 + 1);
  }
}

// ---- 帯での修正
function renderHarmEdit() {
  const el = $('harm-edit');
  const s = HARM.data && HARM.sel >= 0 ? HARM.data.segs[HARM.sel] : null;
  el.hidden = !s || $('harm').hidden;
  if (el.hidden) { if (harmLayout()) resize(); return; }
  const src = HARM.sources.find((x) => x.id === HARM.source) || {};
  $('harm-pos').textContent = `${fmtQ(s)}〜` + (HARM.source === 'edited' ? '' : `(直すと「${src.label}」を元に人の修正を作ります)`);
  $('harm-key').value = s.key; $('harm-roman').value = s.roman; $('harm-function').value = s.function;
  $('harm-cadence').value = ['PAC', 'IAC', 'HC', 'DC'].includes(s.cadence) ? s.cadence : '';
  if (s.cadence && !['PAC', 'IAC', 'HC', 'DC'].includes(s.cadence)) {
    const o = document.createElement('option'); o.value = o.textContent = s.cadence; $('harm-cadence').appendChild(o); $('harm-cadence').value = s.cadence;
  }
  $('harm-phrase').checked = !!s.phrase;
  const inside = HARM.clickQ !== null && HARM.clickQ > s.q + 1e-6 && HARM.clickQ < s.end - 1e-6;
  $('harm-split').disabled = $('harm-split-phrase').disabled = !inside;
  const at = inside ? fmtQ(harmPosOf(HARM.clickQ)) : '';
  $('harm-split').title = inside ? `${at}で区切る` : '帯の、この和音の途中をクリックしてから';
  $('harm-split-phrase').title = inside ? `${at}で区切り、そこから句を始める` : '帯の、この和音の途中をクリックしてから';
  $('harm-merge').disabled = HARM.sel === 0;
}
function harmPosOf(q) {
  const ms = HARM.measures;
  let i = 0;
  while (i + 1 < ms.length && ms[i + 1].q <= q + 1e-9) i++;
  return { bar: ms[i].n, beat: q - ms[i].q + 1 };
}
const harmRow = (s) => ({ q: s.q, key: s.key, roman: s.roman, function: s.function, cadence: s.cadence, phrase: !!s.phrase });

// 修正を当てはめて送る。fn(rows) が行の並びを書き換える(false を返せば何もしない)
async function editHarm(fn, what) {
  if (!S.name || !HARM.data) return;
  const rows = HARM.data.segs.map(harmRow);
  if (fn(rows) === false) return;
  const src = HARM.sources.find((x) => x.id === HARM.source) || {};
  let overwrite = false;
  if (HARM.source !== 'edited' && HARM.sources.some((x) => x.id === 'edited')) {
    const c = await askChoice('人の修正がすでにあります', `「${src.label}」を元に人の修正を作り直しますか?\n前の人の修正は harmony.tsv.bak に残ります。`,
                              [['go', '作り直す', true], ['cancel', 'やめる']]);
    if (c !== 'go') { renderHarmEdit(); return; }
    overwrite = true;
  }
  const before = HARM.source === 'edited' ? HARM.data.segs.map(harmRow) : null;
  const ok = await sendHarm(rows, src.label, overwrite, HARM.sel >= 0 && rows[HARM.sel] ? rows[HARM.sel].q : null);
  if (ok && before) { HARM.undo.push(before); $('harm-undo').disabled = false; }
  if (ok) status(`楽譜分析を直しました(${what})。プロジェクトの harmony.tsv に書きました。`);
}
// selQ: 送った後に選んでおく和音の位置(省くと今選んでいる和音)
async function sendHarm(rows, baseLabel, overwrite = false, selQ) {
  const name = S.name, sel = selQ !== undefined ? selQ : HARM.sel >= 0 && HARM.data.segs[HARM.sel] ? HARM.data.segs[HARM.sel].q : null;
  try {
    const res = await sendChecked((o) => fetch(`/api/projects/${encodeURIComponent(name)}/analysis`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ rows, base_label: HARM.source === 'edited' ? '' : baseLabel, base_mtime: HARM.editedMtime,
                             compare: HARM.compare, overwrite, ...o }) }),
    { title: '分析の修正が別の画面で保存されています', labels: { overwrite: '上書き', cancel: 'やめる' } });
    if (!res) { await loadHarm(); return false; }
    const r = await res.json();
    if (name !== S.name) return false;
    setHarm(r);
    if (sel !== null) { HARM.sel = harmSegAt(HARM.data.segs, sel); renderHarmEdit(); draw(); }
    return true;
  } catch (err) { status('楽譜分析を直せませんでした: ' + err.message); renderHarmEdit(); return false; }
}
function harmField(field, value) {
  const i = HARM.sel;
  editHarm((rows) => {
    const r = rows[i];
    if (!r || r[field] === value) return false;
    r[field] = value;
    if (field === 'roman' || field === 'key') r.function = '';   // 機能は和音と調から決め直す
  }, { key: '調', roman: '和音', function: '機能', cadence: '終止', phrase: '句の頭' }[field]);
}
function harmSplit(phrase) {
  const i = HARM.sel, q = HARM.clickQ;
  editHarm((rows) => {
    const r = rows[i];
    if (!r || q === null || q <= r.q || (rows[i + 1] && q >= rows[i + 1].q)) return false;
    rows.splice(i + 1, 0, { ...r, q, cadence: '', phrase: !!phrase });
    HARM.sel = i + 1;
  }, phrase ? '句の頭を足した' : '区切りを足した');
}
function harmMerge() {
  const i = HARM.sel;
  editHarm((rows) => {
    if (i <= 0) return false;
    rows.splice(i, 1);
    HARM.sel = i - 1;
  }, '区切りを消した');
}
async function harmUndo() {
  if (!HARM.undo.length || HARM.source !== 'edited') return;
  const rows = HARM.undo.pop();
  $('harm-undo').disabled = !HARM.undo.length;
  if (await sendHarm(rows, '')) status('楽譜分析の修正を1つ取り消しました。');
}

async function exportHarm() {
  if (!S.name) return;
  if (!HARM.sources.some((x) => x.id === 'edited')) { status('書き出す楽譜分析の修正がありません(和声・句の帯で直すと作られます)。'); return; }
  try {
    const res = await sendChecked((o) => fetch(`/api/projects/${encodeURIComponent(S.name)}/analysis_export`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ...o }) }),
    { labels: { overwrite: '置き換える(前のものは .bak に)', cancel: 'やめる' } });
    if (!res) { status('楽譜分析の TSV は書き出しませんでした。'); return; }
    const r = await res.json();
    status(`楽譜分析の修正を書き出しました(note_table が使います): ${r.path}`);
    loadHarm();
  } catch (err) { status('楽譜分析の TSV を書き出せませんでした: ' + err.message); }
}

// プロジェクト・楽譜が変わったら読み直す(照合の後に loadHarm)
function resetHarm() {
  Object.assign(HARM, { loaded: false, available: false, data: null, cmp: null, source: null, compare: '', sel: -1, clickQ: null,
                        undo: [], anchorKey: '' });
  $('harm').hidden = true; $('harm-edit').hidden = true;
}
const harmCanvas = $('harm-band');
harmCanvas.addEventListener('mousedown', (e) => {
  if (!HARM.data) return;
  const r = harmCanvas.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
  if (x < KEYW) return;
  const q = harmQ(tOf(x));
  if (y > HARM_LANE + 1 && HARM.cmp) {   // 比べる段: 表示だけ
    const s = HARM.cmp.segs[harmSegAt(HARM.cmp.segs, q)];
    status(`比べる推定: ${fmtQ(s)} ${s.key}: ${s.roman}(${s.function || '-'})${s.cadence ? ' ' + s.cadence : ''}${s.phrase ? ' 句の頭' : ''}`);
    return;
  }
  HARM.sel = harmSegAt(HARM.data.segs, q);
  HARM.clickQ = harmSnap(q);
  renderHarmEdit(); draw();
});
harmCanvas.addEventListener('mousemove', (e) => {
  if (!HARM.data) return;
  const r = harmCanvas.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
  if (x < KEYW) { harmCanvas.title = ''; return; }
  const d = y > HARM_LANE + 1 && HARM.cmp ? HARM.cmp : HARM.data, q = harmQ(tOf(x)), s = d.segs[harmSegAt(d.segs, q)];
  harmCanvas.title = s ? `${fmtQ(s)} 調 ${s.key} ・ ${s.roman}(${s.function || '機能なし'})${s.cadence ? ' ・ 終止 ' + s.cadence : ''}${s.phrase ? ' ・ 句の頭' : ''}` : '';
});
harmCanvas.addEventListener('wheel', (e) => canvas.dispatchEvent(new WheelEvent('wheel', e)), { passive: true });
$('harm-source').onchange = (e) => { HARM.undo = []; loadHarm(e.target.value, HARM.compare === e.target.value ? '' : HARM.compare); };
$('harm-compare').onchange = (e) => loadHarm(HARM.source, e.target.value);
$('harm-key').onchange = (e) => harmField('key', e.target.value.trim());
$('harm-roman').onchange = (e) => harmField('roman', e.target.value.trim());
$('harm-function').onchange = (e) => harmField('function', e.target.value);
$('harm-cadence').onchange = (e) => harmField('cadence', e.target.value);
$('harm-phrase').onchange = (e) => harmField('phrase', e.target.checked);
$('harm-split').onclick = () => harmSplit(false);
$('harm-split-phrase').onclick = () => harmSplit(true);
$('harm-merge').onclick = harmMerge;
$('harm-close').onclick = () => { HARM.sel = -1; HARM.clickQ = null; renderHarmEdit(); draw(); };
$('harm-undo').onclick = harmUndo;
$('btn-export-harm').onclick = exportHarm;
$('show-harm').onchange = () => { if (harmLayout()) resize(); renderHarmEdit(); };
$('harm').addEventListener('mouseenter', () => setHotArea('harm'));
$('harm').addEventListener('mouseleave', () => setHotArea(null));

window.addEventListener('beforeunload', (e) => { if (S.dirty) { e.preventDefault(); e.returnValue = ''; } });
window.addEventListener('resize', resize);
canvas.tabIndex = 0;
resize();
updatePanel();
document.body.classList.add('noproj');
showScorePanel();
{
  const p = new URLSearchParams(location.search).get('p');   // ?p=名前 でそのプロジェクトを開く。なければ「開く」画面から
  if (p) openProject(p); else showOpen();
}
