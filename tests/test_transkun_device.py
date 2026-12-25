"""Transkun の mps の動かし方(特徴量と復号は CPU、本体は mps。T65)が CPU と同じ結果になるか"""
import numpy as np
import pytest

torch = pytest.importorskip('torch')
pytest.importorskip('transkun')


@pytest.mark.skipif(not torch.backends.mps.is_available(), reason='mps がない')
def test_mps_と_CPU_の結果が同じ():
    from piano_transcribe import transkun
    sr = 44100
    x = np.zeros((sr * 6, 2), np.float32)
    for k, p in enumerate((48, 60, 64, 67, 72)):   # 倍音のある減衰音を 1 秒おきに
        t = np.arange(sr * 2) / sr
        f = 440 * 2 ** ((p - 69) / 12)
        y = sum(np.sin(2 * np.pi * f * h * t) / h ** 1.5 for h in range(1, 9)) * np.exp(-2.5 * t) * 0.2
        i = int((0.5 + k) * sr)
        n = min(len(y), len(x) - i)
        x[i:i + n] += y[:n, None].astype(np.float32)
    a, pa = transkun.Transcriber('cpu').transcribe(x, sr)
    b, pb = transkun.Transcriber('mps').transcribe(x, sr)
    assert len(a) >= 3 and a.shape == b.shape and pa.shape == pb.shape
    assert np.abs(a[:, :2] - b[:, :2]).max() < 1e-3 and (a[:, 2:] == b[:, 2:]).all()
