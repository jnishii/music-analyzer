"""採譜モデルに一度に送る区間の数(デバイスごと)の検査(T21)。モデルの重みは使わない"""
from piano_transcribe import kong


def test_デバイスごとのまとめる数(monkeypatch):
    monkeypatch.delenv('KONG_BATCH', raising=False)
    assert kong.batch_size('mps') == kong.batch_size('mps:0') == 8
    assert kong.batch_size('cuda:0') == 8
    assert kong.batch_size('cpu') == 1
    monkeypatch.setenv('KONG_BATCH', '3')
    assert kong.batch_size('cpu') == 3
