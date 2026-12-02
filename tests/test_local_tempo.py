"""局所テンポの推定(performance_analysis/tempo.py)と note_table への組み込みの検査"""
import numpy as np
import pytest

from performance_analysis import note_table as nt
from performance_analysis import tempo


def _old_local_fit(x, y, x0, half):
    """2026-12 までの note_table.local_fit(fixed がこれと同じ値を出すこと)"""
    d = np.abs(x - x0)
    h = half
    while (d < h).sum() < 3 and h < 1e4:
        h *= 1.5
    w = np.clip(1 - (d / h) ** 3, 0, None) ** 3
    sw = w.sum()
    mx, my = (w * x).sum() / sw, (w * y).sum() / sw
    vx = (w * (x - mx) ** 2).sum()
    b = (w * (x - mx) * (y - my)).sum() / vx if vx > 0 else 0.0
    return my + b * (x0 - mx), b


def _ritardando(seed=0):
    """12 小節(4/4、8分音符ごと)。10 小節目までは 1拍 0.5 秒で ±10ms の揺れ、最後の 1 小節で 1拍の秒が 3 倍まで延び、
    最後の音はさらに 0.4 秒遅れる"""
    rng = np.random.default_rng(seed)
    beats = np.arange(0, 48.5, 0.5)
    spb = np.where(beats < 44, 0.5, 0.5 * 3 ** ((beats - 44) / 4))
    t = np.concatenate([[0], np.cumsum(spb[:-1] * 0.5)])
    t = t + rng.uniform(-0.01, 0.01, len(t))
    t[-1] += 0.4
    return beats, t


def test_fixed_is_the_old_method():
    rng = np.random.default_rng(1)
    x = np.sort(rng.choice(np.arange(0, 60, 0.25), 120, replace=False))
    y = np.cumsum(rng.uniform(0.1, 0.4, len(x)))
    for half in (2.0, 4.0, 8.0):
        p, s, h = tempo.fit_tempo(x, y, half, 'fixed')
        ref = np.array([_old_local_fit(x, y, b, half) for b in x])
        assert np.allclose(p, ref[:, 0], atol=1e-9) and np.allclose(s, ref[:, 1], atol=1e-9)
        assert (h == half).all()


def test_sharp_ritardando_at_the_end():
    x, y = _ritardando()
    pf, _, _ = tempo.fit_tempo(x, y, 4.0, 'fixed')
    pa, sa, ha = tempo.fit_tempo(x, y, 4.0, 'adaptive')
    last2 = (x >= 40) & (x < x[-1])   # 最後の 2 小節(最後の音を除く)
    dev_f, dev_a = (y - pf) * 1000, (y - pa) * 1000
    # 今の方法は、遅れに追従できず前の音がそろって「早い」になる
    assert dev_f[last2].mean() < -40 and np.abs(dev_f[last2]).max() > 150
    # adaptive では曲末のずれが小さく、符号もそろわない
    assert abs(dev_a[last2].mean()) < 15
    assert np.abs(dev_a[last2]).max() < 60
    # 最後の音の遅れは、直前のテンポを延ばした時刻からのずれとして残る
    assert dev_a[-1] > 300
    # 曲末のテンポの下がり方を追う(四分音符/分 120 -> 40 付近)
    assert 60 / sa[-2] < 60
    # 曲の大部分(8 小節目まで)は今の方法と同じ
    body = x < 32
    assert np.abs(dev_a[body] - dev_f[body]).max() < 1.0
    assert (ha[body] == 4.0).all() and ha[last2].min() < 4.0


def test_fermata_pause():
    """フェルマータの後の 1.5 秒の間が、前後の音のずれに広がらない"""
    beats = np.arange(0, 32.5, 0.5)
    t = beats * 0.5 + np.where(beats > 16, 1.5, 0.0)
    pf, _, _ = tempo.fit_tempo(beats, t, 4.0, 'fixed')
    pa, _, _ = tempo.fit_tempo(beats, t, 4.0, 'adaptive', fermatas=[16.0])
    near = (beats >= 13) & (beats <= 19)
    assert np.abs((t - pf)[near]).max() > 0.3
    assert np.abs((t - pa)[near]).max() < 0.01


def test_segments():
    x = np.arange(10.0)
    assert tempo.segments(x) == [9]                  # 最後の音の前
    assert tempo.segments(x, [4.0]) == [5, 9]        # フェルマータの次の音の前
    assert tempo.segments(x, [9.0]) == [9]           # 最後の音のフェルマータは区切りを増やさない
    assert tempo.segments(x, end=False) == []
    assert tempo.segments(np.arange(4.0)) == []      # 短すぎるときは切らない


def test_short_and_unknown():
    p, s, _ = tempo.fit_tempo(np.array([0.0, 1.0]), np.array([0.0, 0.5]))
    assert np.allclose(p, [0, 0.5]) and np.allclose(s, 0.5)
    with pytest.raises(ValueError):
        tempo.fit_tempo(np.arange(5.0), np.arange(5.0), method='spline')


def _table_input():
    """note_table.analyze_match に渡す合成の楽譜と対応付け(1拍位置に1音)"""
    x, y = _ritardando()
    tpqn = 2
    score, match = {}, []
    for k, (b, t) in enumerate(zip(x, y)):
        nid = f'P1-{int(b // 4) + 1}-{k}'
        st = int(round(b * tpqn))
        score[nid] = dict(note_id=nid, stime=st, bar=int(b // 4) + 1, staff=1, voice=0, dur_ticks=1,
                          pitch_name='C4', pitch=60, ornament='N..Fer' if k == len(x) - 1 else '',
                          ornament_notes='C4', kind='chord', order=0)
        match.append(dict(id=k, on=t, off=t + 0.2, pitch_name='C4', vel=64, offvel=64, status=0, stime=st,
                          note_id=nid, err=0))
    return tpqn, score, match


def test_note_table_uses_adaptive_by_default():
    tpqn, score, match = _table_input()
    rows, summ = nt.analyze_match('synthetic', tpqn, score, [], match, [])
    rows_f, _ = nt.analyze_match('synthetic', tpqn, score, [], match, [], tempo_method='fixed')
    last2 = [r for r in rows if 40 <= r['beat'] < 48]
    last2_f = [r for r in rows_f if 40 <= r['beat'] < 48]
    assert abs(np.mean([r['timing_dev_ms'] for r in last2])) < 15
    assert np.mean([r['timing_dev_ms'] for r in last2_f]) < -40
    assert rows[-1]['timing_dev_ms'] > 300
    assert all(r['local_tempo_bpm'] > 0 for r in rows)
    assert 100 < summ['mean_tempo_bpm'] < 140
