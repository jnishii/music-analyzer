"""IDyOM を演奏に当てはめる(T52)の部品の検査。IDyOM・PEDB・結果がなくても通る(結果があれば読めるかも確かめる)"""
import glob
import math
import os

import numpy as np
import pytest

from music_io import idyom as mi
from performance_analysis import idyom_perf as ip

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))


def test_ratio_bin():
    assert ip.ratio_bin(1, 1) == 0
    assert ip.ratio_bin(2, 1) == 8
    assert ip.ratio_bin(1, 2) == -8
    assert ip.ratio_bin(1.5, 1) == 5          # 8 × log2 1.5 = 4.68
    assert ip.ratio_bin(1.09, 1) == 1          # 1/8 オクターブ ≒ 9%
    assert ip.ratio_bin(100, 1) == ip.RATIO_CLIP
    assert ip.ratio_bin(0, 1) is None and ip.ratio_bin(1, None) is None
    assert ip.ratio_code(None) == ip.NO_RATIO
    assert ip.ratio_code(-ip.RATIO_CLIP) == 2 and ip.ratio_code(ip.RATIO_CLIP) == 2 * ip.RATIO_CLIP + 2


def test_level():
    assert ip.level(0.24, 0.5) == 0 and ip.level(0.26, 0.5) == 1
    assert ip.level(-31, 20) == -2
    assert ip.level(1000, 20) == ip.LEVEL_CLIP
    assert ip.level(None, 20) is None and ip.level(float('nan'), 20) is None
    assert ip.level_code(-ip.LEVEL_CLIP) == 1 and ip.level_code(ip.LEVEL_CLIP) == 2 * ip.LEVEL_CLIP + 1


def _rows():
    # 16 分音符 6 つ(楽譜)を、5 つ目の前だけ 2 割伸ばして弾いた演奏
    rows = []
    t = 0.0
    for k in range(6):
        ioi = 0.25 * (1.2 if k == 4 else 1.0)
        if k:
            t += ioi
        rows.append(dict(note_id=f'P1-1-{k + 1}', beat=k * 0.25, pitch=60 + k, status='ok', onset=t, ornament='',
                         velocity_z=0.3 * k - 0.7, timing_dev_ms=10.0 * k - 20, bar=1.0, cadence='PAC' if k == 5 else '',
                         beats_to_cadence=1.25 - 0.25 * k, beats_from_phrase_start=0.25 * k, dur_beats=0.25))
    rows.append(dict(note_id='P1-1-9', beat=2.0, pitch=50, status='missing', onset=None, ornament='', bar=1.0))
    return rows


def test_perf_sequences():
    rows = _rows()
    evs = ip.line_events(rows, [r['note_id'] for r in rows])
    assert len(evs) == 6                           # 抜けた音は除く
    ss = ip.perf_sequences(evs, 'x')
    assert set(ss) == set(ip.KINDS)
    rs = [e.pitch for e in ss['rhythm_score'].events]
    rp = [e.pitch for e in ss['rhythm_perf'].events]
    assert rs == [ip.NO_RATIO, ip.NO_RATIO] + [ip.ratio_code(0)] * 4
    # 5 つ目の前の間隔が 1.2 倍(段階 round(8 × log2 1.2) = 2)、6 つ目はその逆
    assert rp[4] == ip.ratio_code(2) and rp[5] == ip.ratio_code(-2)
    assert [e.note_ids for e in ss['pitch_perf'].events] == [(r['note_id'],) for r in evs]
    assert [e.pitch for e in ss['pitch_perf'].events] == [60, 61, 62, 63, 64, 65]
    # 音高の流れは段階の符号を dur に入れる(:lisp の dur が符号になる)
    text, tb = mi.to_lisp([ss['pitch_perf']], 't')
    assert tb == mi.TIMEBASE
    assert '(:dur 1)' in text and f'(:dur {ip.ratio_code(2)})' in text
    assert [e.pitch for e in ss['velocity'].events] == [ip.level_code(ip.level(r['velocity_z'], ip.VEL_WIDTH)) for r in evs]
    assert [e.pitch for e in ss['timing'].events][0] == ip.level_code(-1)


def test_positions():
    rows = _rows()
    pos = ip.positions(rows, {0.0, 4.0})
    assert pos['P1-1-1']['bar_head'] and pos['P1-1-1']['phrase_head']
    assert pos['P1-1-6']['arrival'] and not pos['P1-1-6']['pre_cad']
    assert pos['P1-1-2']['pre_cad'] and pos['P1-1-5']['near_cad']
    assert not pos['P1-1-2']['beat_head']


def test_tricube_mean():
    x = [0, 1, 2, 3, 10]
    v = [1, 1, None, 1, 5]
    m = ip.tricube_mean(x, v, half=4)
    assert m[0] == pytest.approx(1) and m[2] == pytest.approx(1)
    assert m[4] == pytest.approx(5)


def test_fit_recovers_coefficient():
    rng = np.random.default_rng(0)
    data = []
    for p in range(4):
        for k in range(300):
            ic = rng.normal(2.5, 1.5)
            arr = float(k % 20 == 0)
            data.append(dict(performance=f'p{p}', cluster=f'b{k // 8}', ic=ic, arrival=arr,
                             y=3.0 * p + 2.0 * ic + 10 * arr + rng.normal(0, 1)))
    r = ip.fit(data, 'y', ['ic', 'arrival'])
    assert r['coef'] == pytest.approx(2.0, abs=0.1)
    assert r['lo'] < 2.0 < r['hi'] and r['se'] > 0
    assert r['coefs']['arrival'] == pytest.approx(10, abs=0.5)
    assert r['clusters'] == 38
    assert ip.fit(data[:3], 'y', ['ic', 'arrival']) is None


RESULTS = os.path.join(ROOT, 'output', 'performance_analysis', 'idyom')


@pytest.mark.skipif(not glob.glob(os.path.join(RESULTS, '*.tsv')), reason='T52 の結果がない')
def test_results_readable():
    paths = sorted(glob.glob(os.path.join(RESULTS, '*.tsv')))
    meta, rows = mi.read_result(paths[0])
    assert meta['流れ'] and rows
    assert all(r['ic'] is None or (r['ic'] >= 0 and math.isfinite(r['ic'])) for r in rows)
    assert all(r['note_ids'] for r in rows)
