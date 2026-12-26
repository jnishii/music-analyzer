"""採譜モデルに一度に送る区間の数と、特徴量の STFT の求め方(デバイスごと)の検査(T21・T60)。モデルの重みは使わない。
フレームごとの出力からの音の取り出し(T68)も見る"""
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


def _output(onset):
    """1つの鍵(音高 60)だけに発音の出力 onset を入れた、モデルの出力の形の辞書"""
    out = {k: np.zeros((len(onset), 88), np.float32) for k in kong.OUTPUT_KEYS[:4]}
    out['reg_onset_output'][:, 39] = onset
    out['frame_output'][10:40, 39] = 0.9
    out['velocity_output'][:, 39] = 0.5
    return out


@pytest.mark.parametrize('threshold', [0.3, 0.1])
def test_丸めで頂上が平らになった山から1音だけ取り出す(threshold):
    pytest.importorskip('piano_transcription_inference')
    x = np.zeros(60, np.float32)
    x[8:14] = [0.2, 0.5, 0.80001, 0.80003, 0.5, 0.2]
    full, _ = kong.events_from_output(_output(x), onset_threshold=threshold)
    x16 = x.astype(np.float16).astype(np.float32)
    assert x16[10] == x16[11]   # float16 では隣り合うフレームが同じ値になる
    half, _ = kong.events_from_output(_output(x16), onset_threshold=threshold)
    assert len(full) == len(half) == 1
    assert half[0] == pytest.approx(full[0], abs=2e-3)   # 長さ 0 の方ではなく、離鍵まで続く方が残る


def test_頂上の3フレームが同じ値でも発音時刻が決まる():
    pytest.importorskip('piano_transcription_inference')
    x = np.zeros(60, np.float32)
    x[8:15] = [0.2, 0.5, 0.8, 0.8, 0.8, 0.5, 0.2]
    notes, _ = kong.events_from_output(_output(x))
    assert len(notes) == 1
    assert notes[0, 0] == pytest.approx(0.11, abs=1e-3)   # 山の中央のフレーム
    assert notes[0, 1] > 0.3


def test_近い打ち直しは残す():
    pytest.importorskip('piano_transcription_inference')
    x = np.zeros(60, np.float32)
    x[8:18] = [0.2, 0.5, 0.8, 0.5, 0.2, 0.2, 0.5, 0.8, 0.5, 0.2]
    notes, _ = kong.events_from_output(_output(x))
    assert len(notes) == 2
