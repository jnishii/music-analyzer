"""PEDB のピアノの楽譜からの IDyOM の流れ(score_analysis/idyom.py の score_streams など、T54)の検査

IDyOM・PEDB・結果のファイルがなくても通る(小さな 1 パート 2 段の楽譜を作って確かめる)。
結果のファイル(output/score_analysis/idyom/pedb/bac-*.tsv)があれば、read_result で読めて頭の記録がそろうかも確かめる。
"""
import glob
import os
from fractions import Fraction as F

import pytest

from music_io import idyom as mi
from score_analysis import idyom as si

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))


def _n(step, octave, dur, voice, staff):
    return (f'<note><pitch><step>{step}</step><octave>{octave}</octave></pitch><duration>{dur}</duration>'
            f'<voice>{voice}</voice><staff>{staff}</staff></note>')


def _rest(dur, voice, staff):
    return f'<note><rest/><duration>{dur}</duration><voice>{voice}</voice><staff>{staff}</staff></note>'


def piano_xml(mode='minor'):
    """1 パート 2 段(イ短調)。上段 voice 1: C5 D5 E5(2 分)。下段 voice 2: 2 分休符・G3・C3"""
    m1 = (_n('C', 5, 2, 1, 1) + _n('D', 5, 2, 1, 1) + _n('E', 5, 4, 1, 1) + '<backup><duration>8</duration></backup>'
          + _rest(4, 2, 2) + _n('G', 3, 2, 2, 2) + _n('C', 3, 2, 2, 2))
    m2 = _n('A', 4, 8, 1, 1) + '<backup><duration>8</duration></backup>' + _n('A', 2, 8, 2, 2)
    attr = (f'<attributes><divisions>2</divisions><key><fifths>0</fifths><mode>{mode}</mode></key>'
            '<time><beats>4</beats><beat-type>4</beat-type></time><staves>2</staves></attributes>')
    return ('<?xml version="1.0" encoding="UTF-8"?><score-partwise version="3.1"><part-list>'
            '<score-part id="P1"><part-name>Piano</part-name></score-part></part-list>'
            f'<part id="P1"><measure number="1">{attr}{m1}</measure><measure number="2">{m2}</measure></part></score-partwise>')


@pytest.fixture
def piano_path(tmp_path):
    p = tmp_path / 'piano.xml'
    p.write_text(piano_xml(), encoding='utf-8')
    return str(p)


def _pitches(seq):
    return [e.pitch for e in seq.events]


def test_score_key(piano_path, tmp_path):
    assert si.score_key(piano_path)[:2] == (0, 9)
    p = tmp_path / 'major.xml'
    p.write_text(piano_xml('major'), encoding='utf-8')
    assert si.score_key(str(p))[:2] == (0, 0)


def test_lines(piano_path):
    v = si.score_streams(piano_path, 'voice')['streams']
    s = si.score_streams(piano_path, 'staff')['streams']
    x = si.score_streams(piano_path, 'extreme')['streams']
    assert _pitches(v['melody']) == [72, 74, 76, 69]
    assert _pitches(v['bass']) == [55, 48, 45]
    assert _pitches(s['melody']) == _pitches(v['melody']) and _pitches(s['bass']) == _pitches(v['bass'])
    # 外側の線: 下の声部が休む所では上の声部の音がバスになる。伸びている E5 の下で鳴る C3 は旋律にならない
    assert _pitches(x['melody']) == [72, 74, 76, 69]
    assert _pitches(x['bass']) == [72, 74, 55, 48, 45]
    with pytest.raises(ValueError):
        si.score_streams(piano_path, 'nothing')


def test_pcset_relative_and_phrases(piano_path):
    r = si.score_streams(piano_path, 'voice', heads=[F(2)], cadences=[F(4)])
    pcs = r['streams']['harmony_pcset_rel']
    # 主音 A(9)からの相対: C -> 3、D -> 5、E と G -> 7-10、E と C -> 3-7、A -> 0
    assert [e.label for e in pcs.events] == ['3', '5', '7-10', '3-7', '0']
    assert set(pcs.events[3].note_ids) == {'P1-1-3', 'P1-1-6'}   # 伸びている E5 と、鳴り始めた C3
    assert pcs.events[3].new_ids == ('P1-1-6',)
    assert [e.phrase for e in pcs.events] == [1, 0, 1, 0, -1]
    assert [e.phrase for e in r['streams']['melody'].events] == [1, 0, 1, -1]
    assert r['info']['tonic'] == 9 and r['info']['single_pc_slices'] == 3


def test_mark_phrases():
    on = [F(0), F(1), F(2), F(4)]
    du = [F(1), F(1), F(2), F(1)]
    assert si.mark_phrases(on, du, [F(1, 2)], [F(3)]) == [1, 1, -1, 0]
    assert si.mark_phrases([], [], [F(0)], [F(0)]) == []


def test_chord_units_stream(piano_path):
    tpqn = 2
    units = [dict(start=0, end=8, cls='9:m'), dict(start=8, end=16, cls=None), dict(start=16, end=24, cls='4:7')]
    r = si.score_streams(piano_path, 'voice', units=units)
    ch = r['streams']['chord_d_rel']
    assert [e.label for e in ch.events] == ['0:m', '7:7']     # Am は主音 A の 0:m、E7 は 7:7。和音のない単位は飛ばす
    assert [e.chord for e in ch.events] == ['Am', 'E7']
    assert ch.events[0].onset == 0 and ch.events[1].onset == F(16, tpqn)
    assert r['info']['units_without_chord'] == 1
    # 符号は BCMCL と同じ規則(名前の順の整数)
    code = si.chord_codes([ch])
    assert code == {'0:m': 1, '7:7': 2} and [e.pitch for e in ch.events] == [1, 2]


RESULTS = sorted(glob.glob(os.path.join(ROOT, 'output', 'score_analysis', 'idyom', 'pedb', 'bac-*.tsv')))


@pytest.mark.skipif(not RESULTS, reason='PEDB の IDyOM の結果のファイルがない(scripts/score/idyom_pedb.py)')
def test_pedb_results_readable():
    for p in RESULTS:
        meta, rows = mi.read_result(p)
        assert meta['流れ'] in ('melody', 'bass', 'harmony_pcset_rel', 'chord_d_rel')
        assert 'BCMCL' in meta['学習データ'] and rows
        assert all(r['ic'] is not None and r['ic'] >= 0 for r in rows)
