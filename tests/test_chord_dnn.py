"""(b') の和音名の DNN(score_analysis/chord_dnn.py、T53)の検査: numpy の順伝播、切り口と単位の作り方、和音名の変換、
method_tsv.py の ha_direct・ha_rule_e の取り込み。学習した重み(models/ha_direct_bcmcl.npz)があれば scikit-learn の predict と同じかも見る"""
import importlib.util
import os

import numpy as np
import pytest

from score_analysis import chord_dnn

HERE = os.path.dirname(__file__)
TPQN = 4


def _measures(n, beats=4, beat_type=4):
    ln = TPQN * 4 * beats // beat_type
    return [dict(number=str(i + 1), start=i * ln, length=ln, beats=beats, beat_type=beat_type, fifths=0) for i in range(n)]


def _note(t, d, p):
    return dict(stime=t, dur_ticks=d, pitch=p, kind='chord')


def test_forward_matches_manual():
    """ReLU の隠れ層と softmax の出力(MLPClassifier と同じ計算)"""
    rng = np.random.default_rng(0)
    W = [rng.normal(size=(5, 4)), rng.normal(size=(4, 3))]
    b = [rng.normal(size=4), rng.normal(size=3)]
    m = chord_dnn.Model(W, b, ['a', 'b', 'c'])
    X = rng.normal(size=(6, 5))
    h = np.maximum(X @ W[0] + b[0], 0)
    o = h @ W[1] + b[1]
    p = np.exp(o - o.max(1, keepdims=True))
    p /= p.sum(1, keepdims=True)
    assert np.allclose(m.proba(X), p)
    assert m.predict(X) == [['a', 'b', 'c'][i] for i in p.argmax(1)]


def test_load_npz(tmp_path):
    rng = np.random.default_rng(1)
    path = tmp_path / 'm.npz'
    np.savez(path, n_layers=np.int64(2), W0=rng.normal(size=(3, 2)), b0=np.zeros(2), W1=rng.normal(size=(2, 2)), b1=np.zeros(2),
             classes=np.array(['none', '0:']), meta=np.array('{"unit": "slice"}'))
    m = chord_dnn.Model.load(str(path))
    assert m.classes == ['none', '0:'] and m.meta['unit'] == 'slice'


def test_slices_split_at_onsets_and_releases():
    # 1 小節目: C4 全音符、2 拍目から E4 2 分音符、4 拍目から G3 四分音符
    notes = [_note(0, 16, 60), _note(4, 8, 64), _note(12, 4, 55)]
    sl = chord_dnn.score_slices(TPQN, notes, _measures(1))
    assert [(s['start'], s['end']) for s in sl] == [(0, 4), (4, 12), (12, 16)]
    assert sl[0]['down'] and not sl[0]['onbeat']
    assert sl[1]['abs'][0] and sl[1]['abs'][4] and sl[1]['on'][4] and not sl[1]['on'][0] and sl[1]['onbeat']
    assert sl[2]['bass'] == 7 and sl[2]['low'] == 55   # 最低音は G3


def test_units_and_pool():
    ms = _measures(2) + [dict(number='3', start=32, length=12, beats=3, beat_type=4, fifths=0)]
    assert chord_dnn.score_units(TPQN, ms, 'measure') == [(0, 16, True), (16, 32, True), (32, 44, True)]
    half = chord_dnn.score_units(TPQN, ms, 'half')
    assert half[:2] == [(0, 8, True), (8, 16, False)] and half[-2:] == [(32, 40, True), (40, 44, False)]   # 3/4 は 2 拍 + 1 拍
    assert len(chord_dnn.score_units(TPQN, ms, 'beat')) == 4 + 4 + 3
    notes = [_note(0, 8, 48), _note(0, 4, 64), _note(4, 4, 67), _note(8, 8, 50)]
    sl = chord_dnn.score_slices(TPQN, notes, _measures(1))
    pooled = chord_dnn.pool(sl, chord_dnn.score_units(TPQN, _measures(1), 'half'))
    assert pooled[0]['abs'][0] and pooled[0]['abs'][4] and pooled[0]['abs'][7] and pooled[0]['bass'] == 0
    assert pooled[1]['bass'] == 2 and pooled[1]['down'] is False and pooled[1]['onbeat']


def test_vote_weights_and_ties():
    sl = [dict(start=0, end=4), dict(start=4, end=12), dict(start=12, end=16)]
    units = [(0, 16, True)]
    assert chord_dnn.vote(sl, ['0:', '7:', '0:'], units) == ['0:']          # 0: が 4+4、7: が 8 の同点は先に鳴った 0:
    assert chord_dnn.vote(sl, ['0:', '7:', 'none'], units) == ['7:']
    assert chord_dnn.vote(sl, ['2:', '9:m', '9:m'], [(0, 8, True)]) == ['2:']   # 4 対 4 の同点は先に鳴った和音
    assert chord_dnn.vote(sl, ['2:', '9:m', '9:m'], [(0, 8, True)], ties=True) == [['2:', '9:m']]
    assert chord_dnn.vote(sl, ['none'] * 3, units) == [None]


def test_names():
    assert chord_dnn.name_to_class('B-/o7') == '10:/o7'
    assert chord_dnn.name_to_class('F#o?') == '6:o'
    assert chord_dnn.name_to_class('C') == '0:' and chord_dnn.name_to_class('E-M7') == '3:M7'
    assert chord_dnn.name_to_class('Xm') is None and chord_dnn.name_to_class('Cfoo') is None
    assert chord_dnn.label_name('10:/o7') == 'B-/o7' and chord_dnn.label_name('none') == ''


def _mt():
    spec = importlib.util.spec_from_file_location('method_tsv', os.path.join(HERE, '..', 'scripts', 'score', 'method_tsv.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_method_names_and_roman():
    mt = _mt()
    assert mt.ha_options('ha_direct') == ('measure', 'prob')
    assert mt.ha_options('ha_direct-half-pool') == ('half', 'pool')
    assert mt.ha_options('ha_rule_e-slice') == ('slice', 'prob')
    with pytest.raises(ValueError):
        mt.ha_options('ha_direct-bar')
    C, a = (0, False), (9, True)
    assert mt.roman_of('7:7', 11, C) == 'V65'
    assert mt.roman_of('7:7', 2, C) == 'V43'
    assert mt.roman_of('7:7', 1, C) == 'V7'                 # 最低音が和音の音でなければ基本形
    assert mt.roman_of('8:o', None, a) == 'viio'
    assert mt.roman_of('11:/o7', None, C) == 'viiø7'
    assert mt.roman_of('0:+', None, a) == 'III+'
    assert mt.roman_of(None, None, C) == 'N'


def test_ha_rule_e_xml(tmp_path):
    """Algorithm E の出力(最後のパートの歌詞に和音名)を単位ごとの和音名にする"""
    mt = _mt()
    score = tmp_path / 'x.xml'
    score.write_text("""<?xml version="1.0"?><score-partwise><part-list><score-part id="P1"/></part-list><part id="P1">
<measure number="1"><attributes><divisions>1</divisions><time><beats>4</beats><beat-type>4</beat-type></time></attributes>
<note><pitch><step>C</step><octave>4</octave></pitch><duration>2</duration></note>
<note><pitch><step>D</step><octave>4</octave></pitch><duration>2</duration></note></measure>
<measure number="2"><note><pitch><step>G</step><octave>3</octave></pitch><duration>4</duration></note></measure></part></score-partwise>""")
    e = tmp_path / 'x_lyric_chordify_algorithm_E.xml'
    e.write_text("""<?xml version="1.0"?><score-partwise><part-list><score-part id="P1"/><score-part id="P9"/></part-list>
<part id="P1"><measure number="1"/></part><part id="P9">
<measure number="1"><attributes><divisions>2</divisions></attributes>
<note><pitch><step>C</step><octave>4</octave></pitch><duration>2</duration><lyric><text>C</text></lyric></note>
<note><pitch><step>C</step><octave>4</octave></pitch><duration>2</duration><lyric><text> </text></lyric></note>
<note><pitch><step>D</step><octave>4</octave></pitch><duration>4</duration><lyric><text>G7</text></lyric></note></measure>
<measure number="2"><note><pitch><step>G</step><octave>3</octave></pitch><duration>8</duration><lyric><text>3</text></lyric><lyric><text>G</text></lyric></note></measure>
</part></score-partwise>""")
    assert mt.find_result(str(tmp_path), str(score)) == str(e)
    sl = mt.read_ha_xml(str(e))
    assert [(q, d, labs) for q, d, labs in sl] == [(0.0, 1.0, ['C']), (1.0, 1.0, ['C']), (2.0, 2.0, ['G7']), (4.0, 4.0, ['G'])]
    units, _, _ = mt.ha_rule_e_units(str(e), str(score), 'ha_rule_e')
    assert [u['cls'] for u in units] == ['0:', '7:']                   # 1 小節目は C 2 拍・G7 2 拍の同点で先の C
    units, _, _ = mt.ha_rule_e_units(str(e), str(score), 'ha_rule_e-half')
    assert [u['cls'] for u in units] == ['0:', '7:7', '7:', '7:']


@pytest.mark.skipif(not os.path.exists(chord_dnn.model_path()), reason='学習した重み(models/ha_direct_bcmcl.npz)がない')
def test_trained_weights_match_sklearn():
    """export_model.py が scikit-learn の predict・predict_proba と一緒に入れた見本で、numpy の順伝播が同じ結果になるか"""
    m = chord_dnn.Model.load()
    with np.load(chord_dnn.model_path()) as z:
        X, want, proba = z['check_X'], [str(c) for c in z['check_pred']], z['check_proba']
    assert np.allclose(m.proba(X), proba, atol=1e-6)
    assert m.predict(X) == want
    assert X.shape[1] == 117 and m.meta.get('unit') == 'slice'
