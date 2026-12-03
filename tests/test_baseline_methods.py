"""物差しの手法(scripts/score/baseline_methods.py、T37)の検査: LBDM の式の小さな例、music21 の変換"""
import importlib.util
import os
import sys

import numpy as np
import pytest

from test_harmony import ENDS, PIECE, _xml

HERE = os.path.dirname(__file__)
SCORE = os.path.join(HERE, '..', 'scripts', 'score')


def _load(name):
    sys.path.insert(0, SCORE)
    spec = importlib.util.spec_from_file_location(name, os.path.join(SCORE, name + '.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope='module')
def bm():
    return _load('baseline_methods')


def test_lbdm_profile_formula(bm):
    """s_i = x_i (r_{i-1,i} + r_{i,i+1})、r = |a - b| / (a + b)。両端の外の r は 0"""
    # x = 2 2 8 2: r = 0, 0.6, 0.6 -> s = 2(0+0), 2(0+0.6), 8(0.6+0.6), 2(0.6+0)
    assert np.allclose(bm.lbdm_profile([2, 2, 8, 2]), [0, 1.2, 9.6, 1.2])
    # 0 と 0 の変化は 0(割り算をしない)。0 と 3 は 1
    assert np.allclose(bm.lbdm_profile([0, 0, 3]), [0, 0, 3])
    assert bm._change(0, 0) == 0 and bm._change(1, 3) == 0.5


def test_lbdm_strength_weights(bm):
    """音高・IOI・休みの列をそれぞれ最大値で割り、0.25・0.5・0.25 で足す。強さは間隔の後の音に付く"""
    # 四分音符 3 つ、二分音符(休みなし)、四分音符 2 つ。音高は同じ(音高の列は 0)
    on = [0, 1, 2, 3, 5, 6]
    mel = [(t, t + (2 if t == 3 else 1), 60, False) for t in on]
    S = bm.lbdm_strength(mel)
    ioi = bm.lbdm_profile([1, 1, 1, 2, 1])
    assert np.allclose(S, np.concatenate([[0], 0.5 * ioi / ioi.max()]))
    assert int(np.argmax(S)) == 4   # 長い音の後の音の前が最も強い
    # 休みだけが違う: 2 つ目の音のあとに休み
    mel = [(0, 1, 60, False), (1, 1.5, 60, False), (2, 3, 60, False), (3, 4, 60, False)]
    S = bm.lbdm_strength(mel)
    assert int(np.argmax(S)) == 2 and S[2] == pytest.approx(0.25)


def test_simple_picker_and_thin(bm):
    S = np.array([0, 0.1, 0.2, 1.0, 0.1, 0.1, 0.1, 0.9, 0.1])
    assert bm.simple_picker(S, 0.5) == [3, 7]
    assert bm.simple_picker(S, 20) == [] and bm.simple_picker(S, 5) == [3]   # 7 は前の値のばらつきが大きいので k が大きいと落ちる
    assert bm.simple_picker(np.array([0, 0.5, 0.5, 0.2]), 0) == [1]   # 平らな山は前の方(S_n >= S_{n+1})
    assert bm._thin([(0, 1.0), (3, 2.0), (10, 0.5)], 4) == [(3, 2.0), (10, 0.5)]


def test_lbdm_rows_on_piece(bm, tmp_path):
    """合成の楽譜(句の終わりの小節は全音符にフェルマータ、ほかは八分音符): 句の頭は句の終わりの次の小節の頭"""
    xml = _xml(str(tmp_path / 'piece.xml'), PIECE, ENDS)
    rows = bm.lbdm_rows(xml, dict(bm.LBDM_P, min_gap=0))
    starts = [float(r['offset']) / 4 + 1 for r in rows]
    assert starts[0] == 1 and all(r['phrase'] == '{' for r in rows)
    assert {5, 9, 13, 22} <= set(starts)


def test_music21_roman_conversion(bm):
    """music21 の romanNumeralFromChord の結果を、このリポジトリの書き方にそろえる"""
    from music21 import chord, key, roman

    def rn(pitches, k):
        ch = chord.Chord(pitches)
        return bm._to_roman(roman.romanNumeralFromChord(ch, key.Key(k)), ch, key.Key(k))
    assert rn(['G3', 'B3', 'D4', 'F4'], 'C') == 'V7'
    assert rn(['E3', 'G3', 'C4'], 'C') == 'I6'
    assert rn(['G#3', 'B3', 'D4'], 'a') == 'viio'          # 短調の導音の和音は vii
    assert rn(['G3', 'B3', 'D4'], 'a') == 'VII'            # 下主音の和音は VII(music21 は bVII と書くことがある)
    assert rn(['F3', 'A-3', 'C4'], 'c') == 'iv'
    assert rn(['D3', 'F#3', 'A3', 'C4'], 'C') == 'V7/V'
    assert rn(['B2', 'D3', 'F3', 'A-3'], 'C') == 'viio7'


def test_music21_rows_on_piece(bm, tmp_path):
    """合成の楽譜で、調と拍ごとのローマ数字が出る(全音符の和音なので、既定と簡単な工夫は同じ)"""
    pytest.importorskip('music21')
    xml = _xml(str(tmp_path / 'piece.xml'), PIECE)
    for simple in (False, True):
        rows = bm.music21_rows(xml, simple)
        by_bar = {float(r['offset']) / 4 + 1: r for r in rows if float(r['offset']) % 4 == 0}
        assert by_bar[1]['key'] == 'C major' and by_bar[1]['roman'] == 'I'
        # floatingKey は 1 小節の和音でも調を変えることがある(F の和音だけの小節を F major と読む)。根音が F であればよい
        assert (by_bar[2]['key'], by_bar[2]['roman']) in (('C major', 'IV'), ('F major', 'I'))
        assert (by_bar[3]['key'], by_bar[3]['roman']) == ('C major', 'V7')
        assert len(rows) == 4 * len(PIECE)   # 4/4 の拍ごと


def test_missing_parts_are_dash(bm, tmp_path):
    """句だけ・調と和声だけの手法は、推定しないものを TSV の頭に書き、比較の表では「-」にする"""
    from test_compare_methods import _dcml
    mt, cm = _load('method_tsv'), _load('compare_methods')
    xml = _xml(str(tmp_path / 'piece.xml'), PIECE, ENDS)
    dcml = _dcml(str(tmp_path / 'piece.harmonies.tsv'))
    only_phrase = [dict(offset=str((b - 1) * 4), phrase='{') for b in (1, 5, 9, 13, 22)]
    only_key = [dict(offset='0', key='C', roman='I')]
    for rows, name in ((only_phrase, 'ph'), (only_key, 'key')):
        out = mt.method_path(name, xml, str(tmp_path / 'methods'))
        mt.write(mt.rows_to_harmony(rows, xml), out, name, '検査')
        r = cm.evaluate_file(out, xml, dcml, None)
        line = cm.row(name, 'piece', r)
        assert r['cad'] is None and line[5:8] == ['-'] * 3
        if name == 'ph':
            assert line[2:5] == ['-'] * 3 and r['ph'] == dict(gold=4, pred=4, hits=4)
        else:
            assert line[2] == '60.9%' and line[8] == '-'   # 13〜21 小節は G 長調
