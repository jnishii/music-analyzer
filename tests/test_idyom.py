"""IDyOM の入出力(music_io/idyom.py)と、楽譜からの流れ(score_analysis/idyom.py)の検査(T48)

IDyOM(SBCL・IDyOM 1.8)がなくても通る。あれば、小さな曲集で取り込みから出力・音符 ID への対応までを確かめる。
"""
import gzip
import os
from fractions import Fraction as F

import pytest

from music_io import files, idyom as mi, musicxml
from score_analysis import idyom as si


# ---- 小さな 4 声の楽譜(BCMCL の形: 声 4 つ・通奏低音・和音をまとめた段)

def _note(step, octave, dur, extra='', alter=0, chord=False, lyric=None):
    a = f'<alter>{alter}</alter>' if alter else ''
    c = '<chord/>' if chord else ''
    ly = f'<lyric number="5"><text>{lyric}</text></lyric>' if lyric else ''
    return f'<note>{c}<pitch><step>{step}</step>{a}<octave>{octave}</octave></pitch><duration>{dur}</duration>{extra}{ly}</note>'


def _part(pid, measures):
    body = ''
    for k, m in enumerate(measures, 1):
        attr = ('<attributes><divisions>2</divisions><key><fifths>0</fifths></key>'
                '<time><beats>4</beats><beat-type>4</beat-type></time></attributes>') if k == 1 else ''
        body += f'<measure number="{k}">{attr}{m}</measure>'
    return f'<part id="{pid}">{body}</part>'


FER = '<notations><fermata/></notations>'
TIE_START = '<tie type="start"/>'
TIE_STOP = '<tie type="stop"/>'
GRACE = '<grace/>'


def chorale_xml():
    # ソプラノ: E5 D5(タイで 2 小節目へ) | (タイの続き) C5(フェルマータ)、前打音つき
    sop = [_note('E', 5, 4) + _note('D', 5, 4, TIE_START),
           _note('D', 5, 4, TIE_STOP) + '<note><grace/><pitch><step>B</step><octave>4</octave></pitch></note>' + _note('C', 5, 4, FER)]
    alt = [_note('G', 4, 4) + _note('G', 4, 4), _note('G', 4, 4) + _note('E', 4, 4)]
    ten = [_note('C', 4, 4) + _note('B', 3, 4), _note('B', 3, 2) + _note('C', 4, 2) + _note('G', 3, 4)]
    bas = [_note('C', 3, 4) + _note('G', 2, 4), _note('G', 2, 4) + _note('C', 3, 4)]
    con = bas
    # 和音をまとめた段: すべてのパートの切り口(0, 2, 4, 5, 6 拍。四分音符 = 2)
    chd = [_note('C', 4, 4, lyric='C') + _note('E', 4, 4, chord=True) + _note('G', 4, 4, chord=True)
           + _note('G', 3, 4, lyric='G') + _note('B', 3, 4, chord=True) + _note('D', 4, 4, chord=True),
           _note('G', 3, 2, lyric='G') + _note('B', 3, 2, chord=True) + _note('D', 4, 2, chord=True)
           + _note('C', 4, 2) + _note('G', 4, 2, chord=True) + _note('D', 4, 2, chord=True)
           + _note('C', 4, 4, lyric='C') + _note('E', 4, 4, chord=True) + _note('G', 4, 4, chord=True)]
    names = ['Voice', 'Voice', 'Voice', 'Voice', 'Continuo', 'Voice']
    ids = ['P1', 'P2', 'P3', 'P4', 'P5', 'Pchd']
    plist = ''.join(f'<score-part id="{i}"><part-name>{n}</part-name></score-part>' for i, n in zip(ids, names))
    parts = ''.join(_part(i, m) for i, m in zip(ids, [sop, alt, ten, bas, con, chd]))
    return f'<?xml version="1.0"?><score-partwise version="3.0"><part-list>{plist}</part-list>{parts}</score-partwise>'


@pytest.fixture
def chorale_path(tmp_path):
    p = tmp_path / 'BWV_1.06_FB_lyric_chordify_algorithm_D.xml'
    p.write_text(chorale_xml(), encoding='utf-8')
    return str(p)


def test_note_elements_and_lyrics(chorale_path):
    tpqn, els = musicxml.note_elements(chorale_path)
    assert tpqn == 2
    # タイで続く音も含む(read では音符にならない)
    assert any(e['note_id'] == 'P1-2-1' and e['tie_stop'] for e in els)
    _, notes, _, _ = musicxml.read(chorale_path)
    assert 'P1-2-1' not in notes and notes['P1-1-2']['dur_ticks'] == 8
    _, lyr = musicxml.read_lyrics(chorale_path)
    assert [v['texts']['5'] for _, v in sorted(lyr.items(), key=lambda x: x[1]['stime'])] == ['C', 'G', 'G', 'C']
    assert [n for _, n in musicxml.part_names(chorale_path)] == ['Voice', 'Voice', 'Voice', 'Voice', 'Continuo', 'Voice']


def test_chorale_streams(chorale_path):
    r = si.chorale(chorale_path, {'D': chorale_path})
    st, info = r['streams'], r['info']
    mel = st['melody'].events
    assert [e.pitch for e in mel] == [76, 74, 72]
    assert [e.onset for e in mel] == [0, 2, 6] and mel[1].dur == 4     # タイはつなぐ
    assert [e.note_ids for e in mel] == [('P1-1-1',), ('P1-1-2',), ('P1-2-3',)]
    assert [e.phrase for e in mel] == [1, 0, -1]                      # 最初は句の頭、フェルマータは句の終わり
    assert info['grace'] == 1 and info['dropped'] == 0                # 前打音を除いて数える
    assert [e.pitch for e in st['bass'].events] == [48, 43, 43, 48]
    assert st['melody'].mode == 0 and info['mode_rule'] == '終わりのバス'
    assert st['melody'].barlength == 4 and st['melody'].pulses == 4
    # 4 声の切り口と、和音をまとめた段の切り口が合う
    assert info['slices'] == 5 and info['slices_same'] and info['slices_all_parts_same']
    assert [e.label for e in st['chord_d'].events] == ['C', 'G', 'G', 'C']
    code = si.chord_codes([st['chord_d']])
    assert code == {'C': 1, 'G': 2} and [e.pitch for e in st['chord_d'].events] == [1, 2, 2, 1]


def test_harmony_slices(chorale_path):
    seq = si.chorale(chorale_path)['streams']['harmony']
    sl = mi.harmony_slices(seq)
    assert [s.onset for s in sl] == [0, 2, 4, 5, 6]
    # 4 拍目(2 小節目の頭): ソプラノの D5 はタイで伸びている(新しくない)
    s = sl[2]
    assert s.pitches == (43, 59, 67, 74)
    assert 'P1-1-2' in s.note_ids and 'P1-1-2' not in s.new_ids
    assert s.dur == 1                                                  # 次の切り口(テノールの C4)まで
    table = mi.harmony_table([seq, seq])
    assert [(c, e) for c, e, _ in table][:2] == [(1, 1), (1, 2)] and table[-1][:2] == (2, 5)


def test_to_lisp_and_tables(chorale_path):
    seq = si.chorale(chorale_path)['streams']['melody']
    text, tb = mi.to_lisp([seq], 'test')
    assert tb == 96 and text.startswith('("test" 96 60')
    assert '(:onset 0) (:dur 48) (:deltast 0) (:bioi 0) (:cpitch 76)' in text          # 2 分音符 = 48
    assert '(:onset 48) (:dur 96) (:deltast 0) (:bioi 48) (:cpitch 74)' in text        # タイでつないだ全音符
    assert '(:barlength 96) (:pulses 4) (:phrase -1) (:voice 1)' in text
    # 3 連符などで 96 に収まらなければ単位を細かくする
    s2 = mi.Sequence('t', [mi.Event(F(0), F(1, 3), 60), mi.Event(F(1, 3), F(1, 3), 62)])
    _, tb2 = mi.to_lisp([s2], 'x')
    assert tb2 == 96 * 4 or (tb2 % 96 == 0 and (F(1, 3) * tb2 / 4).denominator == 1)
    assert [(c, e, ev.pitch) for c, e, ev in mi.melody_table([seq])] == [(1, 1, 76), (1, 2, 74), (1, 3, 72)]


def test_read_output_and_attach(tmp_path, chorale_path):
    seq = si.chorale(chorale_path)['streams']['melody']
    p = tmp_path / 'x.tsv'
    p.write_text('melody.id note.id probability ic entropy\n1 1 0.5 1.0 2.0\n1 2 0.25 2.0 2.5\n1 3 0.125 3.0 NA\n')
    out = mi.read_output(str(p))
    assert out[(1, 2)] == {'probability': 0.25, 'ic': 2.0, 'entropy': 2.5} and out[(1, 3)]['entropy'] is None
    rows = mi.attach(mi.melody_table([seq]), out)
    assert [(r[2].note_ids, r[3]['ic']) for r in rows] == [(('P1-1-1',), 1.0), (('P1-1-2',), 2.0), (('P1-2-3',), 3.0)]
    del out[(1, 3)]
    with pytest.raises(ValueError, match='出来事 3 がない'):
        mi.attach(mi.melody_table([seq]), out)


def test_result_roundtrip_and_overwrite(tmp_path):
    p = str(tmp_path / 'a.melody.tsv')
    rows = [dict(event=1, onset=0.0, dur=1.0, pitch=60, label='', note_ids=('P1-1-1',), new_ids=('P1-1-1',), phrase=1,
                 ic=1.5, entropy=2.0, probability=2 ** -1.5)]
    mi.write_result(p, rows, {'流れ': 'melody'})
    meta, back = mi.read_result(p)
    assert meta['流れ'] == 'melody' and back[0]['note_ids'] == ('P1-1-1',) and back[0]['ic'] == 1.5 and back[0]['phrase'] == 1
    mi.write_result(p, rows, {'流れ': 'melody2'})                      # 自分で書いたものは上書きする
    assert mi.read_result(p)[0]['流れ'] == 'melody2'
    other = tmp_path / 'b.tsv'
    other.write_text('人が書いたファイル\n')
    with pytest.raises(files.FileExists):
        mi.write_result(str(other), rows, {})
    with pytest.raises(ValueError):
        mi.read_result(str(other))


def test_write_resampling(tmp_path):
    p = mi.write_resampling(str(tmp_path / 'data' / 'resampling' / '1-2.resample'), [[0, 2], [1, 3]], 4)
    with gzip.open(p, 'rt') as f:
        text = f.read()
    assert text.startswith('(((TEST (0 2)) (TRAIN (1 3)))')
    with pytest.raises(ValueError):
        mi.write_resampling(str(tmp_path / 'x.resample'), [[0], [0, 1]], 3)


def test_groups_and_folds():
    sop = {
        'BWV_1.06': [60, 62, 64, 65, 67, 65, 64, 62, 60],
        'BWV_2.06': [67, 69, 71, 72, 74, 72, 71, 69, 67],     # 同じ音程の列(移調)
        'BWV_3.06': [60, 60, 67, 67, 69, 69, 67, 65, 65],
        'BWV_4.07a': [60, 64, 67, 72, 71, 69, 67, 60, 59],
        'BWV_4.07b': [72, 71, 70, 69, 68, 67, 66, 65, 64],    # a/b の版は旋律が違っても同じ組
    }
    groups = si.make_groups(sop)
    assert sorted(map(sorted, groups)) == [['BWV_1.06', 'BWV_2.06'], ['BWV_3.06'], ['BWV_4.07a', 'BWV_4.07b']]
    names = sorted(sop)
    folds = si.group_folds(names, groups, k=2)
    assert sorted(i for f in folds for i in f) == list(range(5))
    for g in groups:
        assert len({k for k, f in enumerate(folds) for i in f if names[i] in g}) == 1
    rf = si.random_folds(5, k=2)
    assert sorted(i for f in rf for i in f) == list(range(5))


def test_unavailable_message(tmp_path):
    idy = mi.Idyom(str(tmp_path), env=str(tmp_path / 'none'))
    with pytest.raises(mi.IdyomUnavailable, match='IDYOM_ENV|SBCL'):
        idy.check()


@pytest.mark.skipif(not mi.Idyom.available(), reason='IDyOM(SBCL・IDYOM_ENV)がない')
def test_idyom_end_to_end(tmp_path, chorale_path):
    """取り込み -> 解析(組を決めた分割) -> 出力 -> 音符 ID への対応"""
    r = si.chorale(chorale_path)
    mel = r['streams']['melody']
    seqs = [mi.Sequence(f'c{k}', [mi.Event(e.onset, e.dur, e.pitch + k, e.note_ids, phrase=e.phrase) for e in mel.events],
                        barlength=mel.barlength, pulses=mel.pulses) for k in range(4)]
    text, _ = mi.to_lisp(seqs, 'test')
    lisp = tmp_path / 'm.lisp'
    lisp.write_text(text)
    work = tmp_path / 'work'
    idy = mi.Idyom(str(work), heap_mb=1024)
    idy.init_db()
    res = idy.import_lisp(str(lisp), 1, 'test')
    assert res[0]['events'] == '12'
    mi.write_resampling(str(work / 'data' / 'resampling' / '1-2.resample'), [[0, 1], [2, 3]], 4)
    out = idy.analyse(1, str(work / 'out'), models='both+', k=2)
    assert out['events'] == '12' and os.path.exists(out['path'])
    rows = mi.attach(mi.melody_table(seqs), mi.read_output(out['path']))
    assert len(rows) == 12 and all(v['ic'] > 0 and v['entropy'] > 0 for *_, v in rows)
    # 和声: IDyOM の切り口の数が harmony_slices と同じ
    text, _ = mi.to_lisp([r['streams']['harmony']], 'h')
    lisp.write_text(text)
    idy.import_lisp(str(lisp), 2, 'h')
    out = idy.analyse(2, str(work / 'out'), target='(h-cpitch)', source='(h-cpitch)', models='stm', k=1, texture='harmony')
    assert int(out['events']) == len(mi.harmony_slices(r['streams']['harmony'])) == 5


def test_relative_chord_and_stream():
    assert si.tonic_pc(1, 0) == 7 and si.tonic_pc(-2, 9) == 7           # ト長調・ト短調
    assert si.relative_chord('D7', 7) == '7:7' and si.relative_chord('B-', 7) == '3:'
    assert si.relative_chord('F#o', 7) == '11:o' and si.relative_chord('A/o7', 7) == '2:/o7'
    seq = mi.Sequence('x', [mi.Event(F(0), F(1), 0, label='2-7-11'), mi.Event(F(1), F(1), 0, label='0-4-7')], keysig=1, mode=0)
    rel = si.relative_stream(seq, 'pcset')
    assert [e.label for e in rel.events] == ['0-4-7', '0-5-9']


def test_phrase_marks(chorale_path):
    r = si.chorale(chorale_path, {'D': chorale_path})
    mel = r['streams']['melody']
    # フェルマータは 6 拍目から 8 拍目まで。切り口 0, 2, 4, 5, 6 -> 最初が +1、6 が -1
    assert si.phrase_marks([F(0), F(2), F(4), F(5), F(6)], mel) == [1, 0, 0, 0, -1]
    assert si.phrase_marks([F(0), F(6), F(7), F(8), F(9)], mel) == [1, -1, 0, 1, 0]
    assert [e.phrase for e in r['streams']['chord_d'].events] == [1, 0, 0, -1]
