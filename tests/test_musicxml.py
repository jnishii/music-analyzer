"""MusicXML の読み込み(圧縮された .mxl を含む)の検査"""
import io
import zipfile

import pytest

from music_io import musicxml

XML = """<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="3.1"><part-list><score-part id="P1"><part-name>P</part-name></score-part></part-list>
<part id="P1"><measure number="1"><attributes><divisions>1</divisions><time><beats>4</beats><beat-type>4</beat-type></time></attributes>
<note><pitch><step>C</step><octave>4</octave></pitch><duration>2</duration></note>
<note><pitch><step>E</step><octave>4</octave></pitch><duration>2</duration></note>
</measure></part></score-partwise>
""".encode('utf-8')

CONTAINER = b"""<?xml version="1.0"?><container><rootfiles>
<rootfile full-path="score/main.xml" media-type="application/vnd.recordare.musicxml+xml"/></rootfiles></container>"""


def _zip(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        for n, d in files.items():
            z.writestr(n, d)
    return buf.getvalue()


def _pitches(path):
    _, notes, _, _ = musicxml.read(str(path))
    return [(n['stime'], n['pitch']) for n in sorted(notes.values(), key=lambda n: n['stime'])]


def test_mxl_with_container(tmp_path):
    p = tmp_path / 'a.mxl'
    p.write_bytes(_zip({'META-INF/container.xml': CONTAINER, 'other.xml': b'<x/>', 'score/main.xml': XML}))
    (tmp_path / 'a.xml').write_bytes(XML)
    assert _pitches(p) == _pitches(tmp_path / 'a.xml')
    assert len(_pitches(p)) == 2


def test_mxl_without_container(tmp_path):
    p = tmp_path / 'b.mxl'
    p.write_bytes(_zip({'readme.txt': b'x', 'song.musicxml': XML}))
    assert len(_pitches(p)) == 2
    assert musicxml.extract_mxl(p.read_bytes()) == XML


def test_mxl_colored(tmp_path):
    p = tmp_path / 'c.mxl'
    p.write_bytes(_zip({'song.xml': XML}))
    assert 'color="#ff0000"' in musicxml.colored(str(p), {'P1-1-1': '#ff0000'})


def test_broken_zip():
    with pytest.raises(ValueError, match='zip が壊れています'):
        musicxml.extract_mxl(b'PK\x03\x04broken')


def test_zip_without_score():
    with pytest.raises(ValueError, match='楽譜'):
        musicxml.extract_mxl(_zip({'readme.txt': b'x'}))


def test_colored_ids(tmp_path):
    p = tmp_path / 'd.xml'
    p.write_bytes(XML)
    s = musicxml.colored(str(p), {}, ids=True)
    assert 'id="n-P1-1-1"' in s and 'id="n-P1-1-2"' in s
    assert 'id="n-' not in musicxml.colored(str(p), {})
