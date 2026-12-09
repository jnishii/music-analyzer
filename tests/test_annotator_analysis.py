"""採譜 GUI の楽譜分析の帯(T36、T40 で読むだけ。piano_transcribe/annotator/analysis.py と server.py の /analysis)の検査

合成の楽譜(test_harmony.py と同じ)で: 楽譜ごとの TSV と手法の TSV を読んで選べること、TSV がなければ推定を走らせずに案内だけを出すこと、
プロジェクトの harmony.tsv(T36)を楽譜ごとの分析に移せること(既にあれば確認・.bak、楽譜が違えば移さない)"""
import ast
import inspect
import os

import pytest

from music_io import analysis_tsv
from piano_transcribe.annotator import analysis
from score_analysis import harmony
from test_annotator_server import annotator_server, make_project  # noqa: F401 (fixture)
from test_harmony import ENDS, PIECE, _xml


@pytest.fixture
def proj(annotator_server, tmp_path):  # noqa: F811
    d = make_project(annotator_server.root, 'demo')
    _xml(os.path.join(d, 'score.xml'), PIECE, ENDS)
    with open(os.path.join(d, 'score.xml.name'), 'w', encoding='utf-8') as f:
        f.write('piece.xml')
    return d, str(tmp_path / 'analysis_out')


def _get(srv, q=''):
    return srv.json('GET', '/api/projects/demo/analysis' + q)


def _seg(data, bar, beat=1):
    return next(s for s in data['segs'] if s['bar'] == str(bar) and abs(s['beat'] - beat) < 1e-6)


@pytest.fixture
def srv(annotator_server, proj, monkeypatch):  # noqa: F811
    monkeypatch.setattr(analysis_tsv, 'DEFAULT_DIR', proj[1])   # 分析の置き場所を検査の中に
    monkeypatch.setattr(analysis, 'app_running', lambda port=8767: False)
    return annotator_server


def _write_auto(proj):
    """楽曲分析アプリが書いた形の、楽譜ごとの TSV(自動の出力)"""
    d, out = proj
    harmony.write(harmony.analyze(os.path.join(d, 'score.xml')), os.path.join(out, 'piece.harmony.tsv'))
    return os.path.join(out, 'piece.harmony.tsv')


def test_分析がなければ案内だけ(srv, proj):
    st, r = _get(srv)
    assert st == 200 and r['available'] and r['sources'] == [] and r['data'] is None
    assert r['legacy'] is None and r['app'] == dict(port=8767, running=False)
    assert len(r['measures']) == len(PIECE) and r['onsets'][0][0] == 0
    assert not os.path.exists(proj[1])   # 自動推定を走らせて書くことはしない


def test_楽譜がなければ使えない(annotator_server):  # noqa: F811
    make_project(annotator_server.root, 'demo')
    st, r = annotator_server.json('GET', '/api/projects/demo/analysis')
    assert st == 200 and not r['available']


def test_楽譜ごとのTSVを読む(srv, proj):
    _write_auto(proj)
    st, r = _get(srv)
    assert [s['id'] for s in r['sources']] == ['shared'] and r['source'] == 'shared'
    assert r['sources'][0]['kind'] == 'auto'
    assert _seg(r['data'], 3)['roman'] == 'V7' and _seg(r['data'], 4)['cadence'] == 'PAC'
    assert r['data']['phrases'] == [0, 16, 32, 48, 84]
    # 句の頭は和音と別に持つ(T56): 句の頭で和音を分けない
    assert len(r['data']['segs']) == len(harmony.analyze(os.path.join(proj[0], 'score.xml')).segs)
    assert {s['q'] for s in r['data']['segs'] if s['phrase']} <= set(r['data']['phrases'])


def test_ほかの手法と比べる(srv, proj):
    d, out = proj
    sp = _write_auto(proj)
    # 古い形(phrase の列も句の頭の表もない)でも読める(句は出さない)
    lines = open(sp, encoding='utf-8').read().splitlines()
    body = [x for x in lines if not x.startswith('#')]
    k = next(i for i, x in enumerate(body) if 'key' in x.split('\t'))
    old = '\n'.join(body[k:]) + '\n'
    with open(sp, 'w', encoding='utf-8') as f:
        f.write(old)
    os.makedirs(os.path.join(out, 'methods', 'other'))
    h = harmony.analyze(os.path.join(d, 'score.xml'))
    text = harmony.to_text(h).replace('\n3\t1\t8\tC\tV7\tD', '\n3\t1\t8\tC\tIV\tS')
    with open(os.path.join(out, 'methods', 'other', 'piece.harmony.tsv'), 'w', encoding='utf-8') as f:
        f.write(text)
    st, r = _get(srv, '?source=method:other&compare=shared')
    assert st == 200, r
    assert [s['id'] for s in r['sources']] == ['shared', 'method:other']
    assert r['source'] == 'method:other' and r['compare'] == 'shared'
    assert _seg(r['data'], 3)['roman'] == 'IV' and _seg(r['compare_data'], 3)['roman'] == 'V7'
    assert r['compare_data']['phrases'] == [] and r['compare_data']['phrase_source'] is None


def _legacy(d):
    """T36 の頃のプロジェクトの harmony.tsv(人が直したファイル)を置く"""
    xml = os.path.join(d, 'score.xml')
    text = analysis_tsv.to_text(harmony.analyze(xml), edited=True,
                                notes=['楽譜: piece.xml', f'score-sha1: {analysis._sha1_file(xml)}'])
    path = os.path.join(d, 'harmony.tsv')
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)
    return path, text


def test_プロジェクトのharmony_tsvを楽譜ごとの分析に移す(srv, proj):
    d, out = proj
    lp, text = _legacy(d)
    st, r = _get(srv)
    assert r['legacy']['ok'] and not r['legacy']['shared_exists'] and not r['legacy']['same'] and r['sources'] == []
    target = os.path.join(out, 'piece.harmony.tsv')
    st, w = srv.json('POST', '/api/projects/demo/analysis_migrate', {})
    assert st == 200 and w['path'] == target and open(target, encoding='utf-8').read() == text
    assert open(lp, encoding='utf-8').read() == text   # プロジェクトの側は残る
    st, r = _get(srv)
    assert r['legacy']['same'] and r['sources'][0]['kind'] == 'edited'
    # すでにあれば 409。overwrite なら置き換え、前のものは .bak
    with open(target, 'w', encoding='utf-8') as f:
        f.write('# 別の内容\n')
    st, w = srv.json('POST', '/api/projects/demo/analysis_migrate', {})
    assert st == 409 and w['exists']['path'] == target
    assert open(target, encoding='utf-8').read() == '# 別の内容\n'
    st, w = srv.json('POST', '/api/projects/demo/analysis_migrate', {'overwrite': True})
    assert st == 200 and open(target + '.bak', encoding='utf-8').read() == '# 別の内容\n'
    assert analysis_tsv.is_edited(target) and analysis.shared_path(d, out) == target


def test_楽譜を差し替えたら移せない(srv, proj):
    d, out = proj
    _legacy(d)
    piece = list(PIECE)
    piece[0] = (piece[0][0], [64, 67, 76])
    _xml(os.path.join(d, 'score.xml'), piece, ENDS)
    st, r = _get(srv)
    assert not r['legacy']['ok']
    st, w = srv.json('POST', '/api/projects/demo/analysis_migrate', {})
    assert st == 400 and not os.path.exists(os.path.join(out, 'piece.harmony.tsv'))


def test_帯は楽譜分析に依存しない():
    tree = ast.parse(inspect.getsource(analysis))
    names = {n.module.split('.')[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    assert 'score_analysis' not in names
