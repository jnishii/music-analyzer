"""和音の判定の単位の指定(score_analysis/chord_units.py、T55)の検査: 区間の並びの整え方・範囲の当てはめ・変わった範囲、
指定のファイルの読み書き(409・.bak)、弱起・分けた小節の拍と半小節、1 音の切り口の扱い、
全曲の 1 区間の指定が chord_dnn の判定(T53)と同じになること、method_tsv.py の --units と同じ結果になること。
重みは検査の中で作る小さなモデル(鳴っている音で C・G・F の長三和音を決める)"""
import importlib.util
import os

import numpy as np
import pytest

from music_io import files
from score_analysis import chord_dnn, chord_units
from test_harmony import ENDS, PIECE, _xml

HERE = os.path.dirname(__file__)
TPQN = 4


def _measures(n, beats=4, beat_type=4):
    ln = TPQN * 4 * beats // beat_type
    return [dict(number=str(i + 1), start=i * ln, length=ln, beats=beats, beat_type=beat_type, fifths=0) for i in range(n)]


def _note(t, d, p):
    return dict(stime=t, dur_ticks=d, pitch=p, kind='chord')


def toy_model(path=None):
    """切り口の真ん中の鳴っている音高クラス(入力の 39〜50)で決める 1 層のモデル: C+E -> C、G+B -> G、F+A -> F"""
    classes = ['none', '0:', '7:', '5:']
    W = np.zeros((117, 4))
    for k, pcs in ((1, (0, 4)), (2, (7, 11)), (3, (5, 9))):
        for p in pcs:
            W[39 + p, k] = 3.0
    b = np.array([0.5, 0, 0, 0])
    if path:
        np.savez(path, n_layers=np.int64(1), W0=W, b0=b, classes=np.array(classes), meta=np.array('{"created": "検査"}'))
    return chord_dnn.Model([W], [b], classes)


def test_spec_normalize_and_ranges():
    n = 6
    assert chord_units.normalize([], n) == chord_units.default_spec()
    s = chord_units.normalize([dict(mi=2, unit='half', how='vote'), dict(mi=0, unit='measure', how='prob'),
                               dict(mi=4, unit='half', how='vote'), dict(mi=5, unit='slice', how='pool')], n)
    assert s == [dict(mi=0, unit='measure', how='prob'), dict(mi=2, unit='half', how='vote'), dict(mi=5, unit='slice', how='prob')]
    assert chord_units.normalize([dict(mi=3, unit='beat', how='prob')], n) == [dict(mi=0, unit='beat', how='prob')]
    with pytest.raises(ValueError):
        chord_units.normalize([dict(mi=0, unit='bar', how='prob')], n)
    with pytest.raises(ValueError):
        chord_units.normalize([dict(mi=9, unit='beat', how='prob')], n)
    # 範囲を当てはめる: 後ろの区間は元の指定で続く
    s = chord_units.apply_range(chord_units.default_spec(), 2, 4, 'beat', 'pool', n)
    assert s == [dict(mi=0, unit='measure', how='prob'), dict(mi=2, unit='beat', how='pool'), dict(mi=4, unit='measure', how='prob')]
    ms = _measures(n)
    assert chord_units.ranges(s, ms) == [(0, 2, 'measure', 'prob'), (2, 4, 'beat', 'pool'), (4, 6, 'measure', 'prob')]
    assert chord_units.changed(chord_units.default_spec(), s, ms) == [(2, 4)]
    assert chord_units.label(s, ms) == '小節・prob ほか 2 区間'
    # 同じ指定に戻すと 1 区間
    assert chord_units.apply_range(s, 2, 4, 'measure', 'prob', n) == chord_units.default_spec()


def test_spec_file(tmp_path):
    ms = _measures(4)
    ms[2]['number'] = ms[3]['number'] = '3'   # 小節番号が重複する小節は pos で書く
    path = str(tmp_path / 'x.units.tsv')
    assert chord_units.read_spec(path, ms, TPQN) is None
    spec = [dict(mi=0, unit='measure', how='prob'), dict(mi=1, unit='half', how='pool'), dict(mi=3, unit='slice', how='prob')]
    m1 = chord_units.write_spec(path, spec, ms, TPQN)
    text = open(path, encoding='utf-8').read()
    assert '2\t1\t4\thalf\tpool' in text and '\t\t12\tslice\tprob' in text
    assert chord_units.read_spec(path, ms, TPQN) == spec
    # 読み込んだ後に別の所で書かれていれば確かめる。書くと前のものを .bak に
    with pytest.raises(files.FileExists):
        chord_units.write_spec(path, chord_units.default_spec(), ms, TPQN, base_mtime=m1 - 10)
    chord_units.write_spec(path, chord_units.default_spec(), ms, TPQN, base_mtime=m1)
    assert open(path + '.bak', encoding='utf-8').read() == text
    assert chord_units.read_spec(path, ms, TPQN) == chord_units.default_spec()
    with open(path, 'a', encoding='utf-8') as f:
        f.write('2\t2\t\tbeat\tprob\n')   # 区間の頭は小節の頭だけ
    with pytest.raises(ValueError, match='小節の頭'):
        chord_units.read_spec(path, ms, TPQN)


def test_pickup_and_split_measures():
    """弱起の小節は拍子どおりの小節の後ろの部分、2 つに分けた小節の後ろは前の続き、曲の終わりの短い小節は頭から"""
    ms = [dict(number='0', start=0, length=4, beats=4, beat_type=4, fifths=0),        # 弱起 1 拍
          dict(number='1', start=4, length=16, beats=4, beat_type=4, fifths=0),
          dict(number='2', start=20, length=6, beats=4, beat_type=4, fifths=0),       # 1.5 拍 + 2.5 拍に分けた小節
          dict(number='X', start=26, length=10, beats=4, beat_type=4, fifths=0),
          dict(number='3', start=36, length=6, beats=3, beat_type=4, fifths=0)]       # 3/4 の終わりの 1.5 拍
    assert chord_dnn.measure_offsets(TPQN, ms) == [12, 0, 0, 6, 0]
    beats = chord_dnn.score_units(TPQN, ms, 'beat')
    assert [(a, b) for a, b, _ in beats if a < 4] == [(0, 4)]
    assert [(a, b) for a, b, _ in beats if 20 <= a < 36] == [(20, 24), (24, 26), (26, 28), (28, 32), (32, 36)]
    assert [(a, b) for a, b, _ in beats if a >= 36] == [(36, 40), (40, 42)]
    half = chord_dnn.score_units(TPQN, ms, 'half')
    assert [(a, b) for a, b, _ in half if a < 4] == [(0, 4)]                       # 弱起の 1 拍は後ろの半分の一部
    assert [(a, b) for a, b, _ in half if 20 <= a < 36] == [(20, 26), (26, 28), (28, 36)]
    assert [(a, b) for a, b, _ in half if a >= 36] == [(36, 42)]                   # 3/4 の前半(2 拍)に入る
    # 弱起の頭の切り口は小節の頭ではなく拍の頭
    sl = chord_dnn.score_slices(TPQN, [_note(0, 4, 60), _note(4, 16, 48)], ms[:2])
    assert not sl[0]['down'] and sl[0]['onbeat'] and sl[1]['down']


def _two_bars():
    """1 小節目: C+E(2 拍)と G(1 音、2 拍)。2 小節目: G だけ(1 音)。3 小節目: F+A"""
    return [_note(0, 8, 60), _note(0, 8, 64), _note(8, 8, 67), _note(16, 16, 67), _note(32, 16, 65), _note(32, 16, 69)]


def test_single_note_slices():
    m, ms, notes = toy_model(), _measures(3), _two_bars()
    cls = lambda single, unit='measure', how='prob': [u['cls'] for u in chord_units.judge(  # noqa: E731
        TPQN, notes, ms, m, [dict(mi=0, unit=unit, how=how)], single)]
    assert cls('keep') == ['0:', '7:', '5:']        # T53: 1 音の切り口 G だけの 2 小節目も G の和音になる
    assert cls('none') == ['0:', None, '5:']
    assert cls('carry') == ['0:', '0:', '5:']       # 1 音だけの 2 小節目は前の和音
    only1 = [u['only1'] for u in chord_units.judge(TPQN, notes, ms, m, [dict(mi=0, unit='measure', how='prob')], 'none')]
    assert only1 == [False, True, False]
    assert cls('none', 'half') == ['0:', None, None, None, '5:', '5:']
    assert cls('carry', 'half') == ['0:', '0:', '0:', '0:', '5:', '5:']
    assert cls('none', 'slice') == ['0:', None, None, '5:']
    with pytest.raises(ValueError):
        cls('foo')


@pytest.mark.parametrize('unit,how', [('measure', 'prob'), ('measure', 'vote'), ('half', 'pool'), ('beat', 'prob'), ('slice', 'prob')])
def test_whole_spec_is_t53_with_keep(unit, how):
    """全曲 1 区間で 1 音の切り口を含めれば、chord_dnn.analyze(T53 の ha_direct)と同じ"""
    rng = np.random.default_rng(3)
    m = chord_dnn.Model([rng.normal(size=(117, 20)), rng.normal(size=(20, 4))], [rng.normal(size=20), rng.normal(size=4)],
                        ['none', '0:', '7:', '9:m'])
    notes = [_note(t, min(int(rng.integers(1, 6)), 48 - t), int(rng.integers(48, 72))) for t in range(0, 48, 2)]
    ms = _measures(3)
    a = chord_dnn.analyze(TPQN, notes, ms, m, unit, how)
    b = chord_units.judge(TPQN, notes, ms, m, [dict(mi=0, unit=unit, how=how)], 'keep')
    assert [(x['start'], x['end'], x['cls'], x['bass']) for x in a] == [(x['start'], x['end'], x['cls'], x['bass']) for x in b]


def test_ranges_are_independent():
    """区間ごとの結果は、全曲をその単位・まとめ方にしたときの同じ小節の結果と同じ(1 音の切り口の既定の扱い)"""
    rng = np.random.default_rng(5)
    m = chord_dnn.Model([rng.normal(size=(117, 20)), rng.normal(size=(20, 4))], [rng.normal(size=20), rng.normal(size=4)],
                        ['none', '0:', '7:', '9:m'])
    notes = [_note(t, min(int(rng.integers(1, 6)), 96 - t), int(rng.integers(48, 72))) for t in range(0, 96, 2)]
    ms = _measures(6)
    spec = [dict(mi=0, unit='measure', how='prob'), dict(mi=2, unit='beat', how='pool'), dict(mi=4, unit='half', how='vote')]
    got = chord_units.judge(TPQN, notes, ms, m, spec)
    for a, b, unit, how in chord_units.ranges(spec, ms):
        whole = chord_units.judge(TPQN, notes, ms, m, [dict(mi=0, unit=unit, how=how)])
        t0, t1 = ms[a]['start'], ms[b]['start'] if b < len(ms) else 96
        pick = lambda xs: [(x['start'], x['cls']) for x in xs if t0 <= x['start'] < t1]  # noqa: E731
        assert pick(got) == pick(whole)


def _mt():
    spec = importlib.util.spec_from_file_location('method_tsv', os.path.join(HERE, '..', 'scripts', 'score', 'method_tsv.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_method_tsv_uses_same_logic(tmp_path):
    """method_tsv.py の ha_direct(手法名か --units の指定)と chord_units.harmony_of が同じ和音になる"""
    mt = _mt()
    xml = _xml(str(tmp_path / 'piece.xml'), PIECE, ENDS)
    model_path = str(tmp_path / 'toy.npz')
    toy_model(model_path)
    model = chord_units.load_model(model_path)
    assert mt.ha_options3('ha_direct-half-pool-keep1') == ('half', 'pool', 'keep')
    assert mt.ha_options3('ha_direct') == ('measure', 'prob', chord_units.DEFAULT_SINGLE)
    seg = lambda h: [(s['start'], s['key'], s['roman'], s['chord']) for s in h.segs]  # noqa: E731
    h1 = mt.rows_to_harmony(mt.ha_direct_rows(xml, 'ha_direct-half', model), xml)
    h2, _ = chord_units.harmony_of(xml, [dict(mi=0, unit='half', how='prob')], model)
    assert seg(h1) == seg(h2) and h1.missing == ['終止', '句']
    # --units: 楽譜ごとの指定のファイル
    from music_io import musicxml
    tpqn, _, _, ms = musicxml.read(xml)
    spec = [dict(mi=0, unit='measure', how='prob'), dict(mi=4, unit='beat', how='vote')]
    chord_units.write_spec(chord_units.spec_path(xml, str(tmp_path / 'an')), spec, ms, tpqn)
    out = str(tmp_path / 'methods')
    mt.main(['ha_direct', xml, '--units', str(tmp_path / 'an'), '--out', out, '--model', model_path])
    from score_analysis import harmony
    h3 = harmony.read(mt.method_path('ha_direct', xml, out), tpqn, ms)
    h4, _ = chord_units.harmony_of(xml, spec, model)
    assert [(s['start'], s['roman']) for s in h3.segs] == [(s['start'], s['roman']) for s in h4.segs]
    with pytest.raises(FileNotFoundError, match='重みがありません'):
        chord_units.load_model(str(tmp_path / 'nai.npz'))
