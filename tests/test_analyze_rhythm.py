"""リズムと演奏のずれの分析(T70、scripts/performance/analyze_rhythm.py)の検査。効果を埋め込んだ合成の演奏で、係数・比・除外・判定を確かめる"""
import os
import sys

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'scripts', 'performance'))
import analyze_rhythm as ar  # noqa: E402

BPM = 60.0


def make(pattern, bars=30, vel=lambda r: 0.0, delay=lambda b, lev: 0.0, seed=0, **extra):
    """4/4 の単旋律。pattern: 1小節の発音の位置(四分音符)。delay: その出来事の直前の間隔に足す秒"""
    rng = np.random.default_rng(seed)
    beats = [4 * k + p for k in range(bars) for p in pattern]
    lev = lambda b: 'bar' if b % 4 == 0 else 'group' if b % 4 == 2 else 'beat' if b % 1 == 0 else 'div1' if b % .5 == 0 else 'div2'  # noqa: E731
    t, rows = 0.0, []
    for i, b in enumerate(beats):
        if i:
            t += (b - beats[i - 1]) * 60 / BPM + delay(b, lev(b))
        nxt = beats[i + 1] if i + 1 < len(beats) else b + 1
        r = dict(performance='tst-aaa001-s-p1', note_id=f'n{i}', bar=str(int(b // 4) + 1), beat=b, staff=1, voice='1',
                 pitch=60 + int(rng.integers(0, 12)), chord_role='single', chord_size=1, dur_beats=nxt - b, ornament='', status='ok',
                 onset=t, local_tempo_bpm=BPM, timing_dev_ms=0.0, chord_async_ms=0.0, metric_level=lev(b), syncopation=0,
                 ima_norm=float(rng.uniform()), beats_to_cadence=np.nan)
        r.update({k: f(r, i) for k, f in extra.items()})
        r['velocity_z'] = vel(r) + 0.05 * rng.standard_normal()
        rows.append(r)
    return pd.DataFrame(rows)


def one(d):
    return ar.metrics(d)[0]


def test_拍の上の強さとIMAとシンコペーションの係数():
    eff = lambda r: 0.4 * (r['metric_level'] != 'div1') + 0.03 * (r['pitch'] - 60)  # noqa: E731
    d = make([0, .5, 1, 1.5, 2, 2.5, 3, 3.5], vel=eff)
    assert one(d)['R1'].iloc[0] == pytest.approx(0.4, abs=0.03)      # 音高の効果は分けられる
    d = make([0, .5, 1, 1.5, 2, 2.5, 3, 3.5], syncopation=lambda r, i: int(i % 5 == 0),
             vel=lambda r: eff(r) + 0.3 * (r['syncopation'] > 0) + 0.5 * r['ima_norm'])
    m = one(d).iloc[0]
    x = d[d.bar.astype(int) <= 28]
    assert m['R4'] == pytest.approx(0.5 * x.ima_norm.std(), abs=0.03)       # 拍節の段をそろえた、1 標準偏差あたり
    d['ima_norm'] = np.nan
    d['velocity_z'] = [eff(r) + 0.3 * (r['syncopation'] > 0) for r in d.to_dict('records')]
    assert one(d)['R3'].iloc[0] == pytest.approx(0.3, abs=0.01)


def test_強い拍の前の間():
    gap = {'bar': 0.10, 'group': 0.04, 'beat': 0.04, 'div1': 0.0}
    m = one(make([0, .5, 1, 1.5, 2, 2.5, 3, 3.5], delay=lambda b, lev: gap[lev])).iloc[0]
    assert m['R2_bar_beat'] == pytest.approx(100 * np.log(0.60 / 0.54), abs=0.1)
    assert m['R2_beat_div'] == pytest.approx(100 * np.log(0.54 / 0.50), abs=0.1)


def test_音価の比の誇張():
    # 付点: 0.75 + 0.25 拍。短い音を 0.05 秒縮め、その分は長い音に足す -> 比は (0.80/0.20)/3
    short = lambda b, lev: 0.05 if b % 1 == 0.75 else -0.05  # noqa: E731
    m = one(make([0, .75, 1, 1.75, 2, 2.75, 3, 3.75], delay=short)).iloc[0]
    assert m['R5a'] == pytest.approx(100 * np.log(4 / 3), abs=0.1)
    assert 'R5b' not in m or np.isnan(m['R5b'])
    # 2:1(四分 2 つ分 + 1 つ分): 長い方を縮める -> 負
    m = one(make([0, 2, 3], delay=lambda b, lev: -0.1 if b % 4 == 2 else 0.0)).iloc[0]
    assert m['x_R5b_long_short'] < 0


def test_休符や弾き落としをはさむ組は比べない():
    d = make([0, .75, 1, 1.75, 2, 2.75, 3, 3.75])
    n = len(ar.ratio_pairs(d, np.zeros(len(d), bool)))
    d.loc[8, 'status'] = 'missing'
    d.loc[21, 'dur_beats'] = 0.1       # 音が次の発音まで続かない = 休符がある
    assert len(ar.ratio_pairs(d, np.zeros(len(d), bool))) == n - 3 - 2


def test_除く所():
    d = make([0, 1, 2, 3], bars=10)
    d.loc[d.beat <= 12, 'beats_to_cadence'] = 12 - d.beat[d.beat <= 12]
    d.loc[d.beat == 24, 'ornament'] = 'N..Fer'
    ex = ar.excluded(d)
    assert set(d.beat[ex]) == {10, 11, 12, 13, 14, 22, 23, 24, 25, 26} | set(range(32, 40))
    assert set(d.beat[ar.excluded(d, cadences=False)]) == {22, 23, 24, 25, 26} | set(range(32, 40))


def test_分けられない効果は出さない():
    x = pd.DataFrame(dict(y=np.arange(40.0), t=[0, 1] * 20, c=[0, 2] * 20))
    assert ar.coef(x, 'y', ['t'], ['c']) is None
    rng = np.random.default_rng(0)
    x['c'] = x.t + 0.1 * rng.standard_normal(40)      # ほとんど重なる(VIF は約 25)
    assert ar.coef(x, 'y', ['t'], ['c']) is None
    x['c'] = x.t + rng.standard_normal(40)
    assert ar.coef(x, 'y', ['t'], ['c']) is not None


def test_判定():
    j = ar.judge
    assert j((0.2, 0.1, 0.3, 40, 0.8, 0.2), 1, 'vel') == '支持'
    assert j((-5, -8, -2, 40, 0.2, -5), -1, 'time') == '支持'
    assert j((0.05, 0.01, 0.09, 40, 0.8, 0.05), 1, 'vel').startswith('支持しない(向きは合うが、小さい')
    assert j((0.2, 0.1, 0.3, 40, 0.5, 0.2), 1, 'vel').endswith('曲でそろわない)')
    assert j((0.2, -0.1, 0.3, 40, 0.8, 0.2), 1, 'vel') == '支持しない'
    assert j((-0.2, -0.3, -0.1, 40, 0.1, -0.2), 1, 'vel') == '逆向き'
    assert j((0.2, 0.1, 0.3, 9, 0.8, 0.2), 1, 'vel').startswith('測れない')
