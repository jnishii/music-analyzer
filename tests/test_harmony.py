"""楽譜分析(score_analysis/harmony.py, phrase.py)の検査: 合成の楽譜で調・ローマ数字・終止・句の境界、
人が直したファイルの優先(句の列のない古いファイルも)、note_table の列"""
import os

import pytest

from music_io import files, musicxml
from performance_analysis import note_table
from score_analysis import harmony, phrase

STEP = {0: ('C', 0), 1: ('C', 1), 2: ('D', 0), 3: ('E', -1), 4: ('E', 0), 5: ('F', 0), 6: ('F', 1), 7: ('G', 0),
        8: ('A', -1), 9: ('A', 0), 10: ('B', -1), 11: ('B', 0)}


def _note(p, chord, staff, dur=8, voice=None, fermata=False):
    """divisions は 2(全音符 8、八分音符 1)"""
    step, alter = STEP[p % 12]
    return (f"<note>{'<chord/>' if chord else ''}<pitch><step>{step}</step>"
            + (f'<alter>{alter}</alter>' if alter else '')
            + f"<octave>{p // 12 - 1}</octave></pitch><duration>{dur}</duration><voice>{voice or staff}</voice>"
            + f"<type>{'whole' if dur == 8 else 'eighth'}</type><staff>{staff}</staff>"
            + ('<notations><fermata/></notations>' if fermata else '') + '</note>')


def _xml(path, bars, ends=None):
    """bars: 小節ごとの (低音, [上段の音...])。全音符の和音だけの 4/4 の楽譜を書く。
    ends(句の終わりの小節)を渡すと、上段の最高音を旋律にする: 句の途中の小節は同じ音の八分音符 8 つ、
    句の終わりの小節は全音符にフェルマータ"""
    ms = []
    for k, (bass, upper) in enumerate(bars, 1):
        attr = ('<attributes><divisions>2</divisions><key><fifths>0</fifths></key>'
                '<time><beats>4</beats><beat-type>4</beat-type></time><staves>2</staves></attributes>') if k == 1 else ''
        if ends is None:
            body = ''.join(_note(p, i > 0, 1) for i, p in enumerate(upper))
        else:
            *inner, top = sorted(upper)
            body = ''.join(_note(p, i > 0, 1) for i, p in enumerate(inner)) + '<backup><duration>8</duration></backup>'
            body += _note(top, False, 1, 8, 3, True) if k in ends else ''.join(_note(top, False, 1, 1, 3) for _ in range(8))
        body += '<backup><duration>8</duration></backup>' + _note(bass, False, 2)
        ms.append(f'<measure number="{k}">{attr}{body}</measure>')
    xml = ('<?xml version="1.0"?><score-partwise><part-list><score-part id="P1"><part-name/></score-part></part-list>'
           '<part id="P1">' + ''.join(ms) + '</part></score-partwise>')
    with open(path, 'w') as f:
        f.write(xml)
    return path


# C: I IV V7 I(PAC) | I vi ii V(HC) | I IV V7 I(PAC)
# G: I V I IV V7 I ii V7 I(PAC)(F# を含む D の和音が多い) / C に戻る: V7 I(PAC)
# 句: 1-4, 5-8, 9-12, 13-21, 22-23(句の終わりの小節は二分音符と休符)。15 小節目の V7 -> I は句の途中
C, F, G, D, A, E, B = 48, 53, 43, 50, 45, 52, 47
PIECE = [
    (C, [64, 67, 72]), (F, [65, 69, 72]), (G, [62, 65, 71]), (C, [64, 67, 72]),
    (C, [64, 67, 72]), (A, [64, 69, 72]), (D, [65, 69, 74]), (G, [62, 67, 71]),
    (C, [64, 67, 72]), (F, [65, 69, 72]), (G, [62, 65, 71]), (C, [64, 67, 72]),
    (G, [59, 62, 67]), (D, [57, 62, 66]), (G, [59, 62, 67]), (C, [60, 64, 67]), (D, [60, 62, 66]),
    (G, [59, 62, 67]), (A, [60, 64, 69]), (D, [60, 62, 66]), (G, [59, 62, 67]),
    (G, [62, 65, 71]), (C, [64, 67, 72]),
]
ENDS = (4, 8, 12, 21, 23)


@pytest.fixture
def xml(tmp_path):
    return _xml(str(tmp_path / 'piece.xml'), PIECE, ENDS)


def _at(h, bar):
    return h.at((bar - 1) * 4)


def test_keys_romans_cadences(xml):
    h = harmony.analyze(xml)
    assert harmony.key_name(*_at(h, 1)['key']) == 'C'
    assert [_at(h, b)['roman'] for b in (1, 2, 3, 4, 6, 7)] == ['I', 'IV', 'V7', 'I', 'vi', 'ii']
    assert [_at(h, b)['function'] for b in (1, 2, 3, 6)] == ['T', 'S', 'D', 'T']
    assert _at(h, 4)['cadence'] == 'PAC'
    assert _at(h, 8)['cadence'] == 'HC'
    assert _at(h, 12)['cadence'] == 'PAC'
    # 13 小節目からト長調、22 小節目からハ長調に戻る
    assert all(harmony.key_name(*_at(h, b)['key']) == 'G' for b in range(14, 22))
    assert [_at(h, b)['roman'] for b in (16, 17, 18, 19)] == ['IV', 'V7', 'I', 'ii']
    assert _at(h, 21)['cadence'] == 'PAC'
    assert harmony.key_name(*_at(h, 23)['key']) == 'C' and _at(h, 23)['cadence'] == 'PAC'
    cads = h.cadences()
    assert (12.0, 'PAC') in cads and all(k in ('PAC', 'IAC', 'HC', 'DC') for _, k in cads)
    # 句の境界を使う決め方(cad_phrase)では、句の途中(15 小節目)の V7 -> I は終止にしない
    tpqn, notes, _, measures = musicxml.read(xml)
    hp = harmony.analyze_score(tpqn, list(notes.values()), measures, dict(harmony.P, cad_phrase=True))
    assert [t / 4 + 1 for t, _ in hp.cadences()] == [4, 8, 12, 21, 23]
    assert hp.phrase_starts() == h.phrase_starts()


def test_phrase_boundaries(xml):
    h = harmony.analyze(xml)
    assert [t / 4 + 1 for t in h.phrase_starts()] == [1, 5, 9, 13, 22]
    # 休符も終止の候補もない(全音符が続く)楽譜は、句の長さの規則だけで 4・8 小節ごとに分ける
    tpqn, notes, _, measures = musicxml.read(xml)
    plain = [dict(n, dur_ticks=4 * tpqn) for n in notes.values()]
    b = phrase.boundaries(tpqn, plain, measures)
    assert b[0] == 0 and all((t2 - t1) / (4 * tpqn) >= 2 for t1, t2 in zip(b, b[1:] + [len(measures) * 4 * tpqn]))


def test_phrase_cues(tmp_path):
    """休符・長い音・フェルマータ・曲の頭の旋律の戻りが句の頭の手がかりになる"""
    notes, t = [], 0
    motif = [(60, 1), (62, 1), (64, 1), (65, 1)]   # 曲の頭の旋律

    def add(p, d, orn=''):
        nonlocal t
        notes.append(dict(stime=t, dur_ticks=d, pitch=p, staff=1, ornament=orn, kind='chord'))
        t += d
    for p, d in motif + [(67, 1), (65, 1), (64, 2)]:
        add(p, d)
    t += 0   # 休みなし、長い音(64 の二分音符)の後に曲の頭の旋律
    for p, d in motif:
        add(p + 2, d)   # 移高しても同じ形
    add(69, 3, 'N..Fer')   # フェルマータ
    t += 1   # 休符
    add(60, 4)
    measures = [dict(number=str(k + 1), start=4 * k, length=4, beats=4, beat_type=4, fifths=0) for k in range(5)]
    c = {x[0]: x[2] for x in phrase.candidates(1, notes, measures)}
    assert c[8]['repeat'] == 1 and c[8]['ioi'] > 0 and c[8]['meter'] == 1
    assert c[16]['fermata'] == 1 and c[16]['rest'] == 1 and c[16]['silence'] == 1
    assert all(v == 0 for k, v in c[4].items() if k != 'meter')
    assert [m[2] for m in phrase.melody(notes, 4)][:3] == [60, 62, 64]


def test_roman_numeral_and_function():
    assert harmony.roman_numeral(2, 'Mm7', 6, 0, False) == ('V65/V', 'D')
    assert harmony.roman_numeral(11, 'o7', 11, 0, True) == ('viio7', 'D')
    assert harmony.roman_numeral(1, 'M', 5, 0, False) == ('bII6', 'S')
    assert harmony.roman_numeral(5, 'm', 5, 0, True) == ('iv', 'S')
    assert harmony.roman_numeral(0, 'M', 7, 0, False) == ('I64', 'T')
    for roman, key, fn in [('ii6', 'C', 'S'), ('V7/V', 'C', 'D'), ('vi', 'C', 'T'), ('VI', 'a', 'T'), ('iv', 'a', 'S'),
                           ('viio7', 'a', 'D'), ('VII', 'a', 'D'), ('bII6', 'a', 'S'), ('N', 'C', '')]:
        assert harmony.function_of(roman, *harmony.parse_key(key)) == fn, roman


def test_edited_file_takes_priority(xml, tmp_path):
    path = harmony.default_path(xml, str(tmp_path / 'out'))
    h = harmony.analyze(xml)
    harmony.write(h, path)
    assert not harmony.is_edited(path)
    tpqn, _, _, measures = musicxml.read(xml)
    same = harmony.read(path, tpqn, measures)
    assert same.source == 'file'
    assert [(s['start'] / same.tpqn, s['key'], s['roman'], s['function'], s['cadence']) for s in same.segs] == \
           [(s['start'] / h.tpqn, s['key'], s['roman'], s['function'], s['cadence']) for s in h.segs]
    assert same.phrase_starts() == h.phrase_starts() == [0, 16, 32, 48, 84]
    # 自動の出力のままなら書き直せる
    harmony.write(h, path)

    # 人が直す: 8 小節目の半終止を消し、3 小節目を V に、関数を空に。7 小節目 3 拍目に行を足す(和音はそのまま、終止だけ)。
    # 句の頭の表(形式 2。T56)から 9 小節目の句の頭を消し、11 小節目の頭の句の頭を足す(和音は分かれない)
    lines = open(path, encoding='utf-8').read().splitlines()
    out, table = [], None
    for line in lines:
        c = line.split('\t')
        if not line.startswith('#') and c[0] == 'bar':
            table = 'phrase' if 'phrase' in c else 'chord'
            out.append(line)
            if table == 'phrase':
                out.append('\t'.join(['11', '1', '', '{']))
            continue
        if table == 'phrase' and c[0] == '9' and c[1] == '1':
            continue
        if table == 'chord':
            assert len(c) == 9
            if c[0] == '3' and c[1] == '1':
                c[4], c[5] = 'V', ''
            if c[0] == '8' and c[1] == '1':
                c[6] = ''
        out.append('\t'.join(c))
    out.append('\t'.join(['7', '3', '', '', '', '', 'HC', '', '']))   # ファイルの終わりに足した行は和音の表に入る
    with open(path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(out) + '\n')
    assert harmony.is_edited(path)

    e = harmony.load_or_analyze(xml, path)
    assert e.source == 'edited'
    assert _at(e, 3)['roman'] == 'V' and _at(e, 3)['function'] == 'D'
    assert _at(e, 8)['cadence'] == ''
    s = e.at(6 * 4 + 2)
    assert s['cadence'] == 'HC' and s['roman'] == 'ii' and harmony.key_name(*s['key']) == 'C'
    assert (26.0, 'HC') in e.cadences() and (28.0, 'HC') not in e.cadences()
    assert e.phrase_starts() == [0, 16, 40, 48, 84] and e.phrase_source == 'edited'
    assert _at(e, 11)['roman'] == 'V7' and len(e.segs) == len(h.segs) + 1   # 句の頭を足しても和音は分かれない
    # 自動分析の既定の場所(out_dir)からも読む
    assert harmony.load_or_analyze(xml, out_dir=str(tmp_path / 'out')).source == 'edited'

    # 人が直したファイルは上書きしない(overwrite=True なら .bak を残して書き直す)
    with pytest.raises(files.FileExists):
        harmony.write(h, path)
    harmony.write(h, path, overwrite=True)
    assert os.path.exists(path + '.bak') and not harmony.is_edited(path)


def test_old_file_without_phrase_column(xml, tmp_path):
    """T31 の形(phrase の列も句の頭の表もない)のファイルも読める。句は自動分析のものを使う"""
    h = harmony.analyze(xml)
    lines = harmony.to_text(h).splitlines()
    body = [line for line in lines if not line.startswith('#')]
    k = next(i for i, line in enumerate(body) if 'key' in line.split('\t'))
    old_body = '\n'.join(body[k:]) + '\n'   # 和音の表だけ
    path = str(tmp_path / 'piece.harmony.tsv')
    with open(path, 'w', encoding='utf-8') as f:
        f.write('# 古い形\n' + f'# auto-sha1: {harmony._sha1(old_body)}\n' + old_body)
    assert not harmony.is_edited(path)
    tpqn, _, _, measures = musicxml.read(xml)
    assert harmony.read(path, tpqn, measures).phrases is None
    old = harmony.load_or_analyze(xml, path)
    assert old.source == 'file' and old.phrase_source == 'auto'
    assert old.phrase_starts() == h.phrase_starts()
    assert old.cadences() == h.cadences()
    # 自動の出力のままの古いファイルは、新しい形で書き直せる
    harmony.write(h, path)
    assert harmony.read(path, tpqn, measures).phrase_starts() == h.phrase_starts()


def test_old_file_with_phrase_column(xml, tmp_path):
    """形式 1(和音の表の phrase の列。T32〜T41)も読める。句の頭のためだけに分けた行(前と同じ和音で終止なし)は前の和音とつなぐ。
    書き直すと形式 2(句の頭の表)になり、句の頭と和音は同じ"""
    h = harmony.analyze(xml)
    tpqn, _, _, measures = musicxml.read(xml)
    ph = set(h.phrases)
    rows = ['\t'.join(harmony.COLUMNS)]
    starts = {s['start'] for s in h.segs}
    for s in h.segs:
        mark = '{' if s['start'] in ph and s['start'] != 32 * h.tpqn else ''
        rows.append('\t'.join([str(s['bar']), f"{s['beat']:g}", '', harmony.key_name(*s['key']), s['roman'], s['function'],
                               s['cadence'], mark, '', '']))
    # 形式 1 では、句の頭が和音の途中にあれば、そこで行を分けていた(位置と { だけの行)。9 小節目の頭の句の頭は 2 拍目に動かす
    for t in sorted(ph - starts - {32 * h.tpqn}) + [33 * h.tpqn]:
        rows.append('\t'.join(['', '', f'{t / h.tpqn:g}', '', '', '', '', '{', '', '']))
    path = str(tmp_path / 'piece.harmony.tsv')
    with open(path, 'w', encoding='utf-8') as f:
        f.write('# 形式 1\n' + '\n'.join(rows) + '\n')
    old = harmony.read(path, tpqn, measures)
    assert old.source == 'edited' and old.phrase_starts() == [0, 16, 33, 48, 84]
    assert len(old.segs) == len(h.segs) and old.at(33)['roman'] == h.at(33)['roman']   # 分けた行は前の和音とつながる
    text = harmony.to_text(old, edited=True)
    assert 'bar\tbeat\tpos\tphrase\n' in text and len([x for x in text.splitlines() if x.endswith('\t{')]) == 5
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)
    new = harmony.read(path, tpqn, measures)
    assert new.phrase_starts() == old.phrase_starts() and len(new.segs) == len(old.segs)
    assert [new.note_columns(q / 2) for q in range(96)] == [old.note_columns(q / 2) for q in range(96)]


def test_bad_rows_are_reported(xml, tmp_path):
    path = str(tmp_path / 'x.harmony.tsv')
    with open(path, 'w', encoding='utf-8') as f:
        f.write('bar\tbeat\tkey\troman\n99\t1\tC\tI\n')
    tpqn, _, _, measures = musicxml.read(xml)
    with pytest.raises(ValueError, match='小節 99'):
        harmony.read(path, tpqn, measures)
    with open(path, 'w', encoding='utf-8') as f:
        f.write('bar\tbeat\tkey\troman\n1\t1\tH\tI\n')
    with pytest.raises(ValueError, match='調'):
        harmony.read(path, tpqn, measures)


def test_note_table_columns(xml):
    assert all(c in note_table.COLS for c in note_table.HARMONY_COLS)
    h = harmony.analyze(xml)
    rows = [dict(beat=0.0), dict(beat=12.0), dict(beat=13.0), dict(beat=10.0)]
    note_table.add_harmony(rows, h)
    assert rows[0]['key'] == 'C' and rows[0]['roman'] == 'I' and rows[0]['function'] == 'T'
    assert rows[1]['cadence'] == 'PAC' and rows[1]['beats_to_cadence'] == 0
    assert rows[3]['cadence'] == '' and rows[3]['beats_to_cadence'] == 2 and rows[3]['next_cadence'] == 'PAC'
    assert rows[2]['next_cadence'] in ('HC', 'PAC', 'IAC') and rows[2]['beats_to_cadence'] > 0
    # 句の列: 句は 1-4, 5-8, 9-12, 13-21, 22-23 小節
    rows = [dict(beat=0.0), dict(beat=18.0), dict(beat=47.0), dict(beat=90.0)]
    note_table.add_harmony(rows, h)
    assert [r['phrase'] for r in rows] == [1, 2, 3, 5]
    assert rows[0]['phrase_pos'] == 0 and rows[0]['beats_from_phrase_start'] == 0 and rows[0]['beats_to_phrase_end'] == 16
    assert rows[1]['phrase_pos'] == 2 / 16 and rows[1]['beats_from_phrase_start'] == 2
    assert rows[2]['beats_to_phrase_end'] == 1
    assert rows[3]['beats_from_phrase_start'] == 6 and rows[3]['beats_to_phrase_end'] == 2 and rows[3]['phrase_pos'] == 0.75


def test_自動分析は楽譜の中身で覚える(tmp_path, xml):
    """場所が違っても中身が同じ楽譜は同じ結果を使い回し、中身を変えれば分析し直す(T60)"""
    a = tmp_path / 'a'
    a.mkdir()
    copy = a / 'copy.xml'
    copy.write_bytes(open(xml, 'rb').read())
    h = harmony.analyze(xml)
    c = harmony.analyze(str(copy))
    assert c is not h and harmony.to_text(c) == harmony.to_text(h)   # 写しを返す(呼ぶ側が書き換えても互いに影響しない)
    c.source, c.expert = 'expert', 'x'
    assert harmony.analyze(xml).source == 'auto' and harmony.analyze(xml).expert is None
    # 中身を変える(最初の 4 小節だけの楽譜)と別の結果
    _xml(str(copy), PIECE[:4])
    h2 = harmony.analyze(str(copy))
    assert h2 is not h
    assert len(h2.segs) < len(h.segs)
