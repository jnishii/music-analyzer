"""開発管理アプリ(dev_dashboard)の検査

- 読み取りの検査は今の文書(このリポジトリの docs/ と CLAUDE.md)で行う。文書の形(見出し・表の列)が変わったら落ちるので、
  そのときは src/dev_dashboard/sources.py を直す。数は文書が少し増えても落ちないように「少なくとも」で確かめる
- サーバーの検査はポート 0 で立てたサーバーに要求を送る(Host の検査、docs の外を読めない)
"""
import http.client
import json
import os
import re
import shutil
import urllib.parse
from http.server import ThreadingHTTPServer

import pytest

from dev_dashboard import dashboard, markdown, server, sources, triage
from serve_util import serve_in_thread  # noqa: E402

ROOT = sources.ROOT


# ---- 今の文書の読み取り ----

def test_工程表のタスクと節():
    p = sources.plan(ROOT)
    ids = [t['id'] for t in p['tasks']]
    for k in range(0, 47):   # T00〜T46 がある(T10 は T10a〜T10c)
        tid = f'T{k:02d}'
        assert tid in ids or any(i.startswith(tid) and i[len(tid):].isalpha() for i in ids), tid
    assert len(ids) == len(set(ids))
    assert all(t['state'] for t in p['tasks']) and all(t['apps'] for t in p['tasks'])
    assert set(a for t in p['tasks'] for a in t['apps']) <= set(sources.APPS)
    # 節がないのは未着手(題だけのタスク)だけ。節は表にある
    assert all(t['state'] == '未着手' for t in p['tasks'] if t['id'] not in p['sections'])
    assert set(p['sections']) <= set(ids)
    assert len(p['sections']) >= 45
    s = p['sections']['T41']
    assert s['title'].startswith('(B2)') and '完了条件' in s['text'] and s['checks']['done'] >= 3
    assert any('取り消しの履歴' in x['text'] for x in s['leftovers'])
    assert sum(len(x['leftovers']) for x in p['sections'].values()) >= 20
    assert any('開発管理アプリ' in d['title'] for d in p['decisions']) and len(p['decisions']) >= 3


def test_概要の機能と節():
    ovs = {o['app']: o for o in sources.overviews(ROOT)}
    assert {'採譜', '楽曲分析', '演奏の分析', '開発管理'} <= set(ovs)
    for app in ('採譜', '楽曲分析', '演奏の分析'):
        o = ovs[app]
        assert set(range(1, 7)) <= set(o['sections']), app
        assert len(o['features']) >= 10, app
        assert all(any(f['state'].startswith(s) for s in sources.STATES) for f in o['features']), app
        assert any(f['state'].startswith('済') for f in o['features']) and len(o['evals']) >= 3, app
        assert sum(len(e['tables']) for e in o['evals']) >= 3, app
        assert o['problems'] and o['future'], app
        assert re.fullmatch(r'T\d+[a-z]?', o['updated_task'] or ''), app
    assert ovs['開発管理']['updated_task'] and ovs['開発管理']['features']


def test_そのほかの文書():
    recs = sources.test_records(ROOT)
    assert len(recs) >= 7 and all(r['date'] and r['target'] for r in recs)
    nxt = sources.claude_next(ROOT)
    assert len(nxt) >= 5 and [c['no'] for c in nxt] == list(range(1, len(nxt) + 1))
    st = sources.app_status(ROOT)
    assert {'採譜', '楽曲分析', '演奏の分析'} <= {r['app'] for r in st['rows']}
    assert all('主な数字(評価用データ TEST)' in r['cells'] for r in st['rows'])
    docs = sources.doc_paths(ROOT)
    assert docs[:2] == ['CLAUDE.md', 'README.md'] and 'docs/development/plan.md' in docs


def test_次の作業の候補():
    d = dashboard.Dashboard(ROOT).candidates()
    items = d['items']
    kinds = {c['kind'] for c in items}
    # タスクの候補は未着手のタスクがあるときだけ(T44 の完了で未着手のタスクがなくなった)
    assert set(dashboard.KINDS) - {'タスク'} <= kinds <= set(dashboard.KINDS)
    assert len(items) >= 120
    ids = [c['id'] for c in items]
    assert len(ids) == len(set(ids))
    assert all(re.fullmatch(r'[a-z]+-[0-9a-zA-Z]+(-\d+)?', i) for i in ids)
    assert all(set(c['apps']) <= set(sources.APPS) and c['source']['path'] for c in items)
    # 未着手のタスクは task-<ID>、残した問題は文ごと、判断が要るものがある
    p = sources.plan(ROOT)
    todo = [t['id'] for t in p['tasks'] if t['state'] == '未着手']
    assert {f'task-{t}' for t in todo} <= set(ids)
    # 作業中・保留のタスクも候補に出る
    assert ('タスク' in kinds) == any(t['state'] in ('未着手', '作業中', '保留') for t in p['tasks'])
    assert sum(1 for c in items if c['source'].get('task') == 'T41' and c['kind'] == '問題') == 2
    assert any(c['judge'] for c in items)
    # 予定・検討中の機能は 3 つの概要から
    assert {c['apps'][0] for c in items if c['kind'] == '機能'} >= {'採譜', '楽曲分析', '演奏の分析'}


def test_候補のIDの安定性():
    body = '自動分析は誤りが多い(TEST で調 70.3%、ローマ数字 53.3%)。分析に使う曲は人が TSV を確かめる前提'
    a = dashboard.candidate_id('prob', 'score_analysis/problems', body)
    # 数字・句読点・空白・後ろの方の直し・リンクの先では変わらない
    assert dashboard.candidate_id('prob', 'score_analysis/problems', body.replace('70.3', '71.0').replace('53.3', '55')) == a
    assert dashboard.candidate_id('prob', 'score_analysis/problems', body.replace('、', ',').replace(' ', '')) == a
    assert dashboard.candidate_id('prob', 'score_analysis/problems', body.replace('確かめる前提', '確かめてから使う')) == a
    l1 = '[evaluation.md](evaluation.md) の誤りの傾向を直す'
    assert dashboard.candidate_id('n', 'k', l1) == dashboard.candidate_id('n', 'k', l1.replace('(evaluation.md)', '(../x/evaluation.md)'))
    # 頭を書き直す・出どころが変わると変わる
    assert dashboard.candidate_id('prob', 'score_analysis/problems', '自作の' + body) != a
    assert dashboard.candidate_id('prob', 'performance/problems', body) != a


def test_候補のIDは文書を少し直しても同じ(tmp_path):
    """文書の写しで、数字と文の後ろを直し、行を足しても、もとの候補の ID が残る"""
    root = _copy_docs(tmp_path)
    before = {c['id']: c['text'] for c in dashboard.Dashboard(root).candidates()['items']}
    p = os.path.join(root, 'docs', 'score_analysis', 'overview.md')
    text = open(p, encoding='utf-8').read()
    text = text.replace('TEST の 5 曲は 3 度使った', 'TEST の 5 曲は 4 度使った')
    text = text.replace('## 6. 今後検討すべき機能・手法\n', '## 6. 今後検討すべき機能・手法\n\n- 新しく足した案\n')
    open(p, 'w', encoding='utf-8').write(text)
    after = {c['id']: c['text'] for c in dashboard.Dashboard(root).candidates()['items']}
    assert set(before) <= set(after)
    assert len(after) == len(before) + 1


def test_食い違いの検査(tmp_path):
    d = dashboard.Dashboard(ROOT).checks()
    kinds = {c['kind'] for c in d['items']}
    assert 'リンク切れ' not in kinds and '一覧にない文書' not in kinds and '表にないタスク' not in kinds
    # 写しを壊すと見つかる
    root = _copy_docs(tmp_path)
    with open(os.path.join(root, 'docs', 'performance', 'extra.md'), 'w', encoding='utf-8') as f:
        f.write('# 一覧にない文書\n\n[ない文書](nai.md) と [ない見出し](#nai) と [区間ではない][−1, 2](弱く支持)\n')
    p = os.path.join(root, 'docs', 'performance', 'overview.md')
    text = open(p, encoding='utf-8').read()
    text = re.sub(r'(T\d+)\s*まで', 'T30 まで', text, count=1)
    text = text.replace('| 済 | T42, T43 | [app_spec.md](app_spec.md) の画面 |', '| 予定 | T42, T43 | [app_spec.md](app_spec.md) の画面 |')
    open(p, 'w', encoding='utf-8').write(text)
    msgs = [(c['kind'], c['message']) for c in dashboard.Dashboard(root).checks()['items']]
    assert ('一覧にない文書', 'docs/performance/extra.md が docs/README.md の一覧にない') in msgs
    assert any(k == 'リンク切れ' and 'nai.md' in m for k, m in msgs)
    assert any(k == 'リンク切れ' and '#nai' in m for k, m in msgs)
    assert sum(1 for k, m in msgs if k == 'リンク切れ' and 'extra.md' in m) == 2
    assert any(k == '最終更新' and 'performance/overview.md' in m and 'T42' in m for k, m in msgs)
    assert any(k == '機能の状態' and 'グラフの段' in m for k, m in msgs)


def test_markdownの変換():
    links = []

    def link(t):
        links.append(t)
        return ('doc', 'docs/a.md', 'x') if t.endswith('.md') else None
    h = markdown.to_html('# 見出し 1\n\n| a | b \\| c |\n|---|---|\n| `x|y` | **太** |\n\n- 一\n  - 二\n    続き\n- 三\n\n'
                         '段落 [リンク](a.md) <script>\n\n```\n<b>\n```\n> 引用', link)
    assert '<h1 id="見出し-1">' in h and '<th>b | c</th>' in h and '<b>太</b>' in h
    assert '<ul><li>一<ul><li>二 続き</li></ul></li><li>三</li></ul>' in h
    assert 'href="#doc/docs/a.md#x"' in h and '&lt;script&gt;' in h and '<pre><code>&lt;b&gt;</code></pre>' in h
    assert '<blockquote><p>引用</p></blockquote>' in h
    assert links == ['a.md']
    assert markdown.inline('[−0.45, −0.10](弱く支持)') == '[−0.45, −0.10](弱く支持)'


# ---- サーバー ----

class Client:
    def __init__(self, httpd):
        self.port = httpd.server_address[1]

    def get(self, path, headers=None):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=30)
        c.request('GET', path, headers=headers or {})
        r = c.getresponse()
        body = r.read()
        c.close()
        try:
            return r.status, json.loads(body)
        except ValueError:
            return r.status, body

    def api(self, url, **q):
        return self.get(url + ('?' + urllib.parse.urlencode(q) if q else ''))

    def post(self, path, body, headers=None):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=30)
        c.request('POST', path, body=json.dumps(body).encode('utf-8'), headers=dict({'Content-Type': 'application/json'}, **(headers or {})))
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, json.loads(data)


def _serve(app):
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), server.make_handler(app, extra_hosts=('127.0.0.1',)))
    serve_in_thread(httpd)
    return httpd


@pytest.fixture
def client(tmp_path):
    # 印と質問は一時フォルダに(リポジトリの docs/development/triage.json は書かない)
    httpd = _serve(dashboard.Dashboard(ROOT, triage_path=str(tmp_path / 'triage.json')))
    yield Client(httpd)
    httpd.shutdown()
    httpd.server_close()


def test_APIと画面(client):
    for path in ('/api/overview', '/api/candidates', '/api/tasks', '/api/methods', '/api/checks', '/api/docs'):
        st, r = client.api(path)
        assert st == 200 and isinstance(r, dict), path
    st, r = client.api('/api/overview')
    assert {a['app'] for a in r['apps']} >= {'採譜', '楽曲分析', '演奏の分析'} and r['counts']['tasks'] >= 49
    st, r = client.api('/api/task', id='T41')
    assert st == 200 and '完了条件' in r['html'] and r['task']['id'] == 'T41'
    st, r = client.api('/api/task', id='T99')
    assert st == 404
    st, r = client.api('/api/doc', path='docs/README.md')
    assert st == 200 and 'href="#doc/docs/development/plan.md"' in r['html']
    st, body = client.get('/')
    assert st == 200 and '開発管理' in body.decode('utf-8')
    st, r = client.get('/api/nai')
    assert st == 404


def test_Hostの検査(client):
    st, r = client.get('/api/overview', headers={'Host': 'evil.example'})
    assert st == 403
    st, r = client.get('/', headers={'Host': 'evil.example:8769'})
    assert st == 403
    st, r = client.get('/api/overview', headers={'Host': 'localhost:8769'})
    assert st == 200


@pytest.mark.parametrize('path', ['../README.md', 'docs/../../x.md', '/etc/passwd', 'src/dev_dashboard/server.py',
                                  'docs/README.md/../../pyproject.toml', 'pyproject.toml', '', 'docs/nai.md'])
def test_docsの外は読めない(client, path):
    st, r = client.api('/api/doc', path=path)
    assert st in (400, 403) and 'error' in r


def test_静的なファイルの外は読めない(client):
    st, _ = client.get('/../sources.py')
    assert st == 404
    st, _ = client.get('/%2e%2e/sources.py')
    assert st == 404


# ---- 候補への印と質問(T46) ----

def test_リポジトリのtriageは読める():
    data, _ = triage.load(os.path.join(ROOT, triage.PATH))
    assert isinstance(data['items'], dict) and data['about']
    # 書いてある印は 採用・保留・やめる のどれか、質問は決まったキーを持つ
    for e in data['items'].values():
        assert e.get('mark') in (None, *triage.MARKS)
        assert all({'id', 'text', 'asked_at', 'answer', 'answered_at'} <= set(q) for q in e.get('questions') or [])


def test_印と理由と質問(client, tmp_path):
    path = tmp_path / 'triage.json'
    st, d = client.api('/api/candidates')
    assert st == 200 and d['triage']['mtime'] is None and d['marks'] == triage.MARKS
    cid, cid2 = d['items'][0]['id'], d['items'][5]['id']
    # 印と理由
    st, d = client.post('/api/triage', dict(op='mark', id=cid, mark='採用', reason='先にやる', base_mtime=None))
    assert st == 200 and path.exists() and not (tmp_path / 'triage.json.bak').exists()
    c = next(x for x in d['items'] if x['id'] == cid)
    assert c['triage']['mark'] == '採用' and c['triage']['reason'] == '先にやる' and c['triage']['marked_at']
    m1 = d['triage']['mtime']
    # 読み直しても残る
    st, d = client.api('/api/candidates')
    assert next(x for x in d['items'] if x['id'] == cid)['triage']['mark'] == '採用' and d['triage']['mtime'] == m1
    # 質問を 2 つ足す(.bak に 1 世代前)
    st, d = client.post('/api/triage', dict(op='ask', id=cid2, text='どの曲から確かめる?', base_mtime=m1))
    assert st == 200 and (tmp_path / 'triage.json.bak').exists()
    bak = json.loads((tmp_path / 'triage.json.bak').read_text(encoding='utf-8'))
    assert cid in bak['items'] and cid2 not in bak['items']
    st, d = client.post('/api/triage', dict(op='ask', id=cid2, text='二つ目', base_mtime=d['triage']['mtime']))
    t2 = next(x for x in d['items'] if x['id'] == cid2)['triage']
    assert t2['mark'] is None and [q['id'] for q in t2['questions']] == ['q1', 'q2'] and t2['waiting'] == 2
    assert d['triage']['summary']['waiting'] == 2 and d['triage']['summary']['adopted_no_task'] == 1
    # 読み込んだ後に別の所で書かれていれば 409。overwrite で最新に当てる(別の所で書いた分は消えない)
    data = json.loads(path.read_text(encoding='utf-8'))
    data['items'][cid2]['questions'][0].update(answer='Op.1 から', answered_at='2026-12-03T12:00:00+09:00')
    data['items'][cid]['task'] = 'T47'
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    os.utime(path, (1e9, 1e9))
    old = d['triage']['mtime']
    st, r = client.post('/api/triage', dict(op='mark', id=cid2, mark='保留', base_mtime=old))
    assert st == 409 and 'error' in r and r['exists']['path'].endswith('triage.json')
    st, d = client.post('/api/triage', dict(op='mark', id=cid2, mark='保留', base_mtime=old, overwrite=True))
    assert st == 200
    t1 = next(x for x in d['items'] if x['id'] == cid)['triage']
    t2 = next(x for x in d['items'] if x['id'] == cid2)['triage']
    assert t1['task'] == 'T47' and t2['mark'] == '保留' and t2['questions'][0]['answer'] == 'Op.1 から' and t2['answered'] == 1
    assert d['triage']['summary']['adopted_no_task'] == 0 and d['triage']['summary']['waiting'] == 1
    # 答えのある質問は取り消せない。答えのない質問は取り消せる
    m = d['triage']['mtime']
    st, r = client.post('/api/triage', dict(op='unask', id=cid2, qid='q1', base_mtime=m))
    assert st == 400
    st, d = client.post('/api/triage', dict(op='unask', id=cid2, qid='q2', base_mtime=m))
    assert st == 200 and [q['id'] for q in next(x for x in d['items'] if x['id'] == cid2)['triage']['questions']] == ['q1']
    # 印の取り消し(理由も消える)。印も質問もタスクもなくなった候補はファイルから消える
    st, d = client.post('/api/triage', dict(op='mark', id=cid, mark=None, base_mtime=d['triage']['mtime']))
    t1 = next(x for x in d['items'] if x['id'] == cid)['triage']
    assert st == 200 and t1['mark'] is None and t1['reason'] == '' and t1['task'] == 'T47'
    data = json.loads(path.read_text(encoding='utf-8'))
    data['items'][cid]['task'] = None
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    st, d = client.api('/api/candidates')
    st, d = client.post('/api/triage', dict(op='mark', id=cid, mark='やめる', base_mtime=d['triage']['mtime']))
    st, d = client.post('/api/triage', dict(op='mark', id=cid, mark=None, base_mtime=d['triage']['mtime']))
    assert cid not in json.loads(path.read_text(encoding='utf-8'))['items']
    # 人が読める形: 字下げ 2、日本語はそのまま、キーの順が決まっている
    text = path.read_text(encoding='utf-8')
    assert text.startswith('{\n  "about": ') and '保留' in text and '\\u' not in text
    e = json.loads(text)['items'][cid2]
    assert list(e) == triage.ITEM_KEYS and list(e['snapshot']) == triage.SNAP_KEYS and list(e['questions'][0]) == triage.Q_KEYS
    assert e['snapshot']['text'] == next(x for x in d['items'] if x['id'] == cid2)['text']
    # 全体の画面の数
    st, o = client.api('/api/overview')
    assert o['triage']['waiting'] == 0 and o['triage']['answered'] == 1 and o['triage']['marks']['保留'] == 1


def test_印と質問の不正な要求(client):
    st, d = client.api('/api/candidates')
    cid = d['items'][0]['id']
    assert client.post('/api/triage', dict(op='mark', id=cid, mark='たぶん', base_mtime=None))[0] == 400
    assert client.post('/api/triage', dict(op='ask', id=cid, text='  ', base_mtime=None))[0] == 400
    assert client.post('/api/triage', dict(op='mark', id='nai-00000000', mark='採用', base_mtime=None))[0] == 404
    assert client.post('/api/triage', dict(op='nai', id=cid, base_mtime=None))[0] == 400
    assert client.post('/api/triage', dict(op='unask', id=cid, qid='q9', base_mtime=None))[0] == 404
    assert client.post('/api/triage', dict(op='mark', id=cid, mark='採用', base_mtime=None), headers={'Host': 'evil.example'})[0] == 403
    assert client.post('/api/nai', {})[0] == 404


def test_文書が変わっても印が残り_消えた候補を出す(tmp_path):
    root = _copy_docs(tmp_path)
    tpath = str(tmp_path / 'triage.json')
    app = dashboard.Dashboard(root, triage_path=tpath)
    p = os.path.join(root, 'docs', 'score_analysis', 'overview.md')
    text = open(p, encoding='utf-8').read()
    lines = [ln for ln in text.split('\n') if ln.startswith('- ') and 'TEST の 5 曲は 3 度使った' in ln]
    assert lines, '写しの文書に検査に使う行がない(score_analysis/overview.md)'
    items = app.candidates()['items']
    c = next(x for x in items if x['kind'] == '問題' and 'TEST の 5 曲は 3 度使った' in x['text'])
    d = app.triage(dict(op='mark', id=c['id'], mark='採用', reason='r', base_mtime=None))
    d = app.triage(dict(op='ask', id=c['id'], text='質問', base_mtime=d['triage']['mtime']))
    # 数字を直し、別の行を足しても、同じ候補に印が付いたまま。本文が変わったことがわかる
    open(p, 'w', encoding='utf-8').write(text.replace('TEST の 5 曲は 3 度使った', 'TEST の 5 曲は 4 度使った')
                                         .replace('## 6. 今後検討すべき機能・手法\n', '## 6. 今後検討すべき機能・手法\n\n- 新しく足した案\n'))
    d = app.candidates()
    c2 = next(x for x in d['items'] if x['id'] == c['id'])
    assert not c2.get('orphan') and c2['triage']['mark'] == '採用' and c2['triage']['changed'] and '4 度' in c2['text']
    assert d['triage']['summary']['orphans'] == 0
    # 行を消すと「元の候補が見つからない」として写しから出す
    open(p, 'w', encoding='utf-8').write(text.replace(lines[0] + '\n', ''))
    d = app.candidates()
    o = [x for x in d['items'] if x.get('orphan')]
    assert [x['id'] for x in o] == [c['id']] and o[0]['triage']['mark'] == '採用' and o[0]['text'] == c['text']
    assert o[0]['kind'] == c['kind'] and o[0]['triage']['waiting'] == 1
    assert d['triage']['summary']['orphans'] == 1 and app.overview()['triage']['orphans'] == 1
    # 消えた候補の印も取り消せる(写しは残す)
    d = app.triage(dict(op='mark', id=c['id'], mark=None, base_mtime=d['triage']['mtime']))
    o = next(x for x in d['items'] if x['id'] == c['id'])
    assert o['orphan'] and o['triage']['mark'] is None and o['triage']['questions']


def test_壊れたtriageは書かずに知らせる(tmp_path):
    tpath = tmp_path / 'triage.json'
    tpath.write_text('{ 壊れた', encoding='utf-8')
    app = dashboard.Dashboard(ROOT, triage_path=str(tpath))
    d = app.candidates()
    assert d['triage']['error'] and len(d['items']) >= 120
    assert 'error' in app.overview()['triage']
    with pytest.raises(ValueError):
        app.triage(dict(op='mark', id=d['items'][0]['id'], mark='採用', overwrite=True))
    assert tpath.read_text(encoding='utf-8') == '{ 壊れた'


def _copy_docs(tmp_path):
    """文書だけの写し(docs/・CLAUDE.md・README.md)。git は使わない"""
    root = tmp_path / 'repo'
    shutil.copytree(os.path.join(ROOT, 'docs'), root / 'docs')
    for f in ('CLAUDE.md', 'README.md'):
        shutil.copy(os.path.join(ROOT, f), root / f)
    return str(root)


# ---- 分野分け(T57。docs/development/categories.md) ----

def test_分野の定義の読み取り():
    plan = sources.plan(ROOT)
    order = [t['id'] for t in plan['tasks']]
    c = sources.categories(ROOT, order)['apps']
    rows = {r['name']: r for r in c['楽曲分析']}
    assert list(rows) == ['和声', '終止', '句', 'IDyOM', 'その他']
    assert {'T31', 'T53', 'T55'} <= set(rows['和声']['tasks'])
    assert {'T47', 'T49', 'T50', 'T52', 'T54'} <= set(rows['IDyOM']['tasks'])   # T47〜T52 は工程表の並びで広がる
    assert 'score_analysis/chord_methods.md' in rows['和声']['docs'] and 'score_analysis/idyom.md' in rows['IDyOM']['docs']
    assert {'ローマ数字', 'harmonic_analysis'} <= set(rows['和声']['words']) and 'PAC' in rows['終止']['words']
    assert rows['その他']['docs'] == [] and rows['その他']['words'] == []


def test_分野の当てはめ():
    app = dashboard.Dashboard(ROOT)
    defs = app.cat_defs()
    cl = app.classify
    assert cl(defs, ['楽曲分析'], ['T31']) == ['和声', '終止']                      # 複数の分野に入る
    assert cl(defs, ['楽曲分析'], ['T44']) == ['その他'] and cl(defs, ['楽曲分析'], ['T999']) == ['その他']
    assert cl(defs, ['楽曲分析'], [], [], 'IDyOM のサプライズ') == ['IDyOM']        # 言葉
    assert cl(defs, ['楽曲分析'], [], ['score_analysis/phrase_estimation.md']) == ['句']   # 文書
    assert cl(defs, ['採譜'], ['T31']) == [] and cl(defs, ['演奏の分析'], ['T31'], [], '和声') == []   # 楽曲分析以外は空
    # API: 候補・タスク・手法に cats、アプリごとの分野の一覧
    cands = app.candidates()
    assert cands['categories'] == {'楽曲分析': ['和声', '終止', '句', 'IDyOM', 'その他']}
    assert all(isinstance(c['cats'], list) for c in cands['items'])
    assert all(c['cats'] for c in cands['items'] if '楽曲分析' in c['apps'])
    assert all(c['cats'] == [] for c in cands['items'] if '楽曲分析' not in c['apps'])
    tasks = {t['id']: t for t in app.tasks()['tasks']}
    assert tasks['T31']['cats'] == ['和声', '終止'] and tasks['T41']['cats'] == ['その他'] and tasks['T45']['cats'] == []
    assert tasks['T30']['cats'] == ['その他']   # 楽曲分析・演奏の分析
    ms = {m['title'][:3]: m for a in app.methods()['apps'] for m in a['methods'] if a['app'] == '楽曲分析'}
    assert ms['4.3']['cats'] == ['終止'] and ms['4.4']['cats'] == ['句']
    assert all(m['cats'] == [] for a in app.methods()['apps'] if a['app'] != '楽曲分析' for m in a['methods'])
    # 全体の画面: 楽曲分析の欄に分野ごとの数
    ov = {a['app']: a for a in app.overview()['apps']}
    cats = {c['name']: c for c in ov['楽曲分析']['categories']}
    assert list(cats) == ['和声', '終止', '句', 'IDyOM', 'その他'] and cats['和声']['candidates'] > 0
    assert ov['採譜']['categories'] is None and 'other_only' in ov['楽曲分析']


def test_分野分けの食い違いの検査(tmp_path):
    msgs = [c['message'] for c in dashboard.Dashboard(ROOT).checks()['items'] if c['kind'] == '分野分け']
    assert any('chord_methods.md' in m for m in msgs) or os.path.exists(os.path.join(ROOT, 'docs/score_analysis/chord_methods.md'))
    root = _copy_docs(tmp_path)
    p = os.path.join(root, 'docs', 'development', 'categories.md')
    text = open(p, encoding='utf-8').read().replace('T30・T38・T39・', 'T30・T98・T38・')   # T98 は工程表にない、T39 はどの分野にもない
    open(p, 'w', encoding='utf-8').write(text)
    items = [c for c in dashboard.Dashboard(root).checks()['items'] if c['kind'] == '分野分け']
    assert any('T98' in c['message'] and '工程表にない' in c['message'] for c in items)
    assert any('T39' in c['message'] and 'どの分野にもない' in c['message'] for c in items)
    assert all(c['level'] == 'info' for c in items)
    # 定義のファイルがなくても動く(分野は空)
    os.remove(p)
    app = dashboard.Dashboard(root)
    assert app.candidates()['categories'] == {} and all(c['cats'] == [] for c in app.candidates()['items'])
