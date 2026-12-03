"""採譜 GUI の楽譜分析の帯(T36、piano_transcribe/annotator/analysis.py と server.py の /analysis)の検査

合成の楽譜(test_harmony.py と同じ)で: 選べる推定の一覧、修正が人の TSV に残り読み直しても残ること、
自動の再分析で上書きされないこと、別の画面との衝突、ほかの手法の TSV と比べる推定、note_table の場所への書き出し"""
import os
import shutil

import pytest

from music_io import analysis_tsv, musicxml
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
    return annotator_server


def test_推定の一覧と自動分析(srv, proj):
    st, r = _get(srv)
    assert st == 200 and r['available']
    assert [s['id'] for s in r['sources']] == ['auto'] and r['source'] == 'auto'
    assert len(r['measures']) == len(PIECE) and r['onsets'][0][0] == 0
    assert _seg(r['data'], 3)['roman'] == 'V7' and _seg(r['data'], 4)['cadence'] == 'PAC'
    assert [s['q'] for s in r['data']['segs'] if s['phrase']] == r['data']['phrases'] == [0, 16, 32, 48, 84]


def test_楽譜がなければ使えない(annotator_server):  # noqa: F811
    make_project(annotator_server.root, 'demo')
    st, r = annotator_server.json('GET', '/api/projects/demo/analysis')
    assert st == 200 and not r['available']


def test_修正が残り自動では上書きされない(srv, proj):
    d, out = proj
    _, r = _get(srv)
    rows = [dict(s) for s in r['data']['segs']]
    for s in rows:
        if s['bar'] == '3':
            s.update(roman='V', function='')
        if s['bar'] == '8':
            s['cadence'] = ''
        if s['bar'] == '9' and s['beat'] == 1:
            s['phrase'] = False
    rows.append(dict(q=40, key='', roman='', function='', cadence='', phrase=True))   # 11 小節目の頭に句の頭だけ
    st, w = srv.json('POST', '/api/projects/demo/analysis',
                     dict(rows=rows, base_label='自動(自作の規則、harmony.py)', base_mtime=r['edited_mtime']))
    assert st == 200, w
    path = os.path.join(d, 'harmony.tsv')
    assert w['source'] == 'edited' and os.path.exists(path) and harmony.is_edited(path)
    text = open(path, encoding='utf-8').read()
    assert '元にした推定: 自動' in text and 'score-sha1:' in text and '# auto-sha1:' not in text

    # 読み直しても残る(人の修正が最初に出る)
    st, r2 = _get(srv)
    assert [s['id'] for s in r2['sources']] == ['edited', 'auto'] and r2['source'] == 'edited'
    e = r2['data']
    assert _seg(e, 3)['roman'] == 'V' and _seg(e, 3)['function'] == 'D'
    assert _seg(e, 8)['cadence'] == '' and _seg(e, 4)['cadence'] == 'PAC'
    assert e['phrases'] == [0, 16, 40, 48, 84] and e['source'] == 'edited'
    assert _seg(e, 11)['roman'] == 'V7'   # 句の頭だけの行は前の和音を引き継ぐ
    # TSV を直接読んでも同じ(note_table と同じ読み方)
    tpqn, _, _, measures = musicxml.read(os.path.join(d, 'score.xml'))
    h = harmony.read(path, tpqn, measures)
    assert h.source == 'edited' and (28.0, 'HC') not in h.cadences()

    # 自動の再分析(harmony.write)では上書きされない
    from music_io import files
    with pytest.raises(files.FileExists):
        harmony.write(harmony.analyze(os.path.join(d, 'score.xml')), path)
    assert _get(srv)[1]['source'] == 'edited'

    # 読み込んだ後に別の画面で書かれていれば 409。overwrite なら書けて、前のものは .bak
    st, c = srv.json('POST', '/api/projects/demo/analysis', dict(rows=rows, base_mtime=r2['edited_mtime'] - 10))
    assert st == 409
    st, c = srv.json('POST', '/api/projects/demo/analysis', dict(rows=rows, base_mtime=None, overwrite=True))
    assert st == 200 and os.path.exists(path + '.bak')

    # 読めない値は 400(ファイルは変わらない)
    before = open(path, encoding='utf-8').read()
    bad = [dict(rows[0], key='H')] + rows[1:]
    st, c = srv.json('POST', '/api/projects/demo/analysis', dict(rows=bad, base_mtime=c['edited_mtime']))
    assert st == 400 and '調' in c['error'] and open(path, encoding='utf-8').read() == before


def test_楽譜を差し替えると前の修正は出さない(srv, proj):
    d, _ = proj
    _, r = _get(srv)
    srv.json('POST', '/api/projects/demo/analysis', dict(rows=r['data']['segs'], base_mtime=None))
    assert _get(srv)[1]['source'] == 'edited'
    piece = list(PIECE)
    piece[0] = (piece[0][0], [64, 67, 76])
    _xml(os.path.join(d, 'score.xml'), piece, ENDS)
    _, r2 = _get(srv)
    assert [s['id'] for s in r2['sources']] == ['auto']
    st, w = srv.json('POST', '/api/projects/demo/analysis', dict(rows=r2['data']['segs'], base_mtime=None))
    assert st == 200 and os.path.exists(os.path.join(d, 'harmony.tsv.bak'))


def test_ほかの手法と比べる(srv, proj):
    d, out = proj
    xml = os.path.join(d, 'score.xml')
    h = harmony.analyze(xml)
    # 分析の TSV(note_table が使う)は、T31 の古い形(phrase の列なし)でも読める
    harmony.write(h, os.path.join(out, 'piece.harmony.tsv'))
    lines = open(os.path.join(out, 'piece.harmony.tsv'), encoding='utf-8').read().splitlines()
    body = [x for x in lines if not x.startswith('#')]
    col = body[0].split('\t').index('phrase')
    old = '\n'.join('\t'.join(c for i, c in enumerate(x.split('\t')) if i != col) for x in body) + '\n'
    with open(os.path.join(out, 'piece.harmony.tsv'), 'w', encoding='utf-8') as f:
        f.write(old)
    # ほかの手法: 3 小節目を IV に
    os.makedirs(os.path.join(out, 'methods', 'other'))
    text = harmony.to_text(h).replace('\n3\t1\t8\tC\tV7\tD', '\n3\t1\t8\tC\tIV\tS')
    with open(os.path.join(out, 'methods', 'other', 'piece.harmony.tsv'), 'w', encoding='utf-8') as f:
        f.write(text)
    st, r = _get(srv, '?source=method:other&compare=auto')
    assert st == 200, r
    assert [s['id'] for s in r['sources']] == ['shared', 'auto', 'method:other']
    assert r['source'] == 'method:other' and r['compare'] == 'auto'
    assert _seg(r['data'], 3)['roman'] == 'IV' and _seg(r['compare_data'], 3)['roman'] == 'V7'
    st, r = _get(srv, '?source=shared')
    assert r['data']['phrase_source'] == 'auto' and r['data']['phrases'] == [0, 16, 32, 48, 84]


def test_note_table_の場所へ書き出す(srv, proj):
    d, out = proj
    st, r = srv.json('POST', '/api/projects/demo/analysis_export', {})
    assert st == 400   # 人の修正がまだない
    _, r = _get(srv)
    rows = [dict(s, roman='V') if s['bar'] == '3' else s for s in r['data']['segs']]
    srv.json('POST', '/api/projects/demo/analysis', dict(rows=rows, base_mtime=None))
    st, w = srv.json('POST', '/api/projects/demo/analysis_export', {})
    target = os.path.join(out, 'piece.harmony.tsv')
    assert st == 200 and w['path'] == target and harmony.is_edited(target)
    st, w = srv.json('POST', '/api/projects/demo/analysis_export', {})
    assert st == 409 and w['exists']['path'] == target and w['suggestion'] is None
    st, w = srv.json('POST', '/api/projects/demo/analysis_export', {'overwrite': True})
    assert st == 200 and os.path.exists(target + '.bak')
    # note_table と同じ読み方(楽譜のファイル名で探す)で人の修正が使われる
    xml = shutil.copy(os.path.join(d, 'score.xml'), os.path.join(str(out), '..', 'piece.xml'))
    e = harmony.load_or_analyze(xml, out_dir=out)
    assert e.source == 'edited' and e.at(8)['roman'] == 'V'
    assert analysis.shared_path(d, out) == target
