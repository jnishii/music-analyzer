"""録音(WAV)の読み込みと、WAV 以外の録音の変換(ffmpeg)。外部ライブラリは numpy だけ"""
import hashlib
import os
import shutil
import subprocess
import wave

import numpy as np

from music_io import files


def load_wav(path, mono=True):
    """float32 の波形と標本化周波数。16/24/32bit に対応。mono=False なら [標本, チャンネル] の配列"""
    w = wave.open(path)
    sw, nc, sr = w.getsampwidth(), w.getnchannels(), w.getframerate()
    raw = w.readframes(w.getnframes())
    if sw == 2:
        x = np.frombuffer(raw, np.int16).astype(np.float32) / 32768
    elif sw == 3:
        b = np.frombuffer(raw, np.uint8).reshape(-1, 3).astype(np.int32)
        x = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
        x = np.where(x >= 1 << 23, x - (1 << 24), x).astype(np.float32) / 2 ** 23
    else:
        x = np.frombuffer(raw, np.int32).astype(np.float32) / 2 ** 31
    x = x.reshape(-1, nc)
    return (x.mean(1) if mono else x), sr


def resample(x, sr, sr_new):
    """FFT による標本化周波数の変換(採譜モデルの入力用)"""
    if sr == sr_new:
        return x
    n = int(round(len(x) * sr_new / sr))
    X = np.fft.rfft(x)
    m = n // 2 + 1
    Y = np.zeros(m, np.complex64)
    k = min(m, len(X))
    Y[:k] = X[:k]
    return (np.fft.irfft(Y, n) * (n / len(x))).astype(np.float32)


# ---- WAV 以外の録音(ffmpeg で PCM 24bit の WAV にする) ----
AUDIO_EXTS = ('.wav', '.aif', '.aiff', '.flac', '.mp3', '.m4a', '.aac', '.ogg', '.opus')
NEED_FFMPEG = 'この形式には ffmpeg が必要です(brew install ffmpeg)'


class ConvertError(ValueError):
    """録音を WAV にできない(ffmpeg がない、読めない形式など)。画面には文言をそのまま出す"""


def sha1_file(path, chunk=1 << 20):
    """ファイルの SHA-1(16進)。少しずつ読むので、大きなファイルでもメモリに載せきらない"""
    h = hashlib.sha1()
    with open(path, 'rb') as f:
        while True:
            b = f.read(chunk)
            if not b:
                return h.hexdigest()
            h.update(b)


def is_plain_wav(path):
    """PCM 16/24/32bit の WAV か(load_wav がそのまま読める。浮動小数点・圧縮は False)"""
    try:
        with wave.open(path) as w:
            return w.getsampwidth() in (2, 3, 4) and w.getcomptype() == 'NONE'
    except (wave.Error, EOFError, OSError):
        return False


def convert_to_wav(src, dst):
    """ffmpeg で PCM 24bit の WAV にして dst に書く。標本化周波数・チャンネル数は元のまま、音量は変えない。
    dst がすでにあれば files.FileExists(上書きしない)。出力は一時ファイル(<dst>.part)に書いてから置き換える"""
    ext = os.path.splitext(src)[1].lower()
    if ext not in AUDIO_EXTS:
        raise ConvertError(f'対応していない録音の形式です({ext or "拡張子なし"})。対応: ' + ' '.join(AUDIO_EXTS))
    ff = shutil.which('ffmpeg')
    if ff is None:
        raise ConvertError(NEED_FFMPEG)
    with files.writing(dst) as tmp:
        r = subprocess.run([ff, '-nostdin', '-v', 'error', '-n', '-i', src, '-vn', '-c:a', 'pcm_s24le', '-f', 'wav', tmp],
                           capture_output=True, text=True)
        if r.returncode != 0:
            raise ConvertError(f'録音を変換できません: {r.stderr.strip()[-300:]}')
    return dst
