"""music_io.files(上書きしない書き込み)の検査"""
import os

import pytest

from music_io import files


def test_free_name_連番(tmp_path):
    p = tmp_path / 'a.mid'
    assert files.free_name(str(p)) == str(p)
    p.write_bytes(b'x')
    assert files.free_name(str(p)) == str(tmp_path / 'a-2.mid')
    (tmp_path / 'a-2.mid').write_bytes(b'x')
    assert files.free_name(str(p)) == str(tmp_path / 'a-3.mid')


def test_既存のファイルは上書きしない(tmp_path):
    p = str(tmp_path / 'a.txt')
    files.write_text(p, '元')
    with pytest.raises(files.FileExists) as ei:
        files.write_text(p, '新')
    assert open(p, encoding='utf-8').read() == '元'
    e = ei.value
    assert e.path == os.path.abspath(p) and e.size == len('元'.encode()) and e.mtime == os.path.getmtime(p)
    assert e.suggestion == str(tmp_path / 'a-2.txt')
    j = e.to_json()
    assert j['exists']['path'] == e.path and j['suggestion'] == e.suggestion and j['error']
    src = tmp_path / 'src.bin'
    src.write_bytes(b'abc')
    with pytest.raises(files.FileExists):
        files.copy_file(str(src), p)
    assert open(p, encoding='utf-8').read() == '元'
    assert not os.path.exists(p + '.part')


def test_overwrite_で置き換わる(tmp_path):
    p = str(tmp_path / 'a.bin')
    files.write_bytes(p, b'1')
    files.write_bytes(p, b'2', overwrite=True)
    assert open(p, 'rb').read() == b'2'
    src = tmp_path / 'src.bin'
    src.write_bytes(b'3')
    files.copy_file(str(src), p, overwrite=True)
    assert open(p, 'rb').read() == b'3'


def test_書き込みの途中の例外で元のファイルが残る(tmp_path):
    p = str(tmp_path / 'a.bin')
    files.write_bytes(p, b'orig')
    with pytest.raises(RuntimeError):
        with files.writing(p, overwrite=True) as tmp:
            with open(tmp, 'wb') as f:
                f.write(b'half')
            raise RuntimeError('途中で失敗')
    assert open(p, 'rb').read() == b'orig'
    assert not os.path.exists(p + '.part')
    # 新しいファイルでも、失敗したら何も残らない
    q = str(tmp_path / 'b.bin')
    with pytest.raises(TypeError):
        files.write_bytes(q, '文字列は書けない')
    assert not os.path.exists(q) and not os.path.exists(q + '.part')


def test_backup(tmp_path):
    p = str(tmp_path / 'project.json')
    assert files.backup(p) is None
    files.write_text(p, '1')
    files.backup(p)
    files.write_text(p, '2', overwrite=True)
    files.backup(p)  # .bak は上書きする
    assert open(p + '.bak', encoding='utf-8').read() == '2'
