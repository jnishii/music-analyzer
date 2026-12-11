"""楽曲分析アプリの手法のタブの「結果を読み込む」(T61)の検査

ha_rule_e(偽の Algorithm E の出力)と外部の手法(偽のラベルの表)を、アプリの API から読み込む。手法名の検査・自作の名前は上書きできない・
パスの誤りは言葉で返る・読むだけ(元のファイルを変えない)・誤りにファイルの中身を含めない・人が直した結果は 409(.bak)・読み込み元の記録・Host の検査"""
import http.client
import json
import os

import pytest

from score_analysis import harmony, methods
from test_analysis_app import env, make  # noqa: F401(fixture)
from test_analysis_app_t44 import post, wait
from test_harmony import ENDS, PIECE, _xml

SECRET = 'ひみつの内容-12345'


def _labels(path, keys=None, header='bar\tbeat\tkey\troman\n', delim='\t'):
    """偽のラベルの表: 小節ごとに C か G の調の I 度"""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    rows = [f'{b}\t1\t{"C" if b < 12 else "G"}\tI' for b in range(1, len(PIECE) + 1)]
    with open(path, 'w', encoding='utf-8') as f:
        f.write(header + '\n'.join(r.replace('\t', delim) for r in rows) + '\n')
    return path


def _algorithm_e(path, chords=('C', 'F', 'G')):
    """偽の Algorithm E の出力: 最後のパートの歌詞に和音名(1 小節 1 つ。divisions 1、全音符)"""
    notes = ''.join(
        f'<measure number="{k}">' + ('<attributes><divisions>1</divisions></attributes>' if k == 1 else '')
        + f'<note><pitch><step>C</step><octave>4</octave></pitch><duration>4</duration><lyric><text>{chords[(k - 1) % len(chords)]}</text></lyric></note></measure>'
        for k in range(1, len(PIECE) + 1))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(f'<?xml version="1.0"?><score-partwise><part id="P1">{notes}</part></score-partwise>')
    return path


def _imp(cl, **body):
    body.setdefault('score', 'pedb:piece-o-p1')
    return post(cl, '/api/methods/import', body)


def _tsv(env, name):
    return os.path.join(env['analysis'], 'methods', name, 'piece.harmony.tsv')


def test_ラベルの表を読み込む(make, env, tmp_path):
    cl = make()
    src = _labels(str(tmp_path / 'ext' / 'piece.tsv'))
    before = open(src, 'rb').read()
    st, job = _imp(cl, method='my_ext', result=src, scope='score')
    assert st == 200
    j = wait(cl, job)
    assert j['state'] == 'done' and j['result']['written'] == 1 and '読み込む' in j['label']
    assert os.path.isfile(_tsv(env, 'my_ext')) and open(src, 'rb').read() == before   # 読むだけ
    head = methods.header(_tsv(env, 'my_ext'))
    assert head['読み込み元'] == src and head['読み込み日時']
    assert not harmony.is_edited(_tsv(env, 'my_ext'))   # 頭の記録を足しても自動の出力のまま
    st, r = cl.api('/api/methods', score='pedb:piece-o-p1')
    row = next(m for m in r['methods'] if m['name'] == 'my_ext')
    assert (row['have'], row['current'], row['source'], row['family'], row['importable']) == (1, 'auto', src, '外部', True)
    assert row['loaded'] and row['estimates'] == ['調・和声']
    # CSV もフォルダの中の <楽譜名>.csv も読める。全楽譜でも
    d = tmp_path / 'folder'
    _labels(str(d / 'piece.csv'), delim=',', header='bar,beat,key,roman\n')
    j = wait(cl, _imp(cl, method='my_ext', result=str(d), scope='all')[1])
    assert j['state'] == 'done' and j['result']['written'] == 1 and methods.header(_tsv(env, 'my_ext'))['読み込み元'] == str(d)


def test_ha_rule_e_を読み込む(make, env, tmp_path):
    cl = make()
    d = tmp_path / 'algE'
    _algorithm_e(str(d / 'piece_out.xml'))
    st, job = _imp(cl, method='ha_rule_e-half', result=str(d))
    assert st == 200
    j = wait(cl, job)
    assert j['state'] == 'done' and j['result']['written'] == 1, j
    assert os.path.isfile(_tsv(env, 'ha_rule_e-half'))
    st, r = cl.api('/api/methods')
    names = [m['name'] for m in r['methods']]
    row = next(m for m in r['methods'] if m['name'] == 'ha_rule_e-half')
    assert row['source'] == str(d) and row['family'] == '(a) harmonic_analysis'
    assert 'ha_rule_e' in names
    # 単位の変種の誤りは言葉で返る
    st, r = _imp(cl, method='ha_rule_e-bogus', result=str(d))
    assert st == 400 and 'bogus' in r['error']
    # 1 つの xml のファイルでもよい
    one = _algorithm_e(str(tmp_path / 'one' / 'x.xml'))
    j = wait(cl, _imp(cl, method='ha_rule_e', result=one)[1])
    assert j['state'] == 'done' and j['result']['written'] == 1


@pytest.mark.parametrize('name', ['', '../x', 'a/b', '.hidden', 'a b', '..', 'x' * 65, '日本語', 'a\\b', 'a\x00b'])
def test_手法名は安全な文字だけ(make, env, tmp_path, name):
    cl = make()
    src = _labels(str(tmp_path / 'piece.tsv'))
    st, r = _imp(cl, method=name, result=src)
    assert st == 400 and '手法の名前' in r['error']
    assert not os.path.exists(os.path.join(env['analysis'], 'methods'))


def test_自作の手法の名前は上書きできない(make, env, tmp_path):
    cl = make()
    src = _labels(str(tmp_path / 'piece.tsv'))
    for name in ['auto', 'lbdm', 'ha_direct', 'ha_direct-half', 'music21', 'Auto', 'LBDM', 'HA_DIRECT', 'HA_RULE_E', 'auto-phrase-cadence']:
        st, r = _imp(cl, method=name, result=src)
        assert st == 400 and '自作' in r['error'], name
    assert not os.path.exists(os.path.join(env['analysis'], 'methods'))
    # 名前の型・結果の形の誤り
    assert _imp(cl, method=['x'], result=src)[0] == 400
    st, r = _imp(cl, method='ok', result=src, format='nothing')
    assert st == 400 and '形' in r['error']


def test_パスの誤りは言葉で返す(make, env, tmp_path):
    cl = make()
    st, r = _imp(cl, method='ext', result=str(tmp_path / 'ない.tsv'))
    assert st == 400 and 'ありません' in r['error']
    st, r = _imp(cl, method='ext', result='')
    assert st == 400 and 'パス' in r['error']
    st, r = _imp(cl, method='ext', result='relative/x.tsv')
    assert st == 400 and '絶対パス' in r['error']
    st, r = _imp(cl, method='ext', result=123)
    assert st == 400
    bad = tmp_path / 'x.bin'
    bad.write_bytes(b'abc')
    st, r = _imp(cl, method='ext', result=str(bad))
    assert st == 400 and '拡張子' in r['error']
    empty = tmp_path / 'emptydir'
    empty.mkdir()
    st, r = _imp(cl, method='ext', result=str(empty), scope='score')   # この楽譜の結果がフォルダにない
    assert st == 400 and '見つかりません' not in r['error'] and 'ありません' in r['error']
    st, r = _imp(cl, method='ext', result=str(tmp_path / 'x.tsv'), scope='nothing')
    assert st == 400
    assert not os.path.exists(os.path.join(env['analysis'], 'methods'))


def test_読めない形は理由を返し中身を返さない(make, env, tmp_path):
    cl = make()
    # 列がない
    p = tmp_path / 'a.tsv'
    p.write_text(f'bar\tbeat\tx\n1\t1\t{SECRET}\n', encoding='utf-8')
    j = wait(cl, _imp(cl, method='ext', result=str(p))[1])
    assert j['state'] == 'error' and 'ext' in j['message'] and SECRET not in json.dumps(j, ensure_ascii=False)
    assert not os.path.exists(_tsv(env, 'ext'))
    # 調が読めない(行の中身は 120 字までの検査の言葉だけ)・空のファイル・文字コード・XML でないもの
    cases = [(f'bar\tbeat\tkey\troman\n1\t1\t{SECRET}\tI\n', 'tsv'), ('', 'tsv'), ('', 'csv')]
    for text, ext in cases:
        q = tmp_path / ('b.' + ext)
        q.write_text(text, encoding='utf-8')
        j = wait(cl, _imp(cl, method='ext', result=str(q))[1])
        assert j['state'] == 'error', text
        assert len(json.dumps(j, ensure_ascii=False)) < 1500
    q = tmp_path / 'c.tsv'
    q.write_bytes(b'\xff\xfe\x00bar\t\x80\n')
    j = wait(cl, _imp(cl, method='ext', result=str(q))[1])
    assert j['state'] == 'error' and '文字' in j['message']
    x = tmp_path / 'd.xml'
    x.write_text(f'<a>{SECRET}', encoding='utf-8')
    j = wait(cl, _imp(cl, method='ha_rule_e', result=str(x))[1])
    assert j['state'] == 'error' and SECRET not in json.dumps(j, ensure_ascii=False) and 'XML' in j['message']
    assert not os.path.exists(os.path.join(env['analysis'], 'methods', 'ha_rule_e'))


def test_人が直した結果は確かめる(make, env, tmp_path):
    cl = make()
    src = _labels(str(tmp_path / 'piece.tsv'))
    wait(cl, _imp(cl, method='ext', result=src)[1])
    path = _tsv(env, 'ext')
    assert not harmony.is_edited(path)
    wait(cl, _imp(cl, method='ext', result=src)[1])   # 自動の出力のままなら書き直す
    with open(path, 'a') as f:
        f.write('y\n')
    assert harmony.is_edited(path)
    st, r = _imp(cl, method='ext', result=src)
    assert st == 409 and r['edited'] == [path] and r['kind'] == 'import'
    j = wait(cl, _imp(cl, method='ext', result=src, skip_edited=True)[1])
    assert j['state'] == 'done' and j['result']['written'] == 0 and j['result']['edited'] == 1
    assert open(path).read().endswith('y\n') and not os.path.exists(path + '.bak')
    j = wait(cl, _imp(cl, method='ext', result=src, overwrite=True)[1])
    assert j['result']['written'] == 1 and open(path + '.bak').read().endswith('y\n') and not harmony.is_edited(path)


def test_処理は1度に1つ(make, env, tmp_path):
    import threading
    cl = make()
    src = _labels(str(tmp_path / 'piece.tsv'))
    st, job = _imp(cl, method='ext', result=src)
    assert st == 200
    wait(cl, job)
    # 動いている処理があれば断る: 動かないまま残る処理を作って確かめる
    from score_analysis.app import server
    gate = threading.Event()
    app = server.App(data=env['data'], dir=env['dir'], analysis_dir=env['analysis'], expert_dir=env['analysis'], chord_model=False)
    app.start_job('x', '待つ', lambda job: gate.wait(5))
    with pytest.raises(ValueError, match='ほかの処理'):
        app.methods_import(dict(method='ext', result=src, scope='score', score='pedb:piece-o-p1'))
    gate.set()


def test_作る_の対象でない手法は読み込みを案内する(make, env):
    cl = make()
    st, r = post(cl, '/api/methods/run', dict(score='pedb:piece-o-p1', method='my_ext'))
    assert st == 400 and '読み込' in r['error'] and '--result' in r['error']
    st, r = post(cl, '/api/methods/run', dict(score='pedb:piece-o-p1', method='ha_rule_e'))
    assert st == 400 and '読み込' in r['error']


def test_Host_の検査(make, env, tmp_path):
    cl = make()
    src = _labels(str(tmp_path / 'piece.tsv'))
    c = http.client.HTTPConnection('127.0.0.1', cl.port, timeout=10)
    body = json.dumps(dict(method='ext', result=src, scope='score', score='pedb:piece-o-p1')).encode()
    c.request('POST', '/api/methods/import', body=body, headers={'Content-Type': 'application/json', 'Host': 'evil.example.com'})
    r = c.getresponse()
    r.read()
    assert r.status == 403
    c.close()
    assert not os.path.exists(os.path.join(env['analysis'], 'methods'))   # 何も書かれない


def test_読み込んだ結果を消せる(make, env, tmp_path):
    cl = make()
    src = _labels(str(tmp_path / 'piece.tsv'))
    wait(cl, _imp(cl, method='ext', result=src)[1])
    st, r = post(cl, '/api/methods/delete', dict(score='pedb:piece-o-p1', method='ext'))
    assert st == 200 and r['deleted'] == 1 and not os.path.exists(_tsv(env, 'ext')) and os.path.exists(src)


def test_コマンドの読み込みも読み込み元を残す(tmp_path):
    (tmp_path / 'p1').mkdir()
    xml = _xml(str(tmp_path / 'p1' / 'piece.xml'), PIECE, ENDS)
    src = _labels(str(tmp_path / 'e' / 'piece.tsv'))
    out = str(tmp_path / 'o')
    c = methods.run('ext', [xml], out, result=src)
    assert (c['written'], c['failed']) == (1, 0)
    assert methods.header(methods.method_path('ext', xml, out))['読み込み元'] == src
    methods.run('auto', [xml], out)
    assert '読み込み元' not in methods.header(methods.method_path('auto', xml, out))
