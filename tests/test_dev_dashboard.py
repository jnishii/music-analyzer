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
import threading
import urllib.parse
from http.server import ThreadingHTTPServer

import pytest

from dev_dashboard import dashboard, markdown, server, sources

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
    assert kinds == set(dashboard.KINDS)
    assert len(items) >= 120
    ids = [c['id'] for c in items]
    assert len(ids) == len(set(ids))
    assert all(re.fullmatch(r'[a-z]+-[0-9a-zA-Z]+(-\d+)?', i) for i in ids)
    assert all(set(c['apps']) <= set(sources.APPS) and c['source']['path'] for c in items)
    # 未着手のタスクは task-<ID>、残した問題は文ごと、判断が要るものがある
    p = sources.plan(ROOT)
    todo = [t['id'] for t in p['tasks'] if t['state'] == '未着手']
    assert {f'task-{t}' for t in todo} <= set(ids)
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
    text = text.replace('| 局所テンポのグラフ(1本) | 済 | T42 |', '| 局所テンポのグラフ(1本) | 予定 | T42 |')
    open(p, 'w', encoding='utf-8').write(text)
    msgs = [(c['kind'], c['message']) for c in dashboard.Dashboard(root).checks()['items']]
    assert ('一覧にない文書', 'docs/performance/extra.md が docs/README.md の一覧にない') in msgs
    assert any(k == 'リンク切れ' and 'nai.md' in m for k, m in msgs)
    assert any(k == 'リンク切れ' and '#nai' in m for k, m in msgs)
    assert sum(1 for k, m in msgs if k == 'リンク切れ' and 'extra.md' in m) == 2
    assert any(k == '最終更新' and 'performance/overview.md' in m and 'T42' in m for k, m in msgs)
    assert any(k == '機能の状態' and '局所テンポのグラフ' in m for k, m in msgs)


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


@pytest.fixture
def client():
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), server.make_handler(dashboard.Dashboard(ROOT), extra_hosts=('127.0.0.1',)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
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


def _copy_docs(tmp_path):
    """文書だけの写し(docs/・CLAUDE.md・README.md)。git は使わない"""
    root = tmp_path / 'repo'
    shutil.copytree(os.path.join(ROOT, 'docs'), root / 'docs')
    for f in ('CLAUDE.md', 'README.md'):
        shutil.copy(os.path.join(ROOT, f), root / f)
    return str(root)
