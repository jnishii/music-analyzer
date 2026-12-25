"""2つの採譜モデルの換算(piano_transcribe/combine.py)と、換算を入れた再調整(refine.py)・提案(annotator/score.py)の検査"""
import numpy as np
import pytest

from piano_transcribe import combine, refine


def _pair(n=40, shift=0.004, a=0.8, b=5):
    rng = np.random.default_rng(0)
    on = np.cumsum(rng.uniform(0.1, 0.3, n))
    base = np.stack([on, on + 0.2, rng.integers(40, 80, n), rng.integers(30, 90, n)], 1).astype(float)
    kong = base.copy()
    kong[:, :2] += shift
    kong[:, 3] = (base[:, 3] - b) / a
    return base, kong


def test_換算():
    base, kong = _pair()
    c = combine.fit(base, kong)
    assert c['time_shift'] == pytest.approx(0.004) and c['vel_scale'] == pytest.approx([0.8, 5])
    assert combine.to_base(kong, c) == pytest.approx(base)


def test_音が少ないとベロシティは換算しない():
    base, kong = _pair(5)
    assert list(combine.fit(base, kong)['vel_scale']) == [1.0, 0.0]
    c = combine.fit(np.zeros((0, 4)), np.zeros((0, 4)))   # 空でも動く
    assert c['time_shift'] == 0 and combine.to_base([], c).shape == (0, 4)


def test_一致の判定():
    base, kong = _pair()
    ok = combine.supported(base, combine.to_base(np.delete(kong, 3, 0), combine.fit(base, kong)))
    assert not ok[3] and ok.sum() == len(base) - 1


def test_再調整は音符の時刻と尺度でそろう():
    out = {k: np.zeros((200, 88), np.float32) for k in ('reg_onset_output', 'velocity_output', 'frame_output')}
    out['reg_onset_output'][99:102, 39] = [0.3, 0.9, 0.3]   # 音高 60、1.00 秒
    out['velocity_output'][95:120, 39] = 0.5
    out['frame_output'][100:150, 39] = 0.9
    out['pedal_frame_output'] = np.zeros((200, 1), np.float32)
    out['pedal_frame_output'][50:120] = 1
    conv = dict(out, time_shift=np.float32(0.02), vel_scale=np.array([0.5, 10]))
    assert refine.find_onset(out, 60, 1.0)[0] == pytest.approx(1.0)
    assert refine.find_onset(conv, 60, 1.0)[0] == pytest.approx(0.98)
    assert refine.velocity_at(conv, 60, 0.98) == pytest.approx(0.5 * 64 + 10)
    assert refine.find_offset(conv, 60, 0.98) == pytest.approx(refine.find_offset(out, 60, 1.0) - 0.02)
    a, b = (refine.refine_pedal(o, [[0.5, 1.2]])[0] for o in (out, conv))
    assert b['on'] == pytest.approx(a['on'] - 0.02) and b['off'] == pytest.approx(a['off'] - 0.02)


XML = '''<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="3.1"><part-list><score-part id="P1"><part-name>P</part-name></score-part></part-list>
<part id="P1">%s</part></score-partwise>'''
PITCHES = [('C', 4, 60), ('D', 4, 62), ('E', 4, 64), ('F', 4, 65), ('G', 4, 67), ('A', 4, 69), ('B', 4, 71), ('C', 5, 72)]


def test_楽譜にない音の提案は両方のモデルが検出していれば出さない(tmp_path):
    pytest.importorskip('music21')
    from piano_transcribe.annotator import score
    ms = ''
    for m in range(2):
        attr = '<attributes><divisions>1</divisions><time><beats>4</beats><beat-type>4</beat-type></time></attributes>' if not m else ''
        ms += f'<measure number="{m + 1}">{attr}' + ''.join(
            f'<note><pitch><step>{s}</step><octave>{o}</octave></pitch><duration>1</duration><type>quarter</type></note>'
            for s, o, _ in PITCHES[m * 4:m * 4 + 4]) + '</measure>'
    path = tmp_path / 's.xml'
    path.write_text(XML % ms, encoding='utf-8')
    rows = [(0.5 + 0.5 * i, 0.95 + 0.5 * i, p, 60) for i, (_, _, p) in enumerate(PITCHES)]
    both, only = (1.25, 1.4, 42, 50), (2.25, 2.4, 45, 50)   # 楽譜にない音。片方は Kong も検出
    notes = [dict(id=f'm{i}', on=r[0], off=r[1], pitch=r[2], vel=r[3], src='model')
             for i, r in enumerate(sorted(rows + [both, only]))]
    out = {k: np.zeros((600, 88), np.float32) for k in ('reg_onset_output', 'velocity_output', 'frame_output')}
    out['kong_notes'] = np.array(sorted(rows + [both]), float)
    d = {x['time']: x for x in score.analyze(str(path), notes, out)['diffs'] if x['kind'] == 'extra'}
    assert d[1.25]['suggestion'] is None and '2つのモデル' in d[1.25]['reason']
    assert d[2.25]['suggestion']['action'] == 'delete' and d[2.25]['confidence'] == score.TRANSKUN_DELETE['other']
    del out['kong_notes']   # Kong だけのプロジェクトは、これまでの規則(発音の出力の山)
    d = {x['time']: x for x in score.analyze(str(path), notes, out)['diffs'] if x['kind'] == 'extra'}
    assert d[1.25]['confidence'] == score.DELETE_BY_PEAK[0][1]
