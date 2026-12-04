"""画面の中身を作る(開発管理アプリ。T45・T46)。文書の読み取りは sources.py、ここは集めて並べるだけ

画面: overview(全体)・candidates(次の作業を選ぶ)・tasks / task(タスク)・methods(手法と評価)・checks(食い違いの検査)・
docs / doc(文書を読む)。どれも呼ぶたびに文書を読み直す(文書が正本。二重に持たない)。
書くのは候補への印と質問だけ(triage(): docs/development/triage.json。読み書きは triage.py)
"""
import hashlib
import os
import re
import threading
import unicodedata

from dev_dashboard import markdown, sources, triage as triage_file

# 「判断が要る」の印を付ける言葉
JUDGE_WORDS = ['ユーザーの判断', '後日検討', '決めるのはユーザー', 'ユーザーが選ぶ', 'ユーザーの決定', '人が決める', '判断が要る']
KINDS = ['機能', '問題', '今後', '候補', 'タスク']
# CLAUDE.md の候補のアプリを決める言葉(上から順に見る)
APP_WORDS = [('演奏の分析', ['演奏の分析', '局所テンポ', '対応付け', '目的 3']),
             ('楽曲分析', ['楽曲分析', '楽譜分析', '旋律の判定', '和声']),
             ('採譜', ['採譜', 'annotator', '統合 GUI', 'ペダル']),
             ('開発管理', ['開発管理'])]


def normalize(text):
    """ID のための本文の正規化: リンクは文字だけ、文字(漢字・かな・英字)だけを残す(数字・記号・空白は除く)"""
    t = markdown.LINK.sub(r'\1', unicodedata.normalize('NFKC', text or ''))
    return ''.join(ch for ch in t.lower() if unicodedata.category(ch).startswith('L'))


def candidate_id(prefix, source_key, body, n=24):
    """候補の安定した ID: 出どころ(文書と節・タスク)と、正規化した本文の頭 n 文字から決める。
    数字の更新・句読点・文の後ろの方の直しでは変わらない(T46 で印を結び付ける)"""
    h = hashlib.sha1(f'{source_key}|{normalize(body)[:n]}'.encode('utf-8')).hexdigest()[:8]
    return f'{prefix}-{h}'


def needs_judgement(text):
    return any(w in text for w in JUDGE_WORDS)


def guess_apps(text):
    for app, words in APP_WORDS:
        if any(w in text for w in words):
            return [app]
    return ['共通']


class Dashboard:
    def __init__(self, root=None, triage_path=None):
        self.root = os.path.abspath(root or sources.ROOT)
        self.triage_path = os.path.abspath(triage_path or os.path.join(self.root, triage_file.PATH))
        self.lock = threading.Lock()   # 印と質問の書き込みを 1 つずつ

    # ---- 読み取り(呼ぶたびに読む) ----
    def plan(self):
        return sources.plan(self.root)

    def overviews(self):
        return sources.overviews(self.root)

    # ---- 分野(docs/development/categories.md。T57) ----
    def cat_defs(self, order=None):
        if order is None:
            order = [t['id'] for t in self.plan()['tasks']]
        return sources.categories(self.root, order)['apps']

    @staticmethod
    def cat_names(defs):
        """画面の分野のタブ(アプリ名 -> 分野の名前)。「その他」は表になくても最後に足す"""
        out = {}
        for app, rows in defs.items():
            names = [r['name'] for r in rows if r['name'] != sources.OTHER]
            out[app] = names + [sources.OTHER]
        return out

    @staticmethod
    def classify(defs, apps, tasks=(), docs=(), text=''):
        """タスクの ID・出どころの文書(docs/ からの相対)・言葉で分野を決める。複数に入ってよい。
        分野の定義のあるアプリでなければ []、どれにも当たらなければ ['その他']"""
        out = []
        for app in apps:
            rows = defs.get(app)
            if rows is None:
                continue
            hit = [r['name'] for r in rows if r['name'] != sources.OTHER
                   and (set(tasks) & set(r['tasks']) or set(docs) & set(r['docs']) or any(w in text for w in r['words']))]
            for n in hit or [sources.OTHER]:
                if n not in out:
                    out.append(n)
        return out

    def classify_candidate(self, defs, c):
        """候補の分野。タスクの候補は ID だけ、ほかは タスク・出どころの文書・本文と出どころの言葉"""
        if c['kind'] == 'タスク':
            return self.classify(defs, c['apps'], tasks=[c['source'].get('task')])
        path = c['source'].get('path') or ''
        docs = [path[len('docs/'):]] if path.startswith('docs/') else []
        return self.classify(defs, c['apps'], c['tasks'], docs, c['text'] + ' ' + c['source'].get('label', ''))

    # ---- 1. 全体 ----
    def overview(self):
        p, ovs = self.plan(), self.overviews()
        status = sources.app_status(self.root)
        apps = []
        for o in ovs:
            counts = {s: 0 for s in sources.STATES}
            for f in o['features']:
                st = next((s for s in sources.STATES if f['state'].startswith(s)), None)
                if st:
                    counts[st] += 1
            row = next((r for r in status['rows'] if r['app'] == o['app']), None)
            tasks = [t for t in p['tasks'] if o['app'] in t['apps']]
            apps.append(dict(app=o['app'], title=o['title'], path=o['path'], updated=o['updated'], counts=counts,
                             status={k: markdown.inline(v) for k, v in row['cells'].items()} if row else None,
                             tasks=dict(done=sum(t['state'].startswith('完了') for t in tasks), total=len(tasks))))
        done = [t for t in p['tasks'] if t['state'].startswith('完了')]
        defs = self.cat_defs([t['id'] for t in p['tasks']])
        names = self.cat_names(defs)
        cands = [c for c in self.candidate_items() if c['kind'] != 'タスク']   # タスクの候補はタスクの数に入れる
        task_cats = {t['id']: self.classify(defs, t['apps'], [t['id']]) for t in p['tasks']}
        for a in apps:
            if a['app'] not in names:
                a['categories'] = None
                continue
            a['categories'] = [dict(name=n,
                                    tasks=sum(1 for t in p['tasks'] if a['app'] in t['apps'] and t['state'] in ('未着手', '作業中')
                                              and n in task_cats[t['id']]),
                                    candidates=sum(1 for c in cands if a['app'] in c['apps'] and n in c['cats']))
                               for n in names[a['app']]]
            a['other_only'] = sum(1 for t in p['tasks'] if a['app'] in t['apps'] and task_cats[t['id']] == [sources.OTHER])
        try:
            data, _ = triage_file.load(self.triage_path)
            tri = triage_file.summary(data, {c['id'] for c in self.candidate_items()})
        except ValueError as e:
            tri = dict(error=str(e))
        return dict(apps=apps, triage=tri, status_title=status['title'], status_header=status.get('header', []),
                    last_done=done[-5:][::-1], not_started=[t for t in p['tasks'] if t['state'] in ('未着手', '作業中', '保留')],
                    counts=dict(tasks=len(p['tasks']), done=len(done)),
                    decisions=[dict(title=d['title'], anchor=d['anchor'], path=p['path']) for d in p['decisions']],
                    commits=sources.git_log(self.root))

    # ---- 2. 次の作業を選ぶ ----
    def candidates(self):
        """候補の一覧に、印と質問(triage.json)を付ける。元の候補が見つからない印は写しから行を作って後ろに足す"""
        out = self.candidate_items()
        allowed = set(sources.doc_paths(self.root))
        for c in out:   # 画面に出す本文(リンクは画面の中の文書へ)
            link = self.linker(c['source']['path'], allowed)
            c['html'] = markdown.inline(c['text'], link)
            c['note_html'] = markdown.inline(c['source'].get('note', ''), link)
        error, mtime, data = None, None, triage_file.empty()
        try:
            data, mtime = triage_file.load(self.triage_path)
        except ValueError as e:
            error = str(e)
        alink = self.linker(triage_file.PATH, allowed)   # 答えの中のリンクは triage.json の場所から
        ids = {c['id'] for c in out}
        for c in out:
            c['triage'] = _triage_view(data['items'].get(c['id']), c, alink)
        for cid, e in data['items'].items():
            if cid in ids:
                continue
            snap = e.get('snapshot') or {}
            path = snap.get('path') or ''
            link = self.linker(path, allowed) if path in allowed else (lambda t: None)
            text = snap.get('text') or '(写しがありません)'
            apps = [a for a in snap.get('apps') or [] if a in sources.APPS] or ['共通']
            out.append(dict(id=cid, kind=snap.get('kind') if snap.get('kind') in KINDS else '候補', apps=apps, text=text,
                            source=dict(path=path, anchor=None, label=snap.get('source') or '(出どころ不明)'),
                            tasks=sources.task_refs(text), judge=False, orphan=True,
                            html=markdown.inline(text, link), note_html='', triage=_triage_view(e, None, alink)))
        defs = self.cat_defs()
        for c in out:
            if 'cats' not in c:   # 元の候補が見つからない印は、印を付けたときの写しの本文で
                c['cats'] = self.classify_candidate(defs, c)
        return dict(items=out, apps=sources.APPS, kinds=KINDS, judge_words=JUDGE_WORDS, marks=triage_file.MARKS,
                    categories=self.cat_names(defs),
                    triage=dict(path=triage_file.PATH, mtime=mtime, error=error,
                                summary=triage_file.summary(data, ids)))

    def triage(self, body):
        """印と質問の操作(POST /api/triage)。書いた後の候補の一覧を返す。確かめが要るときは files.FileExists(409)"""
        with self.lock:
            cid = str(body.get('id') or '')
            cand = next((c for c in self.candidate_items() if c['id'] == cid), None)
            triage_file.save(self.triage_path, body, cand)
        return self.candidates()

    def candidate_items(self):
        """次の作業の候補(文書から。印と質問は付けない)"""
        p, ovs = self.plan(), self.overviews()
        order = [t['id'] for t in p['tasks']]
        apps_of = {t['id']: t['apps'] for t in p['tasks']}
        out = []

        def add(prefix, key, kind, apps, text, source, tasks):
            out.append(dict(id=candidate_id(prefix, key, text), kind=kind, apps=apps, text=text, source=source,
                            tasks=tasks, judge=needs_judgement(text + ' ' + source.get('note', ''))))

        for o in ovs:
            folder = o['path'].split('/')[1]
            sec2 = o['sections'].get(2, {})
            for f in o['features']:
                if f['state'].startswith(('予定', '検討中', '作業中')):
                    text = f['name']
                    note = f'{f["state"]}。{f["note"]}' if f['note'] else f['state']
                    add('feat', f'{folder}/機能', '機能', [o['app']], text,
                        dict(path=o['path'], anchor=sec2.get('anchor'), label=f'{folder}/overview.md 2 機能一覧', line=f['line'],
                             note=note),
                        sources.task_refs(f['tasks'] + ' ' + f['note'], order))
            for k, key, kind in ((5, 'problems', '問題'), (6, 'future', '今後')):
                sec = o['sections'].get(k, {})
                for b in o[key]:
                    items = ([(_lead(b['text']) + ' › ' + c['text'], c['line']) for c in b['children']]
                             if b['children'] else [(b['text'], b['line'])])
                    for text, line in items:
                        add('prob' if k == 5 else 'next', f'{folder}/{key}', kind, [o['app']], text,
                            dict(path=o['path'], anchor=sec.get('anchor'), label=f'{folder}/overview.md {k} {sec.get("title", "")}',
                                 line=line),
                            sources.task_refs(text, order))
        for tid, s in p['sections'].items():
            for lo in s['leftovers']:
                for text in sources.sentences(lo['text']):
                    add('left', tid, '問題', apps_of.get(tid, ['共通']), text,
                        dict(path=p['path'], anchor=s['anchor'], label=f'plan.md {tid} 作業記録の残した問題', line=lo['line'], task=tid),
                        [tid] + [t for t in sources.task_refs(text, order) if t != tid])
        for c in sources.claude_next(self.root):
            add('cand', 'CLAUDE.md/次の作業の候補', '候補', guess_apps(c['text']), c['text'],
                dict(path=sources.CLAUDE, anchor=markdown.slug('次の作業の候補'), label=f'CLAUDE.md 次の作業の候補 {c["no"]}', line=c['line']),
                sources.task_refs(c['text'], order))
        for t in p['tasks']:
            if t['state'] in ('未着手', '保留', '作業中'):
                text = f'{t["title"]}'
                out.append(dict(id=f'task-{t["id"]}', kind='タスク', apps=t['apps'], text=text,
                                source=dict(path=p['path'], anchor=p['sections'][t['id']]['anchor'] if t['id'] in p['sections'] else None,
                                            label=f'plan.md 進み具合の表 {t["id"]}({t["state"]})', line=t['line'], task=t['id']),
                                tasks=[t['id']] + [x for x in sources.task_refs(t['deps'], order) if x != t['id']],
                                judge=needs_judgement(text)))
        defs = self.cat_defs(order)
        for c in out:
            c['cats'] = self.classify_candidate(defs, c)
        seen = {}
        for c in out:   # 同じ ID(同じ出どころの同じ書き出し)は -2, -3 を付けて分ける
            k = c['id']
            seen[k] = seen.get(k, 0) + 1
            if seen[k] > 1:
                c['id'] = f'{k}-{seen[k]}'
        return out

    # ---- 3. タスク ----
    def tasks(self):
        p = self.plan()
        defs = self.cat_defs([t['id'] for t in p['tasks']])
        rows = []
        for t in p['tasks']:
            s = p['sections'].get(t['id'])
            rows.append(dict(t, section=bool(s), checks=s['checks'] if s else None, leftovers=len(s['leftovers']) if s else 0,
                             cats=self.classify(defs, t['apps'], [t['id']])))
        states = []
        for t in rows:
            if t['state'] not in states:
                states.append(t['state'])
        return dict(tasks=rows, apps=sources.APPS, states=states, path=p['path'], categories=self.cat_names(defs))

    def task(self, tid):
        p = self.plan()
        t = next((t for t in p['tasks'] if t['id'] == tid), None)
        s = p['sections'].get(tid)
        if t is None and s is None:
            raise KeyError(f'タスクがありません: {tid}')
        html = self.render(s['text'], p['path']) if s else ''
        return dict(task=t, html=html, anchor=s['anchor'] if s else None, path=p['path'],
                    note='' if s else '工程表に節がありません(表の行だけ)')

    # ---- 4. 手法と評価 ----
    def methods(self):
        out = []
        defs = self.cat_defs()
        for o in self.overviews():
            sec = o['sections'].get(4)
            items = []
            for e in o['evals']:
                # 分野は見出しの言葉、決まらなければ節の中のリンク先の文書(docs/ からの相対)で決める
                docs = [r[len('docs/'):] for k, r, _ in (sources.resolve(o['path'], t) for _, t in sources.links(e['text']))
                        if k == 'file' and r.startswith('docs/')]
                cats = self.classify(defs, [o['app']], sources.task_refs(e['title']), (), e['title'])
                if cats == [sources.OTHER]:   # 見出しだけで決まらなければ、リンク先の文書で
                    cats = self.classify(defs, [o['app']], (), docs, '')
                items.append(dict(title=e['title'], title_html=markdown.inline(e['title']), anchor=e['anchor'],
                                  html=self.render(e['text'], o['path']),
                                  tables=len(e['tables']), cats=cats))
            out.append(dict(app=o['app'], path=o['path'], title=o['title'], anchor=sec['anchor'] if sec else None,
                            intro=self.render(_intro(sec['text']) if sec else '', o['path']), methods=items))
        recs = sources.test_records(self.root)
        for r in recs:
            r['apps'] = _record_apps(r['target'])
        return dict(apps=out, test_records=recs, policy=sources.POLICY, categories=self.cat_names(defs))

    # ---- 5. 食い違いの検査 ----
    def checks(self):
        p, ovs = self.plan(), self.overviews()
        order = [t['id'] for t in p['tasks']]
        state = {t['id']: t['state'] for t in p['tasks']}
        out = []

        def add(kind, level, msg, path, line=None, anchor=None):
            out.append(dict(kind=kind, level=level, message=msg, path=path, line=line, anchor=anchor))

        # 工程表で完了なのに、概要の機能一覧で予定・作業中のまま
        for o in ovs:
            for f in o['features']:
                if not f['state'].startswith(('予定', '作業中')):
                    continue
                ts = [t for t in sources.task_refs(f['tasks'], order) if t in state]
                if ts and all(state[t].startswith('完了') for t in ts):
                    add('機能の状態', 'warn', f'「{f["name"]}」は {o["path"]} で「{f["state"]}」だが、工程表では {", ".join(ts)} が完了',
                        o['path'], f['line'])
        # 概要の最終更新のタスクより後に完了した、そのアプリのタスク
        for o in ovs:
            if not o['updated_task']:
                add('最終更新', 'warn', f'{o["path"]} に「最終更新 … Txx まで」の行がない', o['path'], 3)
                continue
            last = sources.task_key(o['updated_task'])
            later = [t['id'] for t in p['tasks'] if o['app'] in t['apps'] and t['state'].startswith('完了')
                     and sources.task_key(t['id']) > last]
            if later:
                add('最終更新', 'warn', f'{o["path"]} の最終更新は {o["updated_task"]} までだが、その後に {", ".join(later)}({o["app"]})が完了',
                    o['path'], 3)
        # リンク切れ
        docs = sources.doc_paths(self.root)
        for d in docs:
            text = sources.read(self.root, d)
            ids = {markdown.slug(m.group(2)) for m in map(markdown.HEADING.match, text.split('\n')) if m}
            for line, target in sources.links(text):
                kind, rel, anchor = sources.resolve(d, target)
                if kind == 'url':
                    continue
                if kind == 'anchor':
                    if anchor and markdown.slug(anchor) not in ids:
                        add('リンク切れ', 'info', f'{d} の {line} 行目: ページの中の見出し「#{anchor}」がない', d, line)
                    continue
                if rel.startswith('..') or not os.path.exists(os.path.join(self.root, rel)):
                    add('リンク切れ', 'warn', f'{d} の {line} 行目: {target} がない', d, line)
        # docs/README.md の一覧にない文書
        idx = sources.read(self.root, sources.DOCS_README)
        listed = set()
        for _, target in sources.links(idx):
            kind, rel, _ = sources.resolve(sources.DOCS_README, target)
            if kind == 'file':
                listed.add(rel)
        for d in docs:
            if d.startswith('docs/') and d != sources.DOCS_README and d not in listed:
                add('一覧にない文書', 'warn', f'{d} が docs/README.md の一覧にない', d)
        # 工程表の表と節
        for t in p['tasks']:
            if t['id'] not in p['sections']:
                if t['state'] in ('未着手', '保留'):   # 題だけのタスク(着手のときに節を書く)
                    add('節のないタスク', 'info', f'{t["id"]}({t["state"]})は表だけで節がない(着手のときに書く)', p['path'], t['line'])
                else:
                    add('節のないタスク', 'warn', f'{t["id"]}({t["state"]})の節が工程表にない', p['path'], t['line'])
        for tid, s in p['sections'].items():
            if tid not in state:
                add('表にないタスク', 'warn', f'{tid} の節があるが、進み具合の表にない', p['path'], s['line'], s['anchor'])
            elif state[tid].startswith('完了') and s['checks']['todo']:
                add('完了条件', 'warn', f'{tid} は完了だが、完了条件に印のない項目が {s["checks"]["todo"]} つある',
                    p['path'], s['line'], s['anchor'])
        # 分野の定義(categories.md): 工程表にないタスク・ない文書、どの分野の表にもないタスク(その他になる)
        for app, rows in self.cat_defs(order).items():
            listed = set()
            for r in rows:
                listed.update(r['tasks'])
                for t in r['tasks']:
                    if t not in state:
                        add('分野分け', 'info', f'{sources.CATEGORIES} の {app}「{r["name"]}」のタスク {t} が工程表にない', sources.CATEGORIES, r['line'])
                for d in r['docs']:
                    if not os.path.isfile(os.path.join(self.root, 'docs', d)):
                        add('分野分け', 'info', f'{sources.CATEGORIES} の {app}「{r["name"]}」の文書 docs/{d} がまだない', sources.CATEGORIES, r['line'])
            for t in p['tasks']:
                if app in t['apps'] and t['id'] not in listed:
                    add('分野分け', 'info', f'{app}のタスク {t["id"]} は {sources.CATEGORIES} のどの分野にもない(「その他」として扱う)',
                        sources.CATEGORIES, None)
        return dict(items=out, counts={k: sum(1 for c in out if c['level'] == k) for k in ('warn', 'info')})

    # ---- 6. 文書を読む ----
    def docs(self):
        return dict(docs=sources.doc_paths(self.root))

    def doc(self, path):
        rel = self.safe_path(path)
        return dict(path=rel, html=self.render(sources.read(self.root, rel), rel))

    def safe_path(self, path):
        """docs/ の Markdown と CLAUDE.md・README.md だけ読ませる。ほかは ValueError"""
        p = (path or '').replace('\\', '/').strip()
        if not p or p.startswith('/') or '\0' in p:
            raise ValueError('文書のパスが不正です')
        rel = os.path.normpath(p).replace(os.sep, '/')
        if rel.startswith('..') or rel not in sources.doc_paths(self.root):
            raise PermissionError(f'この文書は読めません(docs/ と CLAUDE.md・README.md だけ): {path}')
        full = os.path.realpath(os.path.join(self.root, rel))
        if not full.startswith(os.path.realpath(self.root) + os.sep):
            raise PermissionError(f'この文書は読めません: {path}')
        return rel

    def render(self, text, base):
        return markdown.to_html(text, self.linker(base))

    def linker(self, base, allowed=None):
        """文書 base の中のリンクを画面のリンクにする関数(markdown.inline の link)"""
        allowed = allowed if allowed is not None else set(sources.doc_paths(self.root))

        def link(target):
            kind, rel, anchor = sources.resolve(base, target)
            if kind == 'url':
                return ('url', target) if target.startswith(('http://', 'https://')) else None
            if kind == 'anchor':
                return ('doc', base, markdown.slug(anchor))
            if rel in allowed:
                return ('doc', rel, markdown.slug(anchor) if anchor else '')
            return None
        return link


def _triage_view(e, cand, link=None):
    """画面に出す印と質問。cand(今の候補)があれば、印を付けたときの写しから本文が変わったか"""
    if not e:
        return None
    qs = e.get('questions') or []
    snap = e.get('snapshot') or {}
    return dict(mark=e.get('mark'), reason=e.get('reason') or '', marked_at=e.get('marked_at'), task=e.get('task'),
                questions=[dict(id=q.get('id'), text=q.get('text') or '', asked_at=q.get('asked_at'), answer=q.get('answer'),
                                answered_at=q.get('answered_at'),
                                answer_html=markdown.inline(q['answer'], link) if q.get('answer') else '') for q in qs],
                waiting=sum(1 for q in qs if not q.get('answer')), answered=sum(1 for q in qs if q.get('answer')),
                changed=bool(cand and snap.get('text') and snap['text'] != cand['text']), snapshot_text=snap.get('text') or '')


def _lead(text):
    """親の項目の頭(「自作の改良(…)」-> 「自作の改良」)"""
    return re.split(r'[(::]', text, 1)[0].strip()


def _intro(text):
    """4 の節の、最初の ### より前の部分"""
    return text.split('\n### ', 1)[0]


def _record_apps(target):
    if '楽曲分析' in target:
        return ['楽曲分析']
    if any(w in target for w in ('対応付け', '局所テンポ', '演奏')):
        return ['演奏の分析']
    if any(w in target for w in ('採譜', '提案', 'annotator')):
        return ['採譜']
    return []
