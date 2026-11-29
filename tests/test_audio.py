"""music_io/audio.py の検査(ffmpeg が要るものは、なければ skip)"""
import shutil
import subprocess
import wave

import numpy as np
import pytest

from music_io import audio, files

needs_ffmpeg = pytest.mark.skipif(shutil.which('ffmpeg') is None, reason='ffmpeg がない')


def write_sine(path, sr=22050, seconds=1.0, amp=0.5, sampwidth=2, channels=1):
    t = np.arange(int(sr * seconds)) / sr
    x = amp * np.sin(2 * np.pi * 440 * t)
    if sampwidth == 2:
        pcm = (x * 32767).astype('<i2')
    else:
        pcm = (x * (2 ** 31 - 1)).astype('<i4')
    pcm = np.repeat(pcm[:, None], channels, 1)
    with wave.open(str(path), 'wb') as w:
        w.setnchannels(channels)
        w.setsampwidth(sampwidth)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())
    return x


@needs_ffmpeg
def test_flac_を戻すと標本化周波数_長さ_振幅が同じ(tmp_path):
    x = write_sine(tmp_path / 'a.wav')
    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-i', str(tmp_path / 'a.wav'), str(tmp_path / 'a.flac')], check=True)
    audio.convert_to_wav(str(tmp_path / 'a.flac'), str(tmp_path / 'b.wav'))
    y, sr = audio.load_wav(str(tmp_path / 'b.wav'))
    assert sr == 22050 and len(y) == len(x)
    assert np.abs(y - x).max() < 1e-3
    with wave.open(str(tmp_path / 'b.wav')) as w:
        assert w.getsampwidth() == 3 and w.getnchannels() == 1


@needs_ffmpeg
def test_ステレオの録音はチャンネル数が元のまま(tmp_path):
    write_sine(tmp_path / 'a.wav', channels=2)
    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-i', str(tmp_path / 'a.wav'), str(tmp_path / 'a.flac')], check=True)
    audio.convert_to_wav(str(tmp_path / 'a.flac'), str(tmp_path / 'b.wav'))
    with wave.open(str(tmp_path / 'b.wav')) as w:
        assert w.getnchannels() == 2


@needs_ffmpeg
def test_変換は上書きしない(tmp_path):
    write_sine(tmp_path / 'a.wav')
    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-i', str(tmp_path / 'a.wav'), str(tmp_path / 'a.flac')], check=True)
    (tmp_path / 'b.wav').write_bytes(b'x')
    with pytest.raises(files.FileExists):
        audio.convert_to_wav(str(tmp_path / 'a.flac'), str(tmp_path / 'b.wav'))
    assert (tmp_path / 'b.wav').read_bytes() == b'x'


@needs_ffmpeg
def test_壊れた録音は変換に失敗し_書き出し先も一時ファイルも残らない(tmp_path):
    (tmp_path / 'bad.flac').write_bytes(b'not audio')
    with pytest.raises(audio.ConvertError):
        audio.convert_to_wav(str(tmp_path / 'bad.flac'), str(tmp_path / 'b.wav'))
    assert not (tmp_path / 'b.wav').exists() and not (tmp_path / 'b.wav.part').exists()


def test_ffmpegがなければ案内を返す(tmp_path, monkeypatch):
    (tmp_path / 'a.flac').write_bytes(b'x')
    monkeypatch.setattr(shutil, 'which', lambda name: None)
    with pytest.raises(audio.ConvertError, match='brew install ffmpeg'):
        audio.convert_to_wav(str(tmp_path / 'a.flac'), str(tmp_path / 'b.wav'))


def test_対応しない拡張子(tmp_path):
    with pytest.raises(audio.ConvertError):
        audio.convert_to_wav(str(tmp_path / 'a.xyz'), str(tmp_path / 'b.wav'))


def test_sha1_は少しずつ読んでも同じ(tmp_path):
    import hashlib
    data = bytes(range(256)) * 1000
    (tmp_path / 'f').write_bytes(data)
    assert audio.sha1_file(str(tmp_path / 'f'), chunk=777) == hashlib.sha1(data).hexdigest()


def test_is_plain_wav(tmp_path):
    write_sine(tmp_path / 'a.wav')
    assert audio.is_plain_wav(str(tmp_path / 'a.wav'))
    (tmp_path / 'b.wav').write_bytes(b'junk')
    assert not audio.is_plain_wav(str(tmp_path / 'b.wav'))
