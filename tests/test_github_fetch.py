"""music_io.github_fetch・music_io.bcmcl: 決まった版を初回だけ落としてキャッシュに置く(通信しない検査)"""
import io
import os
import sys
import tarfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))

from music_io import bcmcl, github_fetch as gf  # noqa: E402


def make_tar(path, top, files):
    with tarfile.open(path, 'w:gz') as tf:
        for name, text in files.items():
            data = text.encode()
            info = tarfile.TarInfo(f'{top}/{name}')
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))


def test_fetch_once_and_strip_top(tmp_path):
    make_tar(tmp_path / 'main.tar.gz', 'main-abc', {'a.txt': 'A', 'sub/.keep': ''})
    make_tar(tmp_path / 'sub.tar.gz', 'sub-def', {'b.txt': 'B'})
    calls = []

    def url(repo, sha):
        calls.append(repo)
        return (tmp_path / f'{repo}.tar.gz').as_uri()

    parts = {'.': ('main', 'abc'), 'sub': ('sub', 'def')}
    dest = gf.fetch_pinned(tmp_path / 'cache' / 'x', parts, url=url)
    assert (dest / 'a.txt').read_text() == 'A' and (dest / 'sub' / 'b.txt').read_text() == 'B'
    assert (dest / gf.FETCHED).read_text().split() == ['.=abc', 'sub=def']
    gf.fetch_pinned(dest, parts, url=url)  # 2 回目は落とさない
    assert calls == ['main', 'sub']


def test_unfinished_cache_is_refetched(tmp_path):
    make_tar(tmp_path / 'main.tar.gz', 'main-abc', {'a.txt': 'A'})
    dest = tmp_path / 'x'
    dest.mkdir()
    (dest / 'stale.txt').write_text('途中')  # 印がない = 途中で止まった残り
    gf.fetch_pinned(dest, {'.': ('main', 'abc')}, url=lambda r, s: (tmp_path / 'main.tar.gz').as_uri())
    assert not (dest / 'stale.txt').exists() and (dest / 'a.txt').exists()


def test_bcmcl_dir_order(tmp_path, monkeypatch):
    monkeypatch.setenv('BCMCL_DIR', str(tmp_path / 'env'))
    assert bcmcl.data_dir('arg') == 'arg'
    assert bcmcl.data_dir() == str(tmp_path / 'env')
    monkeypatch.delenv('BCMCL_DIR')
    monkeypatch.setattr(bcmcl, 'LINK', str(tmp_path / 'nolink'))
    monkeypatch.setenv('BCMCL_CACHE', str(tmp_path / 'c'))
    assert bcmcl.data_dir(fetch=False) == str(tmp_path / 'c' / f'BCMCL-{bcmcl.PINNED[1][:7]}')
