"""文書の読み取り(開発管理アプリ。T45)

文書の形(見出し・表の列・箇条書きの書き方)に頼る所はすべてここに置く。文書の形が変わったら
tests/test_dev_dashboard.py の読み取りの検査が落ちるので、ここを直す。

読むもの
- docs/development/plan.md: 進み具合の表、`## Txx` の節(仕様・完了条件・作業記録と、作業記録の「残した問題」)、決定の節
- docs/*/overview.md: `## 1.`〜`## 6.` の節、2 の機能一覧の表、4 の評価の表、5 問題点・6 今後の箇条書き、最終更新の行
- docs/development/evaluation_policy.md: 評価データ(TEST)を使った記録の表
- CLAUDE.md: 「次の作業の候補」の番号付きの項目
- docs/README.md: アプリの状況の表
- docs/development/categories.md: アプリごとの分野の表(分野・タスク・文書・言葉。T57)
- git log(使えなければ空)
"""
import glob
import os
import re
import subprocess

from dev_dashboard.markdown import HEADING, LINK, LIST_ITEM, is_table_sep, slug, split_row

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
PLAN = 'docs/development/plan.md'
POLICY = 'docs/development/evaluation_policy.md'
DOCS_README = 'docs/README.md'
CLAUDE = 'CLAUDE.md'
README = 'README.md'
CATEGORIES = 'docs/development/categories.md'
# 概要の文書(docs/<分類>/overview.md)の分類 -> アプリの名前(工程表の「アプリ」の列と同じ書き方)
OVERVIEW_APPS = {'transcription': '採譜', 'score_analysis': '楽曲分析', 'performance': '演奏の分析', 'development': '開発管理'}
APPS = ['採譜', '楽曲分析', '演奏の分析', '開発管理', '共通']
STATES = ['済', '作業中', '予定', '検討中']   # 概要の機能一覧の状態
TASK = re.compile(r'\bT(\d+)([a-z]?)\b')
TASK_RANGE = re.compile(r'\bT(\d+[a-z]?)\s*〜\s*T(\d+[a-z]?)\b')


def read(root, rel):
    with open(os.path.join(root, rel), encoding='utf-8') as f:
        return f.read()


def task_key(tid):
    """T10a -> (10, 'a')。並べる・大小を比べるため"""
    m = re.fullmatch(r'T(\d+)([a-z]?)', tid)
    return (int(m.group(1)), m.group(2)) if m else (10 ** 6, tid)


def task_refs(text, order=None):
    """本文の中のタスクの ID(出てきた順、重複なし)。T01〜T16 のような範囲は order(工程表の ID の並び)で広げる"""
    out = []
    for m in TASK_RANGE.finditer(text or ''):
        a, b = 'T' + m.group(1), 'T' + m.group(2)
        if order and a in order and b in order:
            out += order[order.index(a):order.index(b) + 1]
        else:
            out += [a, b]
    out += ['T' + m.group(1) + m.group(2) for m in TASK.finditer(text or '')]
    seen = set()
    return [t for t in out if not (t in seen or seen.add(t))]


def split_apps(text):
    """工程表の「アプリ」の列(採譜・演奏の分析)-> ['採譜', '演奏の分析']"""
    return [a for a in (s.strip() for s in (text or '').split('・')) if a]


def tables(lines, start=0, end=None):
    """行の範囲の中の表: [{line, header, rows}](line は 1 から数えた表の頭の行)"""
    end = len(lines) if end is None else end
    out, i = [], start
    while i < end - 1:
        if lines[i].lstrip().startswith('|') and is_table_sep(lines[i + 1]):
            header = split_row(lines[i])
            j, rows = i + 2, []
            while j < end and lines[j].lstrip().startswith('|'):
                r = split_row(lines[j])
                rows.append(r + [''] * (len(header) - len(r)))
                j += 1
            out.append(dict(line=i + 1, header=header, rows=rows))
            i = j
        else:
            i += 1
    return out


def headings(lines, level):
    """その深さの見出しの節: [{title, start, end}](start は見出しの行の番号(0 から)、end は次の同じ深さ以上の見出し)"""
    hs, fence = [], False
    for i, line in enumerate(lines):
        if line.lstrip().startswith('```'):
            fence = not fence
        m = None if fence else HEADING.match(line)
        if m:
            hs.append((i, len(m.group(1)), m.group(2)))
    out = []
    for k, (i, lv, title) in enumerate(hs):
        if lv != level:
            continue
        end = next((j for j, lv2, _ in hs[k + 1:] if lv2 <= level), len(lines))
        out.append(dict(title=title, start=i, end=end))
    return out


def bullets(lines, start=0, end=None):
    """行の範囲の箇条書き: [{text, line, children: [{text, line}]}]。字下げなしの - が項目、字下げした - が子、
    ほかの字下げした行は直前の項目(子)の続き。箇条書きでない段落は読まない"""
    end = len(lines) if end is None else end
    out, cur = [], None
    for i in range(start, end):
        line = lines[i]
        m = LIST_ITEM.match(line)
        if m and m.group(2) in '-*' and not m.group(1):
            cur = dict(text=m.group(3).strip(), line=i + 1, children=[])
            out.append(cur)
        elif m and m.group(2) in '-*' and cur is not None:
            cur['children'].append(dict(text=m.group(3).strip(), line=i + 1))
        elif line.startswith((' ', '\t')) and line.strip() and cur is not None:
            target = cur['children'][-1] if cur['children'] else cur
            target['text'] += ' ' + line.strip()
        elif not line.strip():
            continue
        else:
            cur = None
    return out


def sentences(text):
    """「。」で文に分ける。括弧(()(「」)の中の「。」では分けない"""
    out, buf, depth = [], '', 0
    for ch in text:
        buf += ch
        if ch in '((「[':
            depth += 1
        elif ch in '))」]':
            depth = max(0, depth - 1)
        elif ch == '。' and depth == 0:
            out.append(buf.strip())
            buf = ''
    if buf.strip():
        out.append(buf.strip())
    return [s for s in out if s.strip('。 ')]


# ---- 工程表 -------------------------------------------------------------------

PLAN_HEAD = ['ID', 'アプリ', '内容', '依存', '担当', '状態']


def plan(root=ROOT):
    """工程表: tasks(進み具合の表の行)・sections(`## Txx` の節)・decisions(決定の節)"""
    text = read(root, PLAN)
    lines = text.split('\n')
    tasks = []
    for t in tables(lines):
        if t['header'][:len(PLAN_HEAD)] == PLAN_HEAD:
            for r in t['rows']:
                if re.fullmatch(r'T\d+[a-z]?', r[0]):
                    tasks.append(dict(id=r[0], app=r[1], apps=split_apps(r[1]), title=r[2], deps=r[3], owner=r[4],
                                      state=r[5], line=t['line'] + 2 + len(tasks)))
            break
    sections, decisions = {}, []
    for h in headings(lines, 2):
        m = re.match(r'(T\d+[a-z]?)\s+(.*)', h['title'])
        body = lines[h['start'] + 1:h['end']]
        if m:
            sections[m.group(1)] = dict(id=m.group(1), title=m.group(2), line=h['start'] + 1, anchor=slug(h['title']),
                                        text='\n'.join(lines[h['start']:h['end']]).rstrip('\n-\n').rstrip(),
                                        leftovers=_leftovers(body, h['start'] + 1),
                                        checks=_checkboxes(body))
        elif '決定' in h['title']:
            decisions.append(dict(title=h['title'], line=h['start'] + 1, anchor=slug(h['title']),
                                  text='\n'.join(lines[h['start']:h['end']]).rstrip('\n-\n').rstrip()))
    return dict(path=PLAN, tasks=tasks, sections=sections, decisions=decisions)


def _leftovers(body, offset):
    """作業記録の「- 残した問題: ...」(続きの字下げした行を含む)。[{text, line}]"""
    out = []
    for b in bullets(body):
        m = re.match(r'残した問題[::]\s*(.*)', b['text'])
        if m:
            text = ' '.join([m.group(1)] + [c['text'] for c in b['children']])
            out.append(dict(text=text.strip(), line=offset + b['line']))
    return out


def _checkboxes(body):
    """完了条件の [x] / [ ] の数"""
    done = sum(1 for l in body if re.match(r'\s*- \[[xX]\]', l))
    todo = sum(1 for l in body if re.match(r'\s*- \[ \]', l))
    return dict(done=done, todo=todo)


# ---- 各アプリの概要 -------------------------------------------------------------

FEATURE_HEAD = ['機能', '状態', 'タスク']


def overview_paths(root=ROOT):
    return sorted(os.path.relpath(p, root).replace(os.sep, '/') for p in glob.glob(os.path.join(root, 'docs', '*', 'overview.md')))


def overview(root, rel):
    """概要の文書: title・app・updated(最終更新の行)・updated_task・sections(番号 -> 節)・features・evals・problems・future"""
    lines = read(root, rel).split('\n')
    folder = rel.split('/')[1]
    title = next((HEADING.match(l).group(2) for l in lines if HEADING.match(l)), rel)
    upd = next((l.lstrip('> ').strip() for l in lines[:10] if '最終更新' in l), '')
    m = re.search(r'(T\d+[a-z]?)\s*まで', upd)
    secs = {}
    for h in headings(lines, 2):
        mm = re.match(r'(\d+)\.\s*(.*)', h['title'])
        if mm:
            secs[int(mm.group(1))] = dict(title=mm.group(2), start=h['start'], end=h['end'], anchor=slug(h['title']))
    out = dict(path=rel, app=OVERVIEW_APPS.get(folder, folder), title=title, updated=upd,
               updated_task=m.group(1) if m else None,
               sections={k: dict(title=v['title'], line=v['start'] + 1, anchor=v['anchor'],
                                 text='\n'.join(lines[v['start'] + 1:v['end']]).strip()) for k, v in secs.items()},
               features=[], evals=[], problems=[], future=[])
    if 2 in secs:
        for t in tables(lines, secs[2]['start'], secs[2]['end']):
            if t['header'][:3] == FEATURE_HEAD:
                out['features'] = [dict(name=r[0], state=r[1], tasks=r[2], note=r[3] if len(r) > 3 else '',
                                        line=t['line'] + 2 + k) for k, r in enumerate(t['rows'])]
                break
    if 4 in secs:
        s = secs[4]
        subs = headings(lines[:s['end']], 3)
        subs = [h for h in subs if h['start'] > s['start']]
        for h in subs:
            body = lines[h['start'] + 1:min(h['end'], s['end'])]
            out['evals'].append(dict(title=h['title'], line=h['start'] + 1, anchor=slug(h['title']),
                                     text='\n'.join(body).strip(),
                                     tables=tables(lines, h['start'] + 1, min(h['end'], s['end']))))
    for k, key in ((5, 'problems'), (6, 'future')):
        if k in secs:
            out[key] = bullets(lines, secs[k]['start'] + 1, secs[k]['end'])
    return out


def overviews(root=ROOT):
    """概要の文書をアプリの順(APPS)に"""
    out = [overview(root, p) for p in overview_paths(root)]
    return sorted(out, key=lambda o: APPS.index(o['app']) if o['app'] in APPS else len(APPS))


# ---- 評価の基準(TEST を使った記録) ---------------------------------------------

TEST_HEAD = ['日付', '対象', '何をしたか', '見た後に直したか']


def test_records(root=ROOT):
    lines = read(root, POLICY).split('\n')
    for t in tables(lines):
        if t['header'][:4] == TEST_HEAD:
            return [dict(date=r[0], target=r[1], what=r[2], fixed=r[3]) for r in t['rows']]
    return []


# ---- CLAUDE.md の次の作業の候補 ------------------------------------------------

def claude_next(root=ROOT):
    """「## 次の作業の候補」の番号付きの項目: [{no, text, line}]"""
    lines = read(root, CLAUDE).split('\n')
    h = next((h for h in headings(lines, 2) if h['title'].strip() == '次の作業の候補'), None)
    if h is None:
        return []
    out = []
    for i in range(h['start'] + 1, h['end']):
        line = lines[i]
        m = re.match(r'^(\d+)\.\s+(.*)', line)
        if m:
            out.append(dict(no=int(m.group(1)), text=m.group(2).strip(), line=i + 1))
        elif out and line.startswith((' ', '\t')) and line.strip():
            out[-1]['text'] += ' ' + line.strip()
        elif line.strip():
            if out and not line.startswith((' ', '\t')):
                break
    return out


# ---- docs/development/categories.md の分野の表(T57) ---------------------------------

CATEGORY_HEAD = ['分野', 'タスク', '文書', '言葉']
OTHER = 'その他'


def categories(root=ROOT, order=None):
    """分野の定義: {path, apps: {アプリ名: [{name, tasks, docs, words, line}]}}。アプリは `## アプリ名` の節ごとの表。
    タスクは範囲(T47〜T52)を order(工程表の ID の並び)で広げる。文書は docs/ からの相対パス。ファイルがなければ apps は空"""
    if not os.path.isfile(os.path.join(root, CATEGORIES)):
        return dict(path=CATEGORIES, apps={})
    lines = read(root, CATEGORIES).split('\n')
    out = {}
    for h in headings(lines, 2):
        for t in tables(lines, h['start'], h['end']):
            if t['header'][:4] != CATEGORY_HEAD:
                continue
            rows = []
            for k, r in enumerate(t['rows']):
                rows.append(dict(name=r[0], tasks=task_refs(r[1], order), docs=re.findall(r'[\w./-]+\.md', r[2]),
                                 words=[w.strip() for w in re.split(r'[・、,]', r[3]) if w.strip()],
                                 line=t['line'] + 2 + k))
            out[h['title'].strip()] = rows
            break
    return dict(path=CATEGORIES, apps=out)


# ---- docs/README.md のアプリの状況の表 --------------------------------------------

STATUS_HEAD = ['アプリ', '起動', '状態']


def app_status(root=ROOT):
    """アプリの状況の表: [{app(工程表の名前), name, cells{列名: 値}}]。アプリは 概要 の列のリンク先の分類で決める"""
    lines = read(root, DOCS_README).split('\n')
    h = next((h for h in headings(lines, 2) if 'アプリの状況' in h['title']), None)
    if h is None:
        return dict(title='', rows=[])
    for t in tables(lines, h['start'], h['end']):
        if t['header'][:3] == STATUS_HEAD:
            rows = []
            for r in t['rows']:
                cells = dict(zip(t['header'], r))
                m = re.search(r'\(([a-z_]+)/overview\.md\)', cells.get('概要', ''))
                rows.append(dict(app=OVERVIEW_APPS.get(m.group(1), '') if m else '', name=r[0], cells=cells))
            return dict(title=h['title'], header=t['header'], rows=rows)
    return dict(title=h['title'], rows=[])


# ---- 文書の一覧・リンク ----------------------------------------------------------

def doc_paths(root=ROOT):
    """読める文書(docs/ の Markdown と、CLAUDE.md・README.md)。リポジトリからの相対パス"""
    out = sorted(os.path.relpath(p, root).replace(os.sep, '/')
                 for p in glob.glob(os.path.join(root, 'docs', '**', '*.md'), recursive=True))
    return [p for p in (CLAUDE, README) if os.path.isfile(os.path.join(root, p))] + out


def links(text):
    """文書の中のリンク: [(行, リンク先)]。コードの中(``` と `)は除く"""
    out, fence = [], False
    for i, line in enumerate(text.split('\n')):
        if line.lstrip().startswith('```'):
            fence = not fence
            continue
        if fence:
            continue
        line = re.sub(r'`[^`]*`', '', line)
        out += [(i + 1, m.group(2)) for m in LINK.finditer(line)]
    return out


def resolve(base, target):
    """リンク先(相対パス)を リポジトリからのパスと見出しの ID に。外へのリンクは ('url', target)、ページの中は ('anchor', id)"""
    if re.match(r'[a-z]+:', target):
        return ('url', target, None)
    path, _, anchor = target.partition('#')
    if not path:
        return ('anchor', base, anchor)
    rel = os.path.normpath(os.path.join(os.path.dirname(base), path)).replace(os.sep, '/')
    return ('file', rel, anchor)


# ---- git log -----------------------------------------------------------------

def git_log(root=ROOT, n=15):
    """最近のコミット: [{hash, date, subject}]。git が使えなければ []"""
    try:
        r = subprocess.run(['git', 'log', f'-n{n}', '--date=short', '--format=%h%x09%ad%x09%s'], cwd=root,
                           capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return []
    if r.returncode != 0:
        return []
    out = []
    for line in r.stdout.splitlines():
        p = line.split('\t', 2)
        if len(p) == 3:
            out.append(dict(hash=p[0], date=p[1], subject=p[2]))
    return out
