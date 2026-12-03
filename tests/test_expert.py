"""専門家の和声の注釈(score_analysis/expert.py)の検査: 小さな DCML 形式の注釈から分析・TSV ができる、
使う順(人が直した TSV > 専門家の注釈 > 自動)、繰り返しの展開と括弧(volta)"""
import os

import pytest

from music_io import files, musicxml
from score_analysis import expert, harmony
from test_harmony import ENDS, PIECE, _xml

COLS = ['mc', 'mn', 'mn_onset', 'volta', 'label', 'globalkey', 'localkey', 'chord', 'numeral', 'form', 'figbass', 'changes',
        'relativeroot', 'cadence', 'phraseend', 'chord_type', 'root', 'bass_note']


def _row(mn, onset, chord, numeral='', form='', figbass='', changes='', rel='', cadence='', phrase='', ct='', root='', bass='',
         localkey='I', volta=''):
    return dict(mc=mn, mn=mn, mn_onset=onset, volta=volta, label=chord, globalkey='C', localkey=localkey, chord=chord,
                numeral=numeral, form=form, figbass=figbass, changes=changes, relativeroot=rel, cadence=cadence,
                phraseend=phrase, chord_type=ct, root=root, bass_note=bass)


# C 長調。root・bass_note は局所の調の主音からの五度の数(DCML の決め方)
ROWS = [
    _row(1, '0', 'I', 'I', ct='M', root=0, bass=0, phrase='{'),
    _row(2, '0', 'IV', 'IV', ct='M', root=-1, bass=-1),
    _row(3, '0', 'V(64)', 'V', changes='64', ct='M', root=1, bass=1),
    _row(3, '1/2', 'V7', 'V', figbass='7', ct='Mm7', root=1, bass=1),
    _row(4, '0', 'I', 'I', ct='M', root=0, bass=0, cadence='PAC', phrase='}'),
    _row(5, '0', '', phrase='{'),   # 句の印だけの行
    _row(5, '0', 'I', 'I', ct='M', root=0, bass=0),
    _row(6, '0', 'vi', 'vi', ct='m', root=3, bass=3),
    _row(7, '0', 'ii%2', 'ii', form='%', figbass='2', ct='%7', root=2, bass=0),
    _row(8, '0', 'V', 'V', ct='M', root=1, bass=1, cadence='HC'),
    _row(9, '0', 'i', 'i', ct='m', root=0, bass=0, localkey='vi'),   # a 短調へ
    _row(10, '0', '#viio7', '#vii', form='o', figbass='7', ct='o7', root=5, bass=5, localkey='vi'),
    _row(11, '0', 'Ger6', 'vii', form='o', figbass='65', rel='V', ct='Ger', root=6, bass=-4, localkey='vi'),
    _row(12, '0', 'V65/V', 'V', figbass='65', rel='V', ct='Mm7', root=2, bass=6, localkey='vi'),
    _row(12, '1/2', '', cadence='IAC'),   # 和音のない行の終止の印
]


def _write_dcml(path, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        f.write('\t'.join(COLS) + '\n')
        for r in rows:
            f.write('\t'.join(str(r[c]) for c in COLS) + '\n')
    return path


@pytest.fixture
def setup(tmp_path):
    """CATALOG の曲名(bet-snt008-2)のフォルダに楽譜を置き、注釈を <tmp>/expert/dcml/... に置く"""
    d = tmp_path / 'bet-snt008-2-h-p1'
    d.mkdir()
    xml = _xml(str(d / 'score.xml'), PIECE, ENDS)
    root = str(tmp_path / 'expert')
    _write_dcml(os.path.join(root, 'dcml', 'beethoven_piano_sonatas', 'harmonies', '08-2.harmonies.tsv'), ROWS)
    return xml, root, str(tmp_path / 'out')


def _bar(h, bar, beat=1):
    return h.at((bar - 1) * 4 + beat - 1)


def test_find_and_convert(setup):
    xml, root, _ = setup
    assert expert.piece_of(xml) == 'bet-snt008-2'
    assert expert.piece_of('/x/y/moz-snt331-1-p_rep.xml') == 'moz-snt331-1'
    assert expert.piece_of('/x/y/bet-snt008-10.xml') is None
    assert expert.find(xml, root)['rel'] == os.path.join('dcml', 'beethoven_piano_sonatas', 'harmonies', '08-2.harmonies.tsv')
    h = expert.harmony_for(xml, root)
    assert h.source == 'expert' and 'CC BY-NC-SA' in h.expert
    got = [(harmony.key_name(*_bar(h, b, bt)['key']), _bar(h, b, bt)['roman'], _bar(h, b, bt)['function'])
           for b, bt in [(1, 1), (2, 1), (3, 1), (3, 3), (7, 1), (9, 1), (10, 1), (11, 1), (12, 1)]]
    assert got == [('C', 'I', 'T'), ('C', 'IV', 'S'), ('C', 'I64', 'D'), ('C', 'V7', 'D'), ('C', 'iiø42', 'S'),
                   ('a', 'i', 'T'), ('a', 'viio7', 'D'), ('a', 'Ger6', 'S'), ('a', 'V65/V', 'D')]
    assert _bar(h, 3)['chord'] == (0, 'M') and _bar(h, 7)['chord'] == (2, 'ø7') and _bar(h, 7)['bass'] == 0
    assert h.cadences() == [(12.0, 'PAC'), (28.0, 'HC'), (46.0, 'IAC')]
    assert _bar(h, 12, 3)['roman'] == 'V65/V'   # 終止の印だけの行は前の和音を写す
    assert h.phrase_starts() == [0.0, 16.0]


def test_tsv_from_expert(setup):
    xml, root, out = setup
    h = expert.harmony_for(xml, root)
    path = harmony.default_path(xml, out)
    harmony.write(h, path)
    text = open(path, encoding='utf-8').read()
    assert '# expert: dcml/beethoven_piano_sonatas/harmonies/08-2.harmonies.tsv' in text
    assert not harmony.is_edited(path)
    tpqn, _, _, measures = musicxml.read(xml)
    back = harmony.read(path, tpqn, measures)
    assert back.source == 'expert' and back.expert == h.expert
    assert [(s['start'] / back.tpqn, s['key'], s['roman'], s['function'], s['cadence']) for s in back.segs] == \
           [(s['start'] / h.tpqn, s['key'], s['roman'], s['function'], s['cadence']) for s in h.segs]
    assert back.phrase_starts() == h.phrase_starts()
    # 自動分析では上書きしない(注釈から作ったファイル)
    with pytest.raises(files.FileExists):
        harmony.write(harmony.analyze(xml), path)
    # 人が直すと edited。元の注釈の印は残る
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text.replace('\tIV\tS\t', '\tii6\tS\t'))
    e = harmony.read(path, tpqn, measures)
    assert e.source == 'edited' and e.expert == h.expert and _bar(e, 2)['roman'] == 'ii6'


def test_priority(setup):
    xml, root, out = setup
    path = harmony.default_path(xml, out)
    # 1. TSV がなく、注釈がなければ自動分析
    assert harmony.load_or_analyze(xml, out_dir=out, expert_dir=str(os.path.dirname(root)) + '/none').source == 'auto'
    # 2. 自動の TSV があっても、注釈があれば注釈
    harmony.write(harmony.analyze(xml), path)
    assert harmony.load_or_analyze(xml, out_dir=out, expert_dir=str(os.path.dirname(root)) + '/none').source == 'file'
    h = harmony.load_or_analyze(xml, out_dir=out, expert_dir=root)
    assert h.source == 'expert' and _bar(h, 7)['roman'] == 'iiø42'
    # 3. 環境変数でも置き場所を指定できる
    os.environ['HARMONY_EXPERT_DIR'] = root
    try:
        assert harmony.load_or_analyze(xml, out_dir=out).source == 'expert'
    finally:
        del os.environ['HARMONY_EXPERT_DIR']
    # 4. 人が直した TSV が最優先
    text = open(path, encoding='utf-8').read().replace('# auto-sha1', '# 直した auto-sha1')
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)
    assert harmony.load_or_analyze(xml, out_dir=out, expert_dir=root).source == 'edited'


def test_unfold_and_volta(tmp_path):
    """楽譜は 6 小節(DCML の 1-3 小節を 2 回。3 小節目は 1 番括弧 / 2 番括弧)。barmap で 4-6 -> 1-3"""
    bars = [(48, [64, 67, 72]), (53, [65, 69, 72]), (43, [62, 65, 71])] * 2
    xml = _xml(str(tmp_path / 'piece.xml'), bars)
    rows = [_row(1, '0', 'I', 'I', ct='M', root=0, bass=0, phrase='{'),
            _row(2, '0', 'IV', 'IV', ct='M', root=-1, bass=-1),
            _row(3, '0', 'V', 'V', ct='M', root=1, bass=1, cadence='HC', volta=1),
            _row(3, '0', 'V7', 'V', figbass='7', ct='Mm7', root=1, bass=1, cadence='PAC', volta=2)]
    dcml = _write_dcml(str(tmp_path / 'x.harmonies.tsv'), rows)
    h = expert.from_file(xml, dcml, lambda b: (b - 1) % 3 + 1)
    assert [_bar(h, b)['roman'] for b in range(1, 7)] == ['I', 'IV', 'V', 'I', 'IV', 'V7']
    assert h.phrase_starts() == [0.0, 12.0]
    assert h.cadences() == [(8.0, 'HC'), (20.0, 'PAC')]
    # 展開していない楽譜(3 小節)では 1 番括弧だけ
    xml3 = _xml(str(tmp_path / 'piece3.xml'), bars[:3])
    h3 = expert.from_file(xml3, dcml)
    assert [_bar(h3, b)['roman'] for b in range(1, 4)] == ['I', 'IV', 'V'] and h3.cadences() == [(8.0, 'HC')]
    # K.331 の対応は 36 小節の楽譜にだけ使う
    assert expert.barmap_for(expert.CATALOG['moz-snt331-1'], [{}] * 36) is expert.k331_unfold
    assert expert.barmap_for(expert.CATALOG['moz-snt331-1'], [{}] * 18) is None
