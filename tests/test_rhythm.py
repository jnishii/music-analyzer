"""リズムの情報(score_analysis/rhythm.py、T44)の検査: 手で数えられる小さな例

拍節の強さ(4/4・3/4・6/8・弱起・分けた小節・拍子の変わり目・連符)、シンコペーション(LHL 型。タイ・小節線・休符・声部)、
IMA(Volk 2008 の表 3 の例と、等間隔の並び)、音価・リズムの型の列、note_table の列"""
import pytest

from music_io import musicxml
from score_analysis import rhythm

DIV = 12   # 四分音符の divisions(16 分音符 3、三連の八分 4)
STEP = {60: ('C', 4), 62: ('D', 4), 64: ('E', 4), 65: ('F', 4), 67: ('G', 4), 48: ('C', 3), 55: ('G', 3)}


def _note(dur, pitch, flags=(), voice=1, staff=1):
    """flags: ts(タイの始まり)、te(タイの終わり)、dot(付点)、t3(三連)"""
    body = '<rest/>' if pitch is None else '<pitch><step>%s</step><octave>%d</octave></pitch>' % STEP[pitch]
    ties = ''.join(f'<tie type="{t}"/>' for t, f in (('stop', 'te'), ('start', 'ts')) if f in flags)
    tied = ''.join(f'<tied type="{t}"/>' for t, f in (('stop', 'te'), ('start', 'ts')) if f in flags)
    extra = '<dot/>' if 'dot' in flags else ''
    tm = '<time-modification><actual-notes>3</actual-notes><normal-notes>2</normal-notes></time-modification>' if 't3' in flags else ''
    return (f'<note>{body}<duration>{dur}</duration>{ties}<voice>{voice}</voice><type>quarter</type>{extra}{tm}'
            f'<staff>{staff}</staff>' + (f'<notations>{tied}</notations>' if tied else '') + '</note>')


def score(path, measures):
    """measures: [dict(time=(拍子) か None, voices=[[(長さ, 音高 or None, flags)], ...], number=小節番号)]"""
    ms = []
    for k, m in enumerate(measures, 1):
        attr = ''
        if k == 1 or m.get('time'):
            b, bt = m.get('time') or (4, 4)
            attr = (f'<attributes>{"<divisions>%d</divisions>" % DIV if k == 1 else ""}'
                    f'<time><beats>{b}</beats><beat-type>{bt}</beat-type></time></attributes>')
        parts = []
        for vi, notes in enumerate(m['voices'], 1):
            if vi > 1:
                parts.append(f'<backup><duration>{sum(n[0] for n in m["voices"][vi - 2])}</duration></backup>')
            parts += [_note(d, p, fl, voice=vi) for d, p, *rest in notes for fl in [rest[0] if rest else ()]]
        ms.append(f'<measure number="{m.get("number", k)}">{attr}{"".join(parts)}</measure>')
    xml = ('<?xml version="1.0"?><score-partwise><part-list><score-part id="P1"><part-name>p</part-name></score-part></part-list>'
           f'<part id="P1">{"".join(ms)}</part></score-partwise>')
    with open(path, 'w') as f:
        f.write(xml)
    return path


def run(tmp_path, measures):
    p = score(str(tmp_path / 's.xml'), measures)
    tpqn, notes, _, ms = musicxml.read(p)
    _, els = musicxml.note_elements(p)
    r = rhythm.analyze(tpqn, notes, ms, {e['note_id']: e for e in els})
    by_q = {}
    for i, n in notes.items():
        by_q.setdefault(n['stime'] / tpqn, []).append(r['notes'][i])
    return r, by_q, notes


Q, E, S = DIV, DIV // 2, DIV // 4   # 四分・八分・16 分


def test_4_4_の重み(tmp_path):
    r, by_q, _ = run(tmp_path, [dict(voices=[[(S, 60)] * 16])])
    w = {q: v[0]['metric_weight'] for q, v in by_q.items()}
    assert (w[0], w[2], w[1], w[3], w[0.5], w[0.25]) == (7, 6, 5, 5, 4, 3)
    assert by_q[0][0]['metric_level'] == 'bar' and by_q[2][0]['metric_level'] == 'group' and by_q[0.25][0]['metric_level'] == 'div2'


def test_3_4_と_6_8(tmp_path):
    _, by_q, _ = run(tmp_path, [dict(time=(3, 4), voices=[[(E, 60)] * 6])])
    assert [by_q[q][0]['metric_weight'] for q in (0, 0.5, 1, 1.5, 2, 2.5)] == [6, 4, 5, 4, 5, 4]
    _, by_q, _ = run(tmp_path, [dict(time=(6, 8), voices=[[(E, 60)] * 6])])
    # 6/8: 小節 > 拍(付点四分)> 八分 > …。1 拍目 6、2 拍目(4 つ目の八分)5、ほかの八分 4
    assert [by_q[q][0]['metric_weight'] for q in (0, 0.5, 1, 1.5, 2, 2.5)] == [6, 4, 4, 5, 4, 4]


def test_弱起と分けた小節と拍子の変わり目(tmp_path):
    # 弱起(4/4 の 1 拍だけ): 拍子どおりの小節の 4 拍目。次の小節の頭は 7
    _, by_q, _ = run(tmp_path, [dict(voices=[[(Q, 60)]]), dict(voices=[[(Q, 60)] * 4])])
    assert by_q[0][0]['metric_weight'] == 5 and by_q[1][0]['metric_weight'] == 7 and by_q[3][0]['metric_weight'] == 6
    # 3 拍 + 1 拍に分けた小節(番号の分かれた小節): 後ろの小節の頭は 4 拍目(5)
    _, by_q, _ = run(tmp_path, [dict(voices=[[(Q, 60)] * 4]), dict(voices=[[(Q, 60)] * 3], number='2'),
                                dict(voices=[[(Q, 60)]], number='2a'), dict(voices=[[(Q, 60)] * 4])])
    assert by_q[4][0]['metric_weight'] == 7 and by_q[7][0]['metric_weight'] == 5 and by_q[8][0]['metric_weight'] == 7
    # 3/4 から 2/4 へ: 2/4 の小節は 小節 > 拍 > 分割 4 段(頭 6、2 拍目 5)
    _, by_q, _ = run(tmp_path, [dict(time=(3, 4), voices=[[(Q, 60)] * 3]), dict(time=(2, 4), voices=[[(Q, 60)] * 2])])
    assert [by_q[q][0]['metric_weight'] for q in (0, 1, 2, 3, 4)] == [6, 5, 5, 6, 5]


def test_連符の位置(tmp_path):
    # 2/4 の三連の八分: 拍の 3 分割は 2 分割と同じ深さ(4)
    _, by_q, _ = run(tmp_path, [dict(time=(2, 4), voices=[[(4, 60, ('t3',))] * 3 + [(Q, 60)]])])
    assert [by_q[q][0]['metric_weight'] for q in (0, 1 / 3, 2 / 3, 1)] == [6, 4, 4, 5]
    assert by_q[1 / 3][0]['tuplet'] == '3:2' and by_q[1][0]['tuplet'] == ''


def test_シンコペーション_短長短(tmp_path):
    # 4/4: 四分 - 二分(2 拍目から 3 拍目を越える)- 四分。強さ = 3 拍目 6 − 2 拍目 5 = 1
    r, by_q, _ = run(tmp_path, [dict(voices=[[(Q, 60), (2 * Q, 62), (Q, 64)]])])
    assert by_q[1][0]['syncopation'] == 1 and by_q[1][0]['sync_to'] == 2 * DIV
    assert by_q[0][0]['syncopation'] == 0 and by_q[3][0]['syncopation'] == 0
    assert r['stats']['n_sync_notes'] == 1 and r['syncopations'][0][:3] == (1, 2, 1)


def test_シンコペーション_タイと小節線(tmp_path):
    # 八分の裏から四分にタイで続く(1 拍目の裏 -> 2 拍目を越える: 5 − 4 = 1)。4 拍目から次の小節の頭へタイ(7 − 5 = 2)
    _, by_q, _ = run(tmp_path, [
        dict(voices=[[(E, 60), (E, 62, ('ts',)), (Q, 62, ('te',)), (E, 64), (E, 65), (Q, 67, ('ts',))]]),
        dict(voices=[[(Q, 67, ('te',)), (Q, 60), (2 * Q, 62)]])])
    assert by_q[0.5][0]['syncopation'] == 1 and by_q[0.5][0]['sync_to'] == DIV
    assert by_q[3][0]['syncopation'] == 2 and by_q[3][0]['sync_to'] == 4 * DIV
    assert 4 not in by_q   # タイで続く音は音符にならない


def test_休符はシンコペーションにしない_声部ごと(tmp_path):
    # 裏拍の八分の後が休符(LHL の休符によるものは数えない)。2 声目が 2 拍目を打っても、1 声目の音は越えている
    _, by_q, _ = run(tmp_path, [dict(voices=[[(E, 60), (E, 62), (E, None), (E, 64), (2 * Q, 65)],
                                             [(Q, 48), (Q, 55), (2 * Q, 48)]])])
    assert by_q[0.5][0]['syncopation'] == 0
    assert by_q[1.5][0]['syncopation'] == 0   # 1 拍目の裏から 2 拍目まで(2 拍目の頭で終わる)
    _, by_q, _ = run(tmp_path, [dict(voices=[[(E, 60), (Q, 62), (E, 64), (2 * Q, 65)], [(Q, 48), (Q, 55), (2 * Q, 48)]])])
    syn = [v for v in by_q[0.5] if v['syncopation']]
    assert len(syn) == 1 and syn[0]['syncopation'] == 1   # 1 声目の 1 拍目の裏の四分が 2 拍目を越える(2 声目が打っていても)


def test_6_8_のシンコペーション(tmp_path):
    # 6/8: 八分 八分 四分(3 つ目の八分から 2 拍目を越える: 5 − 4 = 1) 八分 八分
    _, by_q, _ = run(tmp_path, [dict(time=(6, 8), voices=[[(E, 60), (E, 62), (Q, 64), (E, 65), (E, 67)]])])
    assert by_q[1][0]['syncopation'] == 1 and by_q[1][0]['sync_to'] == 1.5 * DIV


def test_音価とリズムの型(tmp_path):
    # 付点八分 + 16 分 + 四分 + 二分
    _, by_q, _ = run(tmp_path, [dict(voices=[[(E + S, 60, ('dot',)), (S, 62), (Q, 64), (2 * Q, 65)]])])
    a, b, c, d = (by_q[q][0] for q in (0, 0.75, 1, 2))
    assert a['dots'] == 1 and b['dots'] == 0
    assert (a['ioi_beats'], b['ioi_beats'], c['ioi_beats'], d['ioi_beats']) == (0.75, 0.25, 1, None)
    assert a['ioi_ratio'] is None and b['ioi_ratio'] == pytest.approx(1 / 3, rel=1e-3) and c['ioi_ratio'] == 4
    assert b['dur_ratio_prev'] == pytest.approx(1 / 3, rel=1e-3) and c['dur_ratio_prev'] == 4 and d['dur_ratio_prev'] == 2


def test_IMA_Volk_2008_の例():
    """Volk(2008)の図 4・表 1・表 3(シューマン op.124-15 の右手、八分音符の格子)。局所の拍節 15 個と W_{2,2}"""
    on = [0, 3, 4, 5, 7, 9, 10, 11, 13, 15, 16, 17, 18, 19, 21, 22, 23]
    W, SW, n = rhythm.ima(on)
    assert n == 15
    assert [W[o] for o in on] == [17, 108, 44, 113, 136, 112, 53, 116, 140, 129, 60, 120, 32, 152, 112, 44, 112]
    # spectral weight の最初の発音: J・N・O(9 + 4 + 4)と、拡張が 0 を通る A・B・C・D・F(4 + 4 + 16 + 4 + 4)
    assert SW[0] == 49


def test_IMA_等間隔と極大(tmp_path):
    # 等間隔の 6 つ: 局所の拍節は 1 つ(k = 5)だけ(1 つおきの並びは含まれるので極大でない)。重みはどこも 25
    W, SW, n = rhythm.ima([0, 1, 2, 3, 4, 5])
    assert n == 1 and set(W.values()) == {25.0} and list(SW) == [25.0] * 6
    # 楽譜から: 4/4 の四分音符 8 つ。重みが同じなので拍節の重みとの相関は出さない
    r, by_q, _ = run(tmp_path, [dict(voices=[[(Q, 60)] * 4]), dict(voices=[[(Q, 60)] * 4])])
    assert {v[0]['ima_weight'] for v in by_q.values()} == {49.0} and r['stats']['corr_pearson'] is None
    assert {v[0]['ima_norm'] for v in by_q.values()} == {1.0}


def test_note_table_の列(tmp_path):
    p = score(str(tmp_path / 's.xml'), [dict(voices=[[(Q, 60), (2 * Q, 62), (Q, 64)]])])
    cols = rhythm.note_columns(p)
    assert set(next(iter(cols.values()))) == set(rhythm.RHYTHM_COLS)
    from performance_analysis import note_table
    assert note_table.RHYTHM_COLS == rhythm.RHYTHM_COLS and all(c in note_table.COLS for c in rhythm.RHYTHM_COLS)
    rows = [dict(note_id=i) for i in cols]
    note_table.add_rhythm(rows, p)
    assert rows[1]['syncopation'] == 1 and rows[1]['metric_weight'] == 5
