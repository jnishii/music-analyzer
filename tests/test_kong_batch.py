"""採譜モデルに一度に送る区間の数と、特徴量の STFT の求め方(デバイスごと)の検査(T21・T60)。モデルの重みは使わない"""
import numpy as np
import pytest

from piano_transcribe import kong


def test_デバイスごとのまとめる数(monkeypatch):
    monkeypatch.delenv('KONG_BATCH', raising=False)
    assert kong.batch_size('mps') == kong.batch_size('mps:0') == kong.BATCH['mps']
    assert kong.batch_size('cuda:0') == 8
    assert kong.batch_size('cpu') == 1
    monkeypatch.setenv('KONG_BATCH', '3')
    assert kong.batch_size('cpu') == 3


def test_デバイスごとのSTFTの求め方(monkeypatch):
    monkeypatch.delenv('KONG_STFT', raising=False)
    assert kong.stft_method('mps') == kong.stft_method('mps:0') == 'torch'
    assert kong.stft_method('cpu') == 'conv'
    assert kong.stft_method('cuda:0') == 'conv'
    monkeypatch.setenv('KONG_STFT', 'torch')
    assert kong.stft_method('cpu') == 'torch'
    monkeypatch.setenv('KONG_STFT', 'fft')
    with pytest.raises(ValueError):
        kong.stft_method('cpu')


def test_torch_stftはtorchlibrosaと同じ値():
    torch = pytest.importorskip('torch')
    stft = pytest.importorskip('torchlibrosa.stft')
    # Kong のモデルと同じ設定(窓 2048・hop 160・hann・中心・reflect)
    spec = stft.Spectrogram(n_fft=2048, hop_length=160, win_length=2048, window='hann', center=True,
                            pad_mode='reflect', freeze_parameters=True)
    x = torch.as_tensor(np.random.default_rng(0).standard_normal((3, 16000)).astype(np.float32) * 0.1)
    with torch.no_grad():
        a = spec(x)
        b = kong._torch_spectrogram(spec)(x)
    assert a.shape == b.shape
    assert float((a - b).abs().max()) < 1e-4 * float(a.abs().max())
