"""楽曲分析アプリ(T39、score_analysis/app)のサーバーの API の検査

合成の楽譜(test_harmony.py と同じ)で: 楽譜の一覧(同じファイル名は 1 つ)、選べる推定の並び(人の修正 > 自動 > 手法)、
手法の「推定しないもの」、比べる推定、楽譜の音、フォルダの選択、精度の表(評価の関数を渡したときだけ)、Host の検査、
静的ファイルの外を読ませないこと、描画(verovio がなければ飛ばす)"""
import http.client
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import threading
import urllib.parse
from http.server import ThreadingHTTPServer

import pytest

from score_analysis import harmony
from score_analysis.app import server
from test_harmony import ENDS, PIECE, _xml


def _method_tsv(path, xml, missing=None, phrases=True):
    """手法の結果の TSV(自動分析を写し、頭に「# 手法:」と「# 推定しないもの:」を足す)"""
    text = harmony.to_text(harmony.analyze(xml))
    head = '# 手法: 検査\n' + (f'# 推定しないもの: {missing}\n' if missing else '')
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(head + text)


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

    def api(self, path, **q):
        return self.get(path + ('?' + urllib.parse.urlencode(q) if q else ''))


@pytest.fixture
def env(tmp_path):
    data = tmp_path / 'data'
    for perf in ('piece-o-p1', 'piece-s-p1'):
        (data / perf).mkdir(parents=True)
        _xml(str(data / perf / 'piece.xml'), PIECE, ENDS)
    other = tmp_path / 'mine'
    other.mkdir()
    shutil.copy(data / 'piece-o-p1' / 'piece.xml', other / 'song.musicxml')
    (other / 'memo.txt').write_text('x')
    out = tmp_path / 'analysis'
    return dict(data=str(data), dir=str(other), analysis=str(out), xml=str(data / 'piece-o-p1' / 'piece.xml'))


def _serve(app):
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), server.make_handler(app, extra_hosts=('127.0.0.1',)))
    threading.Thread(target=httpd.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True).start()
    return httpd


@pytest.fixture
def make(env):
    servers = []

    def f(**kw):
        kw.setdefault('chord_model', False)   # (b') の重みは検査ごとに渡す(T55)
        app = server.App(data=env['data'], dir=env['dir'], analysis_dir=env['analysis'], expert_dir=env['analysis'], **kw)
        httpd = _serve(app)
        servers.append(httpd)
        return Client(httpd)
    yield f
    for h in servers:
        h.shutdown()
        h.server_close()


def test_楽譜の一覧(make, env):
    st, r = make().api('/api/scores')
    assert st == 200
    assert [(s['id'], s['name'], s['expert'], s['tsv']) for s in r['pedb']] == [('pedb:piece-o-p1', 'piece', False, '')]
    assert r['dir'] == env['dir']


def test_推定の並びと自動分析(make, env):
    c = make()
    st, r = c.api('/api/analysis', score='pedb:piece-o-p1')
    assert st == 200
    assert [s['id'] for s in r['sources']] == ['auto'] and r['source'] == 'auto'
    assert len(r['measures']) == len(PIECE) and r['onsets'][0][0] == 0
    seg = next(s for s in r['data']['segs'] if s['bar'] == '4')
    assert seg['cadence'] == 'PAC' and r['data']['phrases'] == [0, 16, 32, 48, 84]
    # 鳴らす音: [位置, 長さ, 音高](四分音符)。1 小節目の頭は C3(全音符)と E4 G4 と C5(旋律の八分音符)
    first = [n for n in r['notes'] if n[0] == 0]
    assert sorted(n[2] for n in first) == [48, 64, 67, 72] and [n[1] for n in first if n[2] == 48] == [4]
    # 人が直した分析の TSV があれば先頭に。自動の出力のままなら自動の前
    h = harmony.analyze(env['xml'])
    path = harmony.default_path(env['xml'], env['analysis'])
    harmony.write(h, path)
    st, r = c.api('/api/analysis', score='pedb:piece-o-p1')
    assert [(s['id'], s['kind']) for s in r['sources']] == [('file', 'file'), ('auto', 'auto')] and r['source'] == 'file'
    with open(path, 'a', encoding='utf-8') as f:   # 行を足すと人が直したファイル
        f.write('2\t3\t\t\tvi\t\t\t\t\t\n')
    st, r = c.api('/api/analysis', score='pedb:piece-o-p1')
    assert r['sources'][0]['kind'] == 'edited' and r['source'] == 'file'
    assert any(s['bar'] == '2' and s['beat'] == 3 and s['roman'] == 'vi' for s in r['data']['segs'])


def test_手法と比べる(make, env):
    stem = os.path.basename(harmony.default_path(env['xml']))
    methods = os.path.join(env['analysis'], 'methods')
    _method_tsv(os.path.join(methods, 'm1', stem), env['xml'], missing='終止, 句')
    _method_tsv(os.path.join(methods, 'm2', stem), env['xml'])
    c = make()
    st, r = c.api('/api/analysis', score='pedb:piece-o-p1', source='method:m1', compare='auto')
    assert st == 200
    assert [s['id'] for s in r['sources']] == ['auto', 'method:m1', 'method:m2']
    assert r['source'] == 'method:m1' and r['data']['missing'] == ['句', '終止']
    assert r['data']['phrases'] == []   # 句を推定しない手法は句を補わない
    assert r['compare'] == 'auto' and r['compare_data']['phrases'] == [0, 16, 32, 48, 84]
    # 知らない推定は先頭のものに、自分と同じ比べる推定は付けない
    st, r = c.api('/api/analysis', score='pedb:piece-o-p1', source='method:nai', compare='auto')
    assert r['source'] == 'auto' and 'compare_data' not in r


def test_任意の楽譜とフォルダの選択(make, env):
    c = make()
    st, r = c.api('/api/browse')
    assert st == 200 and r['dir'] == env['dir'] and [f['name'] for f in r['files']] == ['song.musicxml']
    st, r = c.api('/api/analysis', score='file:' + os.path.join(env['dir'], 'song.musicxml'))
    assert st == 200 and r['score_name'] == 'song.musicxml'
    for bad in ('file:' + os.path.join(env['dir'], 'memo.txt'), 'file:/nai/song.xml', 'pedb:../mine', ''):
        st, r = c.api('/api/analysis', score=bad)
        assert st == 400 and r['error']
    assert c.api('/api/browse', dir='/nai/kamo')[0] == 400


def test_精度の表は評価の関数があるときだけ(make, env, monkeypatch):
    st, r = make().api('/api/accuracy', score='pedb:piece-o-p1')
    assert st == 200 and not r['available']
    # 注釈がある楽譜として、渡した評価の関数が推定ごとに呼ばれる(専門家の注釈そのものは表に入れない)
    from score_analysis import expert
    monkeypatch.setattr(expert, 'find', lambda xml, root=None: dict(piece='piece', path='x', rel='x', title='曲', barmap=None, bars=None))
    monkeypatch.setattr(expert, 'harmony_for', lambda xml, root=None: harmony.analyze(xml))
    seen = []

    def evaluate(xml, info, items):
        seen.extend(it['id'] for it in items)
        return dict(head=['調'], rows=[dict(id=it['id'], cells=['1%']) for it in items], piece=info['piece'], title='曲', dev=False)
    st, r = make(evaluate=evaluate).api('/api/accuracy', score='pedb:piece-o-p1')
    assert st == 200 and r['available'] and seen == ['auto'] and r['rows'][0]['cells'] == ['1%']


@pytest.mark.parametrize('host', ['evil.example', 'evil.example:8767', 'localhost.evil.example'])
def test_Host_が不正なら403(make, host):
    c = make()
    for path in ('/api/scores', '/', '/api/analysis?score=pedb:piece-o-p1'):
        st, r = c.get(path, headers={'Host': host})
        assert st == 403 and 'localhost' in r['error']


def test_静的ファイル(make):
    c = make()
    st, body = c.get('/')
    assert st == 200 and '楽曲分析' in body.decode('utf-8')
    assert c.get('/app.js')[0] == 200
    assert c.get('/../server.py')[0] == 404 and c.get('/%2e%2e/server.py')[0] == 404
    assert c.get('/api/nai')[0] == 404


def test_描画(env):
    """verovio はプロセスで最初に使ったスレッドでしか動かない(ほかの検査の描画のスレッドと別になる)ので、別のプロセスで確かめる"""
    if not importlib.util.find_spec('verovio'):
        pytest.skip('verovio が必要')   # importorskip で先に読み込むと verovio のフォントが読めなくなる
    code = ('import json, sys\n'
            'from score_analysis.app import server\n'
            'app = server.App(data=sys.argv[1], analysis_dir=sys.argv[2])\n'
            'r = app.render("pedb:piece-o-p1")\n'
            'print(json.dumps(dict(n=r["svg"].count(\'class="measure"\'), id=\'id="n-P1-1-1"\' in r["svg"])))\n')
    src = os.path.join(os.path.dirname(__file__), '..', 'src')
    out = subprocess.run([sys.executable, '-c', code, env['data'], env['analysis']], capture_output=True, text=True,
                         env=dict(os.environ, PYTHONPATH=src), timeout=120)
    assert out.returncode == 0, out.stderr
    r = json.loads(out.stdout.strip().splitlines()[-1])
    assert r == dict(n=len(PIECE), id=True)   # 小節の数と、音符の ID(画面で符頭の位置を探す)


# ---- 修正(T41)
def _post(c, body, headers=None):
    conn = http.client.HTTPConnection('127.0.0.1', c.port, timeout=30)
    conn.request('POST', '/api/analysis', body=json.dumps(body),
                 headers=dict({'Content-Type': 'application/json'}, **(headers or {})))
    r = conn.getresponse()
    out = r.status, json.loads(r.read())
    conn.close()
    return out


def _rows(r):
    return [{k: s[k] for k in ('q', 'key', 'roman', 'function', 'cadence', 'phrase')} for s in r['data']['segs']]


def test_修正を書いて読み直す(make, env):
    c = make()
    st, r = c.api('/api/analysis', score='pedb:piece-o-p1')
    assert r['source'] == 'auto' and r['file_mtime'] is None
    rows = _rows(r)
    i = next(k for k in range(len(rows) - 1) if rows[k]['roman'] != 'vi' and rows[k + 1]['q'] - rows[k]['q'] >= 1)
    rows[i].update(roman='vi', function='')
    q = rows[i]['q'] + 0.5   # 区切りを足して、そこから句
    rows.insert(i + 1, dict(rows[i], q=q, cadence='', phrase=True))
    st, r = _post(c, dict(score='pedb:piece-o-p1', rows=rows, source='auto', compare='auto', base_mtime=None))
    assert st == 200, r
    path = harmony.default_path(env['xml'], env['analysis'])
    assert r['source'] == 'file' and r['sources'][0]['kind'] == 'edited' and r['file_mtime'] == os.path.getmtime(path)
    assert r['compare'] == 'auto' and r['compare_data']   # 比べる推定もすぐ返る
    seg = r['data']['segs'][i]
    assert seg['roman'] == 'vi' and seg['function'] == 'T' and q in r['data']['phrases']
    text = open(path, encoding='utf-8').read()
    assert harmony.is_edited(path) and '# auto-sha1:' not in text and '# 元にした推定: 自動' in text
    # 読み直しても残る
    st, r2 = c.api('/api/analysis', score='pedb:piece-o-p1')
    assert r2['source'] == 'file' and _rows(r2) == _rows(r)
    # 自動の再分析では上書きしない
    from music_io import files
    with pytest.raises(files.FileExists):
        harmony.write(harmony.analyze(env['xml']), path)
    assert open(path, encoding='utf-8').read() == text
    # file を元に直すと、元にした推定の名前を引き継ぎ、前のものを .bak に
    rows = _rows(r2)
    rows[0]['cadence'] = 'HC'
    st, r3 = _post(c, dict(score='pedb:piece-o-p1', rows=rows, source='file', base_mtime=r2['file_mtime']))
    assert st == 200 and r3['data']['segs'][0]['cadence'] == 'HC'
    assert open(path + '.bak', encoding='utf-8').read() == text
    assert '# 元にした推定: 自動' in open(path, encoding='utf-8').read()
    # 取り消し(前の行の並びを送り直す)で前の中身に戻る
    st, r4 = _post(c, dict(score='pedb:piece-o-p1', rows=_rows(r2), source='file', base_mtime=r3['file_mtime']))
    assert st == 200 and _rows(r4) == _rows(r2)


def test_確かめと409(make, env):
    c = make()
    path = harmony.default_path(env['xml'], env['analysis'])
    harmony.write(harmony.analyze(env['xml']), path)   # 自動の出力の TSV がすでにある
    old = open(path, encoding='utf-8').read()
    st, r = c.api('/api/analysis', score='pedb:piece-o-p1', source='auto')
    body = dict(score='pedb:piece-o-p1', rows=_rows(r), source='auto', base_mtime=r['file_mtime'])
    st, e = _post(c, body)   # ほかの推定を元に直すと、今ある TSV は確かめる
    assert st == 409 and '自動の出力' in e['error'] and e['exists']['path'] == os.path.abspath(path)
    assert open(path, encoding='utf-8').read() == old and not os.path.exists(path + '.bak')
    st, r = _post(c, dict(body, overwrite=True))
    assert st == 200 and open(path + '.bak', encoding='utf-8').read() == old
    # 読み込んだ後に別の所で書かれていれば 409
    body = dict(score='pedb:piece-o-p1', rows=_rows(r), source='file', base_mtime=r['file_mtime'] - 10)
    st, e = _post(c, body)
    assert st == 409 and '別の所' in e['error']
    assert _post(c, dict(body, base_mtime=None))[0] == 409


@pytest.mark.parametrize('field, value, word', [('roman', 'Vx7', 'ローマ数字「Vx7」'), ('key', 'H', '調「H」'),
                                                 ('roman', '', 'ローマ数字「」'), ('cadence', 'XX', '終止「XX」'),
                                                 ('function', 'Q', '機能「Q」')])
def test_読めない値は知らせる(make, env, field, value, word):
    c = make()
    st, r = c.api('/api/analysis', score='pedb:piece-o-p1')
    rows = _rows(r)
    rows[1][field] = value
    st, e = _post(c, dict(score='pedb:piece-o-p1', rows=rows, source='auto'))
    assert st == 400 and word in e['error'] and '小節' in e['error']
    assert not os.path.exists(harmony.default_path(env['xml'], env['analysis']))


def test_読める書き方():
    from music_io import analysis_tsv as tsv
    for x in ('V7', 'ii6', 'V65/V', 'viio7/V', 'viiø42', 'bII6', '#iv6', 'IM42', 'V+6/IV', 'Ger65', 'It6', 'Fr6/V', 'N',
              'V7/V/V'):
        assert tsv.roman_ok(x), x
    for x in ('', 'X', 'Vi', 'IIII', 'V9', 'v/', 'N6', 'V7x'):
        assert not tsv.roman_ok(x), x


def test_専門家の注釈を元に直す(make, env, monkeypatch):
    from score_analysis import expert

    def fake(xml, root=None):
        h = harmony.analyze(xml)
        h.source, h.expert = 'expert', '注釈.tsv(CC BY-NC-SA)'
        return h
    monkeypatch.setattr(expert, 'find', lambda xml, root=None: dict(piece='piece', path='x', rel='注釈.tsv', title='曲',
                                                                     barmap=None, bars=None))
    monkeypatch.setattr(expert, 'harmony_for', fake)
    c = make()
    st, r = c.api('/api/analysis', score='pedb:piece-o-p1')
    assert r['source'] == 'expert'
    rows = _rows(r)
    rows[0]['roman'] = 'V'
    st, r = _post(c, dict(score='pedb:piece-o-p1', rows=rows, source='expert', compare='expert'))
    assert st == 200 and r['compare'] == 'expert'
    text = open(harmony.default_path(env['xml'], env['analysis']), encoding='utf-8').read()
    assert '# expert: 注釈.tsv(CC BY-NC-SA)' in text and '# 元にした推定: 専門家の注釈(注釈.tsv)' in text
    assert [s['id'] for s in r['sources']][:2] == ['file', 'expert']   # 人が直したものが先頭、専門家の注釈も選べる


def test_調和声を推定しない手法は元にできない(make, env):
    stem = os.path.basename(harmony.default_path(env['xml']))
    _method_tsv(os.path.join(env['analysis'], 'methods', 'm1', stem), env['xml'], missing='調・和声')
    c = make()
    st, r = c.api('/api/analysis', score='pedb:piece-o-p1', source='method:m1')
    st, e = _post(c, dict(score='pedb:piece-o-p1', rows=_rows(r), source='method:m1'))
    assert st == 400 and '調・和声' in e['error']


def test_POST_も_Host_を確かめる(make):
    c = make()
    assert _post(c, dict(score='pedb:piece-o-p1', rows=[]), headers={'Host': 'evil.example'})[0] == 403
    conn = http.client.HTTPConnection('127.0.0.1', c.port, timeout=30)
    conn.request('POST', '/api/nai', body='{}')
    assert conn.getresponse().status == 404


# ---- タブ分け(T56): 句の頭は和音と別に持ち、和声と句の推定を別々に選べる
def _phrase_q(r):
    return r['phrase']['data']['phrases']


def test_句の頭を置いても和音は分かれない(make, env):
    c = make()
    st, r = c.api('/api/analysis', score='pedb:piece-o-p1')
    assert r['phrase']['source'] == 'auto' and _phrase_q(r) == [0, 16, 32, 48, 84]
    rows = _rows(r)
    seg = next(s for s in r['data']['segs'] if s['end'] - s['q'] >= 1 and s['q'] not in _phrase_q(r))
    q = seg['q'] + 0.5   # 和音の途中に句の頭
    st, r2 = _post(c, dict(score='pedb:piece-o-p1', rows=rows, phrases=_phrase_q(r) + [q], source='auto', psource='auto',
                           compare='auto', pcompare='auto', base_mtime=None))
    assert st == 200, r2
    assert r2['source'] == 'file' and r2['phrase']['source'] == 'file' and q in _phrase_q(r2)
    assert len(r2['data']['segs']) == len(r['data']['segs'])   # 和音は分かれない
    assert r2['phrase']['compare'] == 'auto' and r2['compare'] == 'auto'   # 比べる推定もすぐ返る
    path = harmony.default_path(env['xml'], env['analysis'])
    text = open(path, encoding='utf-8').read()
    assert 'bar\tbeat\tpos\tphrase\n' in text and '# 形式: 2' in text and '元にした句の推定' not in text
    # 句の頭を消す(和音はそのまま)
    st, r3 = _post(c, dict(score='pedb:piece-o-p1', rows=_rows(r2), phrases=[p for p in _phrase_q(r2) if p != 16],
                           source='file', psource='file', base_mtime=r2['file_mtime']))
    assert st == 200 and 16 not in _phrase_q(r3) and _rows(r3) == _rows(r2)
    assert os.path.exists(path + '.bak')


def test_和声と句を別の推定から(make, env):
    stem = os.path.basename(harmony.default_path(env['xml']))
    p = os.path.join(env['analysis'], 'methods', 'lbdm', stem)
    _method_tsv(p, env['xml'], missing='調・和声, 終止')
    text = open(p, encoding='utf-8').read()
    assert '\n9\t1\t32\t{\n' in text
    with open(p, 'w', encoding='utf-8') as f:   # 句の頭を 1 つ動かした手法
        f.write(text.replace('\n9\t1\t32\t{\n', '\n9\t2\t33\t{\n'))
    c = make()
    st, r = c.api('/api/analysis', score='pedb:piece-o-p1', source='auto', psource='method:lbdm', pcompare='auto')
    assert st == 200 and r['source'] == 'auto' and r['phrase']['source'] == 'method:lbdm'
    assert _phrase_q(r) == [0, 16, 33, 48, 84] and r['phrase']['compare_data']['phrases'] == [0, 16, 32, 48, 84]
    assert r['data']['phrases'] == [0, 16, 32, 48, 84]   # 和声の推定の句(画面は句のタブの推定を使う)
    # 調・和声を推定しない手法は和声の元にはできないが、句の元にはできる
    st, e = _post(c, dict(score='pedb:piece-o-p1', rows=_rows(r), phrases=_phrase_q(r), source='method:lbdm', psource='auto'))
    assert st == 400 and '調・和声' in e['error']
    st, r2 = _post(c, dict(score='pedb:piece-o-p1', rows=_rows(r), phrases=_phrase_q(r) + [4], source='auto',
                           psource='method:lbdm'))
    assert st == 200 and _phrase_q(r2) == [0, 4, 16, 33, 48, 84]
    path = harmony.default_path(env['xml'], env['analysis'])
    text = open(path, encoding='utf-8').read()
    assert '# 元にした推定: 自動' in text and '# 元にした句の推定: 手法: lbdm' in text
    # TSV があるときに、ほかの推定を元に句を直すと確かめる(和声は人の修正のまま)
    st, e = _post(c, dict(score='pedb:piece-o-p1', rows=_rows(r2), phrases=[0, 16, 33, 48, 84], source='file',
                          psource='method:lbdm', base_mtime=r2['file_mtime']))
    assert st == 409 and '句の頭を「手法: lbdm」' in e['error'] and '和声は今の TSV のまま' in e['error']
    assert open(path, encoding='utf-8').read() == text
    # 句を推定しない推定は句の表示に選べない(句を推定するものに替わる)
    _method_tsv(os.path.join(env['analysis'], 'methods', 'nophrase', stem), env['xml'], missing='句')
    st, r = c.api('/api/analysis', score='pedb:piece-o-p1', source='method:nophrase', psource='method:nophrase')
    assert r['source'] == 'method:nophrase' and r['phrase']['source'] == 'file'


def test_古い形の人の修正を読んで新しい形で書く(make, env):
    """形式 1(和音の表の phrase の列。句の頭のためだけに分けた行あり)の人の修正を読み、直すと形式 2 で書く(前のものは .bak)"""
    h = harmony.analyze(env['xml'])
    ph = set(h.phrases)
    starts = {s['start'] for s in h.segs}
    rows = ['\t'.join(harmony.COLUMNS)]
    for s in h.segs:
        rows.append('\t'.join([str(s['bar']), f"{s['beat']:g}", '', harmony.key_name(*s['key']), s['roman'], '', s['cadence'],
                               '{' if s['start'] in ph else '', '', '']))
    for t in sorted(ph - starts):   # 形式 1 は句の頭で和音の行を分けていた
        rows.append('\t'.join(['', '', f'{t / h.tpqn:g}', '', '', '', '', '{', '', '']))
    path = harmony.default_path(env['xml'], env['analysis'])
    os.makedirs(os.path.dirname(path), exist_ok=True)
    old = '# 人が直したファイル(形式 1)\n' + '\n'.join(rows) + '\n'
    with open(path, 'w', encoding='utf-8') as f:
        f.write(old)
    c = make()
    st, r = c.api('/api/analysis', score='pedb:piece-o-p1')
    assert r['source'] == 'file' and r['sources'][0]['kind'] == 'edited' and r['phrase']['source'] == 'file'
    assert _phrase_q(r) == [0, 16, 32, 48, 84] and len(r['data']['segs']) == len(h.segs)   # 分けた行はつながる
    rows2 = _rows(r)
    rows2[0]['cadence'] = 'HC'
    st, r2 = _post(c, dict(score='pedb:piece-o-p1', rows=rows2, phrases=_phrase_q(r), source='file', psource='file',
                           base_mtime=r['file_mtime']))
    assert st == 200 and _phrase_q(r2) == _phrase_q(r) and len(r2['data']['segs']) == len(h.segs)
    assert open(path + '.bak', encoding='utf-8').read() == old
    assert 'bar\tbeat\tpos\tphrase\n' in open(path, encoding='utf-8').read()


def test_旋律の線とIDyOMの結果の有無(make, env):
    c = make()
    st, r = c.api('/api/analysis', score='pedb:piece-o-p1')
    assert r['melody'] and all(len(m) == 4 and m[3] for m in r['melody'])   # [位置, 終わり, 音高, [音符ID]]
    assert r['melody'][0][2] == 72   # 1 小節目の頭は旋律の C5
    st, r = c.api('/api/idyom', score='pedb:piece-o-p1')
    assert st == 200 and not r['available'] and r['dir'] == os.path.join(env['analysis'], 'idyom')
    os.makedirs(r['dir'])
    with open(os.path.join(r['dir'], 'piece.melody.tsv'), 'w') as f:
        f.write('x\n')
    st, r = c.api('/api/idyom', score='pedb:piece-o-p1')
    assert r['available'] and [os.path.basename(x) for x in r['files']] == ['piece.melody.tsv']


# ---- 和音の判定の単位(T55)
def _post_units(c, body):
    conn = http.client.HTTPConnection('127.0.0.1', c.port, timeout=30)
    conn.request('POST', '/api/units', body=json.dumps(body), headers={'Content-Type': 'application/json'})
    r = conn.getresponse()
    out = r.status, json.loads(r.read())
    conn.close()
    return out


def test_判定の単位(make, env, tmp_path):
    from test_chord_units import toy_model
    model = str(tmp_path / 'toy.npz')
    toy_model(model)
    c = make(chord_model=model)
    st, r = c.api('/api/analysis', score='pedb:piece-o-p1', source='ha')
    assert st == 200 and r['source'] == 'ha'
    U = r['units']
    assert U['enabled'] and not U['exists'] and [(x['unit'], x['how']) for x in U['spec']] == [('measure', 'prob')]
    n0 = len(r['data']['segs'])
    # 表示が (b') のとき: 指定を書き、判定し直す(分析の TSV は作らない)
    body = dict(score='pedb:piece-o-p1', spec=[dict(mi=0, unit='measure', how='prob'), dict(mi=2, unit='beat', how='prob')],
                base_mtime=None, file_mtime=None, source='ha', psource='auto')
    st, r2 = _post_units(c, body)
    assert st == 200, r2
    assert [(x['bar'], x['unit']) for x in r2['units']['spec']] == [('1', 'measure'), ('3', 'beat')]
    assert r2['units_result']['file'] is False and len(r2['data']['segs']) >= n0
    path = r2['units']['path']
    assert os.path.exists(path) and not os.path.exists(harmony.default_path(env['xml'], env['analysis']))
    # 読み込んだ後に別の所で書かれていれば 409。overwrite で書き、前のものは .bak に
    st, e = _post_units(c, dict(body, spec=[dict(mi=0, unit='half', how='vote')], base_mtime=r2['units']['mtime'] - 10))
    assert st == 409
    st, r3 = _post_units(c, dict(body, spec=[dict(mi=0, unit='half', how='vote')], base_mtime=r2['units']['mtime'] - 10, overwrite=True))
    assert st == 200 and os.path.exists(path + '.bak') and r3['units']['spec'][0]['unit'] == 'half'
    # (b') を元に人が直した TSV: 変えた範囲の自動の和音だけ判定し直し、人の行は残す
    rows = _rows(r3)
    rows[1].update(roman='V7', function='D')
    st, r4 = _post(c, dict(score='pedb:piece-o-p1', rows=rows, phrases=[], source='ha', psource='auto'))
    assert st == 200 and r4['source'] == 'file' and r4['units']['follows'], r4
    q1 = rows[1]['q']
    st, r5 = _post_units(c, dict(score='pedb:piece-o-p1', spec=[dict(mi=0, unit='measure', how='prob')], base_mtime=r4['units']['mtime'],
                                 file_mtime=r4['file_mtime'], source='file', psource='file'))
    assert st == 200, r5
    assert r5['units_result']['file'] and r5['units_result']['kept'] >= 1
    assert any(abs(s['q'] - q1) < 1e-6 and s['roman'] == 'V7' for s in r5['data']['segs'])
    # TSV が別の所で書かれていれば 409
    st, e = _post_units(c, dict(score='pedb:piece-o-p1', spec=[dict(mi=0, unit='beat', how='prob')], base_mtime=r5['units']['mtime'],
                                file_mtime=r5['file_mtime'] - 10, source='file', psource='file'))
    assert st == 409


def test_重みがなければ使えない推定(make, env, tmp_path):
    c = make(chord_model=str(tmp_path / 'nai.npz'))
    st, r = c.api('/api/analysis', score='pedb:piece-o-p1')
    ha = next(s for s in r['sources'] if s['id'] == 'ha')
    assert ha['kind'] == 'error' and '重みがありません' in ha['label']
    assert not r['units']['enabled'] and '重みがありません' in r['units']['model_error']
