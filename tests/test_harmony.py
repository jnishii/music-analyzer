"""楽譜分析(score_analysis/harmony.py)の検査: 合成の楽譜で調・ローマ数字・終止、人が直したファイルの優先、note_table の列"""
import os

import pytest

from music_io import files, musicxml
from performance_analysis import note_table
from score_analysis import harmony

STEP = {0: ('C', 0), 1: ('C', 1), 2: ('D', 0), 3: ('E', -1), 4: ('E', 0), 5: ('F', 0), 6: ('F', 1), 7: ('G', 0),
        8: ('A', -1), 9: ('A', 0), 10: ('B', -1), 11: ('B', 0)}


def _note(p, chord, staff):
    step, alter = STEP[p % 12]
    return (f"<note>{'<chord/>' if chord else ''}<pitch><step>{step}</step>"
            + (f'<alter>{alter}</alter>' if alter else '')
            + f"<octave>{p // 12 - 1}</octave></pitch><duration>4</duration><voice>{staff}</voice><type>whole</type>"
            + f"<staff>{staff}</staff></note>")


def _xml(path, bars):
    """bars: 小節ごとの (低音, [上段の音...])。全音符の和音だけの 4/4 の楽譜を書く"""
    ms = []
    for k, (bass, upper) in enumerate(bars, 1):
        attr = ('<attributes><divisions>1</divisions><key><fifths>0</fifths></key>'
                '<time><beats>4</beats><beat-type>4</beat-type></time><staves>2</staves></attributes>') if k == 1 else ''
        body = ''.join(_note(p, i > 0, 1) for i, p in enumerate(upper))
        body += '<backup><duration>4</duration></backup>' + _note(bass, False, 2)
        ms.append(f'<measure number="{k}">{attr}{body}</measure>')
    xml = ('<?xml version="1.0"?><score-partwise><part-list><score-part id="P1"><part-name/></score-part></part-list>'
           '<part id="P1">' + ''.join(ms) + '</part></score-partwise>')
    with open(path, 'w') as f:
        f.write(xml)
    return path


# C: I IV V7 I(PAC) | I vi ii V(HC) | I IV V7 I(PAC)
# G: I V I IV V7 I ii V7 I(PAC)(F# を含む D の和音が多い) / C に戻る: V7 I(PAC)
C, F, G, D, A, E, B = 48, 53, 43, 50, 45, 52, 47
PIECE = [
    (C, [64, 67, 72]), (F, [65, 69, 72]), (G, [62, 65, 71]), (C, [64, 67, 72]),
    (C, [64, 67, 72]), (A, [64, 69, 72]), (D, [65, 69, 74]), (G, [62, 67, 71]),
    (C, [64, 67, 72]), (F, [65, 69, 72]), (G, [62, 65, 71]), (C, [64, 67, 72]),
    (G, [59, 62, 67]), (D, [57, 62, 66]), (G, [59, 62, 67]), (C, [60, 64, 67]), (D, [60, 62, 66]),
    (G, [59, 62, 67]), (A, [60, 64, 69]), (D, [60, 62, 66]), (G, [59, 62, 67]),
    (G, [62, 65, 71]), (C, [64, 67, 72]),
]


@pytest.fixture
def xml(tmp_path):
    return _xml(str(tmp_path / 'piece.xml'), PIECE)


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
    # 自動の出力のままなら書き直せる
    harmony.write(h, path)

    # 人が直す: 8 小節目の半終止を消し、3 小節目を V に、関数を空に。7 小節目 3 拍目に行を足す(和音はそのまま、終止だけ)
    lines = open(path, encoding='utf-8').read().splitlines()
    out = []
    for line in lines:
        c = line.split('\t')
        if c[0] == '3' and c[1] == '1':
            c[4], c[5] = 'V', ''
        if c[0] == '8' and c[1] == '1':
            c[6] = ''
        out.append('\t'.join(c))
    out.append('\t'.join(['7', '3', '', '', '', '', 'HC', '', '']))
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
    # 自動分析の既定の場所(out_dir)からも読む
    assert harmony.load_or_analyze(xml, out_dir=str(tmp_path / 'out')).source == 'edited'

    # 人が直したファイルは上書きしない(overwrite=True なら .bak を残して書き直す)
    with pytest.raises(files.FileExists):
        harmony.write(h, path)
    harmony.write(h, path, overwrite=True)
    assert os.path.exists(path + '.bak') and not harmony.is_edited(path)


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
