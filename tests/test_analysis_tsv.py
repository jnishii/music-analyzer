"""楽曲分析の TSV の読み書き(music_io/analysis_tsv.py。T38): score_analysis を使わずに読み書きでき、
harmony.py の関数と同じ結果になること。自動推定を走らせずに楽譜ごとの TSV を読む load_existing"""
import os

import pytest

from music_io import analysis_tsv as tsv
from music_io import files, musicxml
from score_analysis import harmony
from test_harmony import ENDS, PIECE, _xml


@pytest.fixture
def xml(tmp_path):
    return _xml(str(tmp_path / 'piece.xml'), PIECE, ENDS)


def test_same_objects_as_harmony():
    """harmony.py は移した先の関数をそのまま使う(これまでの名前で呼べる)"""
    for name in ('Harmony', 'read', 'write', 'to_text', 'from_rows', 'is_edited', 'key_name', 'parse_key', 'function_of',
                 'COLUMNS', 'HEADER', 'DEFAULT_DIR'):
        assert getattr(harmony, name) is getattr(tsv, name)


def test_key_names_and_function():
    assert tsv.key_name(0, False) == 'C' and tsv.key_name(6, True) == 'f#'
    assert tsv.parse_key('Bb') == (10, False) and tsv.parse_key('eb') == (3, True) and tsv.parse_key('H') is None
    assert tsv.function_of('V7', 0, False) == 'D' and tsv.function_of('ii6', 0, False) == 'S'
    assert tsv.function_of('V/V', 0, False) == 'D' and tsv.function_of('N', 0, False) == ''


def test_roundtrip_without_analysis(xml, tmp_path):
    """推定した結果を書き、music_io だけで読み直しても同じ。人が直したファイルは上書きしない"""
    h = harmony.analyze(xml)
    path = tsv.default_path(xml, str(tmp_path / 'out'))
    tsv.write(h, path)
    assert not tsv.is_edited(path) and os.path.basename(path) == 'piece.harmony.tsv'
    tpqn, _, _, measures = musicxml.read(xml)
    r = tsv.read(path, tpqn, measures)
    assert r.source == 'file' and r.phrase_starts() == h.phrase_starts() and r.cadences() == h.cadences()
    edited = tsv.to_text(r, edited=True, notes=['直した'])
    assert '# auto-sha1:' not in edited and '# 直した' in edited
    with open(path, 'w', encoding='utf-8') as f:
        f.write(edited)
    assert tsv.is_edited(path)
    with pytest.raises(files.FileExists):
        tsv.write(h, path)


def test_load_existing(xml, tmp_path):
    """TSV がなければ None(自動推定はしない)。あれば読む。tpqn・measures を渡せば楽譜を読み直さない"""
    out = str(tmp_path / 'out')
    assert tsv.load_existing(xml, out_dir=out) is None
    h = harmony.analyze(xml)
    path = tsv.default_path(xml, out)
    tsv.write(h, path)
    r = tsv.load_existing(xml, out_dir=out)
    assert r.source == 'file' and r.path == path and len(r.segs) == len(h.segs)
    tpqn, _, _, measures = musicxml.read(xml)
    assert tsv.load_existing('なくてよい.xml', path=path, tpqn=tpqn, measures=measures).phrase_starts() == h.phrase_starts()
