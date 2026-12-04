// 開発管理アプリの画面(T45・T46)。文書を読んで並べる。書くのは次の作業の候補への印と質問(docs/development/triage.json)だけ
// 画面は URL の # で切り替える: #overview / #candidates / #tasks/T41 / #methods / #checks / #doc/docs/x.md#見出し
// 楽曲分析の分野(T57)は ?cat=和声 を後ろに付ける: #candidates?cat=和声 / #tasks/T41?cat=句 / #methods?cat=IDyOM
'use strict';

const $ = (s, el = document) => el.querySelector(s);
const view = $('#view');
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const STATE_CLS = s => s.startsWith('完了') ? 'done' : s === '作業中' ? 'wip' : s === '保留' ? 'hold' : 'todo';
const FEATURE_STATES = ['済', '作業中', '予定', '検討中'];
// 候補の絞り込み(画面を移っても残す)
const filt = { app: '', kind: '', q: '', judge: false, mark: '' };
// 印と質問の絞り込み
const MARK_FILTERS = [['', 'すべて'], ['none', '印なし'], ['採用', '採用'], ['保留', '保留'], ['やめる', 'やめる'],
  ['waiting', '質問に答えがない'], ['answered', '質問に答えがある'], ['adopted_no_task', '採用したがタスクになっていない'],
  ['orphan', '元の候補が見つからない']];
const openTriage = new Set();   // 印と質問の欄を開いている候補
const taskFilt = { app: '', state: '', group: 'app' };
let methodsApp = '';
// 分野のタブ(T57)。アプリに楽曲分析を選んだときだけ使う。選びは URL の ?cat= に入れる
const CAT_APP = '楽曲分析';
let catSel = '';
const activeCat = app => (app === CAT_APP ? catSel : '');
// タブの行を描く(アプリが分野を持たなければ隠す)。選びに合わせて URL の ?cat= も直す(画面は切り替えない)
function drawCatTabs(cats, app, redraw) {
  const el = $('#cat-row');
  if (!el) return;
  const names = cats && cats[app];
  const base = location.hash.split('?')[0] || '#overview';
  history.replaceState(null, '', base + (names && catSel ? '?cat=' + encodeURIComponent(catSel) : ''));
  el.hidden = !names;
  if (!names) return;
  el.innerHTML = ['', ...names].map(n => `<button data-cat="${esc(n)}" class="${n === catSel ? 'on' : ''}">${esc(n || 'すべて')}</button>`).join('');
  for (const b of el.querySelectorAll('button')) {
    b.addEventListener('click', () => { catSel = b.dataset.cat; redraw(); });
  }
}

function status(msg, err) {
  const f = $('#status');
  f.textContent = msg || '';
  f.className = err ? 'err' : '';
}

async function api(path, params) {
  const url = path + (params ? '?' + new URLSearchParams(params) : '');
  const r = await fetch(url);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || `${r.status}`);
  return j;
}

function docHref(path, anchor) {
  return '#doc/' + path + (anchor ? '#' + anchor : '');
}

function srcLink(s) {
  const line = s.line ? `(${s.line} 行目)` : '';
  return `<a href="${esc(docHref(s.path, s.anchor))}" title="${esc(s.path)}${esc(line)}">${esc(s.label)}</a>`;
}

function taskLinks(ids) {
  return (ids || []).map(t => `<a href="#tasks/${esc(t)}" class="tasklink">${esc(t)}</a>`).join(' ');
}

function stateBadge(s) {
  return `<span class="st ${STATE_CLS(s)}">${esc(s)}</span>`;
}

// ---- 1. 全体 ----
async function showOverview() {
  const d = await api('/api/overview');
  $('#summary').textContent = `タスク ${d.counts.done} / ${d.counts.tasks} 完了`;
  const cards = d.apps.map(a => {
    const total = FEATURE_STATES.reduce((s, k) => s + a.counts[k], 0) || 1;
    const bar = FEATURE_STATES.map(k => `<i class="c-${k}" style="width:${100 * a.counts[k] / total}%" title="${k} ${a.counts[k]}"></i>`).join('');
    const st = a.status || {};
    const kv = ['状態', '主な数字(評価用データ TEST)', '次の作業', '起動'].filter(k => st[k])
      .map(k => `<dt>${esc(k.replace('(評価用データ TEST)', ''))}</dt><dd>${st[k]}</dd>`).join('');
    return `<div class="card" data-app="${esc(a.app)}">
      <h4>${esc(a.app)} <a class="small" href="${esc(docHref(a.path))}">${esc(a.path.replace('docs/', ''))}</a></h4>
      <div class="counts">${FEATURE_STATES.map(k => `<span class="feat-count" data-state="${k}"><b>${a.counts[k]}</b>${k}</span>`).join('')}</div>
      <div class="bar">${bar}</div>
      <div class="muted small">工程表のタスク ${a.tasks.done} / ${a.tasks.total} 完了。${esc(a.updated)}</div>
      ${a.categories ? `<div class="cat-counts" data-app="${esc(a.app)}"><span class="muted small">分野(未着手・作業中のタスク / 候補)</span>${a.categories.map(c =>
        `<a href="#candidates?cat=${encodeURIComponent(c.name)}" data-cat="${esc(c.name)}">${esc(c.name)}<b>${c.tasks}</b>タスク<b>${c.candidates}</b>候補</a>`).join('')}
        <span class="muted small" id="cat-other-only">分野が「その他」だけのタスク ${a.other_only} 件</span></div>` : ''}
      ${kv ? `<dl class="kv">${kv}</dl>` : '<div class="muted small">docs/README.md の状況の表に行がありません</div>'}
    </div>`;
  }).join('');
  const taskRow = t => `<li><a href="#tasks/${esc(t.id)}" class="tasklink">${esc(t.id)}</a> ${stateBadge(t.state)} <span class="muted">${esc(t.app)}</span> ${esc(t.title)}</li>`;
  const tri = d.triage || {};
  const triLink = (mark, n, label, cls) => `<a href="#candidates" class="tri-count ${n ? cls : ''}" data-mark="${mark}"><b>${n}</b>${label}</a>`;
  const triBox = tri.error ? `<div class="box err">${esc(tri.error)}</div>` : `<div class="tri-counts" id="tri-counts">
      ${triLink('waiting', tri.waiting, '答えを待つ質問', 'warn')}
      ${triLink('adopted_no_task', tri.adopted_no_task, '採用したがタスクになっていない', 'warn')}
      ${triLink('orphan', tri.orphans, '元の候補が見つからない', 'info')}
      ${triLink('answered', tri.answered, '答えのある質問', '')}
      ${['採用', '保留', 'やめる'].map(m => triLink(m, tri.marks[m], m, '')).join('')}
    </div>`;
  view.className = '';
  view.innerHTML = `
    <h2>次の作業の候補への印と質問(docs/development/triage.json)</h2>${triBox}
    <h2>アプリごとの機能(概要の機能一覧)と主な数字(docs/README.md の状況の表)</h2>
    <div class="cards">${cards}</div>
    <div class="cols">
      <div>
        <h2>最後に完了したタスク</h2><ul class="plain" id="last-done">${d.last_done.map(taskRow).join('')}</ul>
        <h2>未着手・作業中のタスク</h2><ul class="plain" id="not-started">${d.not_started.map(taskRow).join('') || '<li class="muted">なし</li>'}</ul>
        <h2>ユーザーの決定(工程表)</h2><ul class="plain">${d.decisions.map(x => `<li><a href="${esc(docHref(x.path, x.anchor))}">${esc(x.title)}</a></li>`).join('')}</ul>
      </div>
      <div>
        <h2>最近のコミット</h2>
        <ul class="plain" id="commits">${d.commits.length ? d.commits.map(c => `<li><span class="mono">${esc(c.hash)} ${esc(c.date)}</span> ${esc(c.subject)}</li>`).join('') : '<li class="muted">git が使えません</li>'}</ul>
      </div>
    </div>`;
  for (const a of view.querySelectorAll('.tri-count')) {
    a.addEventListener('click', () => { filt.mark = a.dataset.mark; });
  }
}

// ---- 2. 次の作業を選ぶ ----
let candCache = null;
async function showCandidates() {
  const d = candCache = await api('/api/candidates');
  view.className = '';
  view.innerHTML = `
    <div class="filters">
      <label>アプリ <select id="f-app"><option value="">すべて</option>${d.apps.map(a => `<option>${esc(a)}</option>`).join('')}</select></label>
      <label>種類 <select id="f-kind"><option value="">すべて</option>${d.kinds.map(a => `<option>${esc(a)}</option>`).join('')}</select></label>
      <label>言葉 <input id="f-q" type="text" placeholder="本文・出どころ・タスクで絞る"></label>
      <label title="${esc(d.judge_words.join('・'))} を含むもの"><input id="f-judge" type="checkbox">判断が要るものだけ</label>
      <label>印・質問 <select id="f-mark">${MARK_FILTERS.map(([v, t]) => `<option value="${v}">${esc(t)}</option>`).join('')}</select></label>
      <span id="cand-count" class="muted"></span>
    </div>
    <div id="cat-row" class="cattabs" hidden></div>
    <div id="tri-error" class="box err" hidden></div>
    <table class="grid" id="cand-table"><thead><tr><th>種類</th><th>アプリ</th><th>内容</th><th>出どころ</th><th>関連</th><th>印・質問</th><th>ID</th></tr></thead><tbody></tbody></table>`;
  $('#f-app').value = filt.app; $('#f-kind').value = filt.kind; $('#f-q').value = filt.q; $('#f-judge').checked = filt.judge;
  $('#f-mark').value = filt.mark;
  for (const [id, key, ev] of [['#f-app', 'app', 'change'], ['#f-kind', 'kind', 'change'], ['#f-q', 'q', 'input'], ['#f-mark', 'mark', 'change']]) {
    $(id).addEventListener(ev, e => { filt[key] = e.target.value; drawCandidates(); });
  }
  $('#f-judge').addEventListener('change', e => { filt.judge = e.target.checked; drawCandidates(); });
  $('#cand-table tbody').addEventListener('click', onTriageClick);
  drawCandidates();
}

function markOk(c) {
  const t = c.triage;
  switch (filt.mark) {
    case '': return true;
    case 'none': return !t || !t.mark;
    case 'waiting': return !!t && t.waiting > 0;
    case 'answered': return !!t && t.answered > 0;
    case 'adopted_no_task': return !!t && t.mark === '採用' && !t.task;
    case 'orphan': return !!c.orphan;
    default: return !!t && t.mark === filt.mark;
  }
}

function drawCandidates() {
  const q = filt.q.trim().toLowerCase();
  drawCatTabs(candCache.categories, filt.app, drawCandidates);
  const cat = activeCat(filt.app);
  const items = candCache.items.filter(c => (!filt.app || c.apps.includes(filt.app)) && (!filt.kind || c.kind === filt.kind)
    && (!cat || c.cats.includes(cat))
    && (!filt.judge || c.judge) && markOk(c)
    && (!q || (c.text + ' ' + c.source.label + ' ' + (c.source.note || '') + ' ' + c.tasks.join(' ') + ' ' + c.id + ' '
      + triageText(c.triage)).toLowerCase().includes(q)));
  const sm = candCache.triage.summary;
  $('#cand-count').textContent = `${items.length} / ${candCache.items.length} 件(判断が要る ${items.filter(c => c.judge).length})`
    + `。印 採用 ${sm.marks['採用']}・保留 ${sm.marks['保留']}・やめる ${sm.marks['やめる']}、答えを待つ質問 ${sm.waiting}`;
  const err = $('#tri-error');
  err.hidden = !candCache.triage.error;
  err.textContent = candCache.triage.error ? candCache.triage.error + '(印と質問は書けません)' : '';
  $('#cand-table tbody').innerHTML = items.map(c => `<tr data-id="${esc(c.id)}" class="${c.orphan ? 'orphan' : ''} ${c.triage && c.triage.mark ? 'm-' + esc(c.triage.mark) : ''}">
    <td><span class="badge k-${esc(c.kind)}">${esc(c.kind)}</span></td>
    <td class="muted">${esc(c.apps.join('・'))}</td>
    <td class="cand-text">${c.orphan ? '<span class="badge warn">元の候補が見つからない</span> ' : ''}${c.judge ? '<span class="badge judge">判断が要る</span> ' : ''}${c.html}${c.note_html ? `<div class="src">${c.note_html}</div>` : ''}
      ${c.orphan ? '<div class="src">文書が変わって、この印を付けた候補が今の文書にありません(本文は印を付けたときの写し)</div>' : ''}</td>
    <td class="src">${c.orphan ? esc(c.source.label) : srcLink(c.source)}</td>
    <td>${taskLinks(c.tasks)}</td>
    <td class="tri-cell">${triageCell(c)}</td>
    <td class="id">${esc(c.id)}</td></tr>${openTriage.has(c.id) ? triageEditor(c) : ''}`).join('')
    || '<tr><td colspan="7" class="empty">当てはまる候補はありません</td></tr>';
}

function triageText(t) {
  return t ? [t.mark, t.reason, t.task, ...t.questions.map(q => q.text + ' ' + (q.answer || ''))].join(' ') : '';
}

// 一覧の「印・質問」の欄
function triageCell(c) {
  const t = c.triage;
  const parts = [];
  if (t && t.mark) parts.push(`<span class="badge mark m-${esc(t.mark)}" title="${esc(fmtTime(t.marked_at))}">${esc(t.mark)}</span>`);
  if (t && t.task) parts.push(`<a href="#tasks/${esc(t.task)}" class="tasklink" title="採用した候補をタスクにした">→ ${esc(t.task)}</a>`);
  if (t && t.questions.length) {
    parts.push(`<span class="badge ${t.waiting ? 'warn' : 'info'}" title="答えを待つ ${t.waiting}・答えがある ${t.answered}">質問 ${t.questions.length}${t.waiting ? `(待ち ${t.waiting})` : ''}</span>`);
  }
  if (t && t.changed) parts.push('<span class="badge info" title="印を付けたときから本文が変わった">本文が変わった</span>');
  const reason = t && t.reason ? `<div class="src">${esc(t.reason)}</div>` : '';
  return `${parts.join(' ')}${reason}<button class="tri-open small" data-act="toggle">${openTriage.has(c.id) ? '閉じる' : (t ? '見る・直す' : '印・質問')}</button>`;
}

function fmtTime(s) {
  if (!s) return '';
  const d = new Date(s);
  return isNaN(d) ? s : d.toLocaleString();
}

// 印と質問の欄(行の下に開く)
function triageEditor(c) {
  const t = c.triage || { mark: null, reason: '', questions: [] };
  const dis = candCache.triage.error ? 'disabled' : '';
  const marks = candCache.marks.map(m => `<button data-act="mark" data-mark="${esc(m)}" class="mk m-${esc(m)} ${t.mark === m ? 'on' : ''}" ${dis}>${esc(m)}</button>`).join('');
  const qs = t.questions.map(q => `<li class="q" data-qid="${esc(q.id)}">
      <div><b>質問</b> ${esc(q.text)} <span class="muted small">${esc(fmtTime(q.asked_at))}</span>
        ${q.answer ? '' : `<button data-act="unask" class="small" ${dis}>取り消す</button>`}</div>
      ${q.answer ? `<div class="answer"><b>答え</b> ${q.answer_html} <span class="muted small">${esc(fmtTime(q.answered_at))}</span></div>`
        : '<div class="muted small">答えを待っています(Claude が作業の始めに triage.json を読んで答えます)</div>'}</li>`).join('');
  return `<tr class="tri-edit" data-for="${esc(c.id)}"><td colspan="7"><div class="tri">
    <div class="tri-row"><span class="muted">印</span> ${marks}
      <button data-act="unmark" ${t.mark ? '' : 'disabled'} ${dis}>印を取り消す</button>
      <label>理由 <input type="text" class="tri-reason" maxlength="300" value="${esc(t.reason)}" placeholder="一言の理由(任意)" ${dis}></label>
      <button data-act="reason" ${t.mark ? '' : 'disabled title="先に印を付ける"'} ${dis}>理由を保存</button>
      ${t.marked_at ? `<span class="muted small">印 ${esc(fmtTime(t.marked_at))}</span>` : ''}
      ${t.task ? `<span>タスク <a href="#tasks/${esc(t.task)}" class="tasklink">${esc(t.task)}</a></span>` : (t.mark === '採用' ? '<span class="muted small">まだタスクになっていません(Claude が工程表に足して ID を書きます)</span>' : '')}</div>
    ${t.changed ? `<div class="src">印を付けたときの本文: ${esc(t.snapshot_text)}</div>` : ''}
    <ul class="qs">${qs}</ul>
    <div class="tri-row"><textarea class="tri-q" rows="2" maxlength="2000" placeholder="Claude への質問(答えは Claude が triage.json に書き、ここに出ます)" ${dis}></textarea>
      <button data-act="ask" ${dis}>質問を足す</button></div>
  </div></td></tr>`;
}

const TRIAGE_LABEL = { mark: '印', unmark: '印の取り消し', reason: '理由', ask: '質問', unask: '質問の取り消し' };

async function onTriageClick(e) {
  const b = e.target.closest('button[data-act]');
  if (!b) return;
  const tr = b.closest('tr');
  const id = tr.dataset.id || tr.dataset.for;
  const act = b.dataset.act;
  if (act === 'toggle') {
    if (openTriage.has(id)) openTriage.delete(id); else openTriage.add(id);
    return drawCandidates();
  }
  const ed = view.querySelector(`tr.tri-edit[data-for="${CSS.escape(id)}"]`);
  const reason = ed ? $('.tri-reason', ed).value : '';
  const c = candCache.items.find(x => x.id === id);
  let body;
  if (act === 'mark') body = { op: 'mark', id, mark: b.dataset.mark, reason };
  else if (act === 'unmark') {
    if (!confirm(`印「${c.triage.mark}」を取り消しますか(理由も消えます)`)) return;
    body = { op: 'mark', id, mark: null };
  } else if (act === 'reason') body = { op: 'mark', id, mark: c.triage.mark, reason };
  else if (act === 'ask') {
    const text = $('.tri-q', ed).value.trim();
    if (!text) return status('質問が空です', true);
    body = { op: 'ask', id, text };
  } else if (act === 'unask') {
    if (!confirm('この質問を取り消しますか')) return;
    body = { op: 'unask', id, qid: b.closest('li.q').dataset.qid };
  } else return;
  try {
    if (await postTriage(body)) status(`${TRIAGE_LABEL[act]}を ${candCache.triage.path} に書きました`);
  } catch (err) {
    status('書けませんでした: ' + err.message, true);
  }
}

// 印と質問を書く。読み込んだ後に別の所で書かれていれば(409)、最新のファイルにこの変更を当てるか聞く
async function postTriage(body) {
  body.base_mtime = candCache.triage.mtime;
  for (;;) {
    const r = await fetch('/api/triage', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    const j = await r.json().catch(() => ({}));
    if (r.status === 409 && !body.overwrite) {
      const ex = j.exists || {};
      const when = ex.mtime ? `\n(${ex.path}、${new Date(ex.mtime * 1000).toLocaleString()} 更新)` : '';
      if (!confirm(j.error + when)) {
        status('書くのをやめました。↻ 読み直す で最新の印と質問を出します');
        return false;
      }
      body.overwrite = true;
      continue;
    }
    if (!r.ok) throw new Error(j.error || `${r.status}`);
    candCache = j;
    drawCandidates();
    return true;
  }
}

// ---- 3. タスク ----
let tasksCache = null;
async function showTasks(sel) {
  const d = tasksCache = await api('/api/tasks');
  view.className = 'split';
  view.innerHTML = `
    <div class="pane list">
      <div class="filters">
        <label>アプリ <select id="t-app"><option value="">すべて</option>${d.apps.map(a => `<option>${esc(a)}</option>`).join('')}</select></label>
        <label>状態 <select id="t-state"><option value="">すべて</option>${d.states.map(a => `<option>${esc(a)}</option>`).join('')}</select></label>
        <label>分ける <select id="t-group"><option value="app">アプリ別</option><option value="state">状態別</option><option value="">分けない</option></select></label>
        <span id="task-count" class="muted"></span>
      </div>
      <div id="cat-row" class="cattabs" hidden></div>
      <table class="grid" id="task-table"><thead><tr><th>ID</th><th>状態</th><th>アプリ</th><th>内容</th><th>依存</th><th>担当</th></tr></thead><tbody></tbody></table>
    </div>
    <div class="pane detail" id="task-detail"><div class="empty">行を選ぶと、工程表のその節(仕様・完了条件・作業記録)を出します。</div></div>`;
  $('#t-app').value = taskFilt.app; $('#t-state').value = taskFilt.state; $('#t-group').value = taskFilt.group;
  for (const [id, key] of [['#t-app', 'app'], ['#t-state', 'state'], ['#t-group', 'group']]) {
    $(id).addEventListener('change', e => { taskFilt[key] = e.target.value; drawTasks(sel); });
  }
  drawTasks(sel);
  if (sel) showTask(sel);
}

function drawTasks(sel) {
  drawCatTabs(tasksCache.categories, taskFilt.app, () => drawTasks(sel));
  const cat = activeCat(taskFilt.app);
  const rows = tasksCache.tasks.filter(t => (!taskFilt.app || t.apps.includes(taskFilt.app)) && (!taskFilt.state || t.state === taskFilt.state)
    && (!cat || t.cats.includes(cat)));
  $('#task-count').textContent = `${rows.length} / ${tasksCache.tasks.length} 件`;
  const groups = new Map();
  for (const t of rows) {
    const keys = taskFilt.group === 'app' ? t.apps : taskFilt.group === 'state' ? [t.state] : [''];
    for (const k of keys) {
      if (!groups.has(k)) groups.set(k, []);
      groups.get(k).push(t);
    }
  }
  let order = [...groups.keys()];
  if (taskFilt.group === 'app') order.sort((a, b) => tasksCache.apps.indexOf(a) - tasksCache.apps.indexOf(b));
  const row = t => `<tr class="click ${t.id === sel ? 'sel' : ''}" data-id="${esc(t.id)}">
    <td class="mono">${esc(t.id)}</td><td>${stateBadge(t.state)}</td><td class="muted apps">${t.apps.map(esc).join('<br>')}</td>
    <td>${esc(t.title)}${t.section ? '' : ' <span class="badge info" title="工程表に節がない">節なし</span>'}${t.leftovers ? ` <span class="badge" title="作業記録の残した問題">残した問題</span>` : ''}</td>
    <td class="mono">${esc(t.deps)}</td><td class="muted">${esc(t.owner)}</td></tr>`;
  $('#task-table tbody').innerHTML = order.map(k => (k ? `<tr><td colspan="6" class="groupname">${esc(k)}(${groups.get(k).length})</td></tr>` : '')
    + groups.get(k).map(row).join('')).join('');
  for (const tr of view.querySelectorAll('#task-table tr[data-id]')) {
    tr.addEventListener('click', () => {
      history.replaceState(null, '', '#tasks/' + tr.dataset.id + (cat ? '?cat=' + encodeURIComponent(cat) : ''));
      showTask(tr.dataset.id);
    });
  }
}

async function showTask(id) {
  for (const tr of view.querySelectorAll('#task-table tr[data-id]')) tr.classList.toggle('sel', tr.dataset.id === id);
  const d = await api('/api/task', { id });
  const t = d.task;
  $('#task-detail').innerHTML = `<div class="md-body">
    <p class="muted small">${t ? `${stateBadge(t.state)} ${esc(t.app)} ・ 依存 ${esc(t.deps)} ・ 担当 ${esc(t.owner)} ・ ` : ''}
      <a href="${esc(docHref(d.path, d.anchor))}">工程表で開く</a></p>
    ${d.html || `<h2>${esc(id)} ${esc(t ? t.title : '')}</h2><p class="muted">${esc(d.note)}</p>`}</div>`;
  const tr = view.querySelector(`#task-table tr[data-id="${CSS.escape(id)}"]`);
  if (tr) tr.scrollIntoView({ block: 'nearest' });
}

// ---- 4. 手法と評価 ----
async function showMethods() {
  const d = await api('/api/methods');
  view.className = 'split';
  const apps = d.apps.map(a => a.app);
  if (!apps.includes(methodsApp)) methodsApp = '';
  const cat = activeCat(methodsApp);
  const blocks = d.apps.filter(a => !methodsApp || a.app === methodsApp).map(a => ({ a, ms: a.methods.filter(m => !cat || m.cats.includes(cat)) })).map(({ a, ms }) => `
    <h2>${esc(a.app)} <a class="small" href="${esc(docHref(a.path, a.anchor))}">${esc(a.path.replace('docs/', ''))} の 4</a>
      <span class="muted small">手法 ${ms.length}${ms.length !== a.methods.length ? ` / ${a.methods.length}` : ''}</span></h2>
    <div class="box md-body">${a.intro}
      ${ms.map(m => `<section class="method"><h3 id="${esc(a.app + '-' + m.anchor)}">${m.title_html}</h3>${m.html}</section>`).join('') || '<p class="muted">評価の節はありません</p>'}
    </div>`).join('');
  const recs = d.test_records.map(r => `<tr class="${methodsApp && r.apps.includes(methodsApp) ? 'cur' : ''}">
    <td class="mono">${esc(r.date)}</td><td>${esc(r.target)}</td><td>${esc(r.what)}</td><td>${esc(r.fixed)}</td></tr>`).join('');
  view.innerHTML = `
    <div class="pane list" style="flex:1.6">
      <div class="filters"><label>アプリ <select id="m-app"><option value="">すべて</option>${apps.map(a => `<option>${esc(a)}</option>`).join('')}</select></label>
        <span class="muted small">概要(docs/*/overview.md)の「4. 主な手法と評価」を手法ごとに並べる</span></div>
      <div id="cat-row" class="cattabs" hidden></div>
      ${blocks}
    </div>
    <div class="pane detail">
      <h2>評価データ(TEST)を使った記録 <a class="small" href="${esc(docHref(d.policy))}">evaluation_policy.md</a></h2>
      <table class="grid recs" id="test-records"><thead><tr><th>日付</th><th>対象</th><th>何をしたか</th><th>見た後に直したか</th></tr></thead><tbody>${recs}</tbody></table>
    </div>`;
  $('#m-app').value = methodsApp;
  drawCatTabs(d.categories, methodsApp, showMethods);
  $('#m-app').addEventListener('change', e => { methodsApp = e.target.value; showMethods(); });
}

// ---- 5. 食い違いの検査 ----
async function showChecks() {
  const d = await api('/api/checks');
  updateCheckBadge(d);
  view.className = '';
  const kinds = [...new Set(d.items.map(c => c.kind))];
  const desc = {
    '機能の状態': '工程表で完了なのに、概要の機能一覧で予定・作業中のまま',
    '最終更新': '概要の最終更新のタスクより後に、そのアプリのタスクが完了している',
    'リンク切れ': 'docs・CLAUDE.md・README.md の中のリンク先がない',
    '一覧にない文書': 'docs/README.md の一覧にない文書',
    '節のないタスク': '工程表の表にあるのに節がない(未着手・保留は印だけ)',
    '表にないタスク': '工程表に節があるのに表にない',
    '完了条件': '完了のタスクの完了条件に印のない項目がある',
    '分野分け': 'categories.md の工程表にないタスク・ない文書、どの分野にもない楽曲分析のタスク',
  };
  const all = Object.keys(desc);
  view.innerHTML = `
    <h2>食い違いの検査 <span class="badge warn">要確認 ${d.counts.warn}</span> <span class="badge info">印 ${d.counts.info}</span></h2>
    <table class="grid" id="check-table"><thead><tr><th>検査</th><th></th><th>内容</th><th>場所</th></tr></thead><tbody>
    ${all.map(k => {
      const its = d.items.filter(c => c.kind === k);
      const head = `<tr><td colspan="4" class="groupname">${esc(k)} <span class="muted small">${esc(desc[k])}</span> <span class="badge">${its.length}</span></td></tr>`;
      return head + (its.length ? its.map(c => `<tr class="chk ${c.level}"><td></td>
        <td><span class="badge ${c.level}">${c.level === 'warn' ? '要確認' : '印'}</span></td><td>${esc(c.message)}</td>
        <td class="src"><a href="${esc(docHref(c.path, c.anchor))}">${esc(c.path)}</a>${c.line ? ` ${c.line} 行目` : ''}</td></tr>`).join('')
        : '<tr><td></td><td colspan="3" class="muted small">見つかりません</td></tr>');
    }).join('')}
    ${kinds.filter(k => !all.includes(k)).map(k => d.items.filter(c => c.kind === k).map(c => `<tr><td>${esc(k)}</td><td></td><td>${esc(c.message)}</td><td></td></tr>`).join('')).join('')}
    </tbody></table>`;
}

function updateCheckBadge(d) {
  const b = $('#nav-checks');
  b.textContent = d.counts.warn ? `要確認 ${d.counts.warn}` : '';
  b.className = d.counts.warn ? 'badge warn' : 'badge';
}

// ---- 6. 文書を読む ----
let docsCache = null;
async function showDoc(path, anchor) {
  if (!docsCache) docsCache = (await api('/api/docs')).docs;
  path = path || 'docs/README.md';
  if (view.className !== 'split doc') {
    view.className = 'split doc';
    let last = null;
    const list = docsCache.map(p => {
      const dir = p.includes('/') ? p.slice(0, p.lastIndexOf('/')) : '(リポジトリ直下)';
      const head = dir !== last ? `<div class="dir">${esc(dir)}/</div>` : '';
      last = dir;
      return head + `<a href="${esc(docHref(p))}" data-path="${esc(p)}">${esc(p.slice(p.lastIndexOf('/') + 1))}</a>`;
    }).join('');
    view.innerHTML = `<div class="doclist" id="doclist">${list}</div><div class="pane detail" id="doc-body"></div>`;
  }
  for (const a of view.querySelectorAll('#doclist a')) a.classList.toggle('active', a.dataset.path === path);
  const body = $('#doc-body');
  if (body.dataset.path !== path) {
    const d = await api('/api/doc', { path });
    body.dataset.path = path;
    body.innerHTML = `<div class="md-body" id="doc-html"><p class="muted small mono">${esc(d.path)}</p>${d.html}</div>`;
  }
  const target = anchor ? document.getElementById(anchor) : null;
  if (target) {
    target.scrollIntoView({ block: 'start' });
    target.classList.remove('flash'); void target.offsetWidth; target.classList.add('flash');
  } else {
    body.scrollTop = 0;
  }
}

// ---- 切り替え ----
async function route() {
  let h = decodeURIComponent(location.hash.slice(1)) || 'overview';
  let cat = '';
  if (!h.startsWith('doc/') && h.includes('?')) {   // 後ろの ?cat=分野(文書の見出しには付けない)
    cat = new URLSearchParams(h.slice(h.indexOf('?') + 1)).get('cat') || '';
    h = h.slice(0, h.indexOf('?'));
  }
  catSel = cat;
  if (cat) filt.app = taskFilt.app = methodsApp = CAT_APP;   // 分野のタブは楽曲分析のときだけ
  const [name, ...rest] = h.split('/');
  for (const a of document.querySelectorAll('#nav a')) a.classList.toggle('active', a.dataset.view === name);
  if (name !== 'doc') docsBodyReset();
  status('');
  try {
    if (name === 'candidates') await showCandidates();
    else if (name === 'tasks') await showTasks(rest[0]);
    else if (name === 'methods') await showMethods();
    else if (name === 'checks') await showChecks();
    else if (name === 'doc') {
      const s = rest.join('/');
      const i = s.indexOf('#');
      await showDoc(i < 0 ? s : s.slice(0, i), i < 0 ? '' : s.slice(i + 1));
    } else await showOverview();
  } catch (e) {
    status('読み込めませんでした: ' + e.message, true);
  }
}

function docsBodyReset() {
  if (view.className === 'split doc') view.className = '';
}

async function reload() {
  docsCache = null;
  const b = $('#doc-body');
  if (b) b.dataset.path = '';
  view.className = '';
  await route();
  api('/api/checks').then(updateCheckBadge).catch(() => {});
  status('文書を読み直しました');
}

window.addEventListener('hashchange', route);
$('#btn-reload').addEventListener('click', reload);
document.addEventListener('keydown', e => {
  if (e.target.matches('input, select, textarea') || e.metaKey || e.ctrlKey || e.altKey) return;
  if (e.key === 'r' || e.key === 'R') reload();
  const n = Number(e.key);
  if (n >= 1 && n <= 6) location.hash = document.querySelectorAll('#nav a')[n - 1].getAttribute('href');
});
route();
api('/api/checks').then(updateCheckBadge).catch(() => {});
api('/api/overview').then(d => { $('#summary').textContent = `タスク ${d.counts.done} / ${d.counts.tasks} 完了`; }).catch(() => {});
