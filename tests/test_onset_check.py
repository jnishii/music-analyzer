"""発音時刻の候補(piano_transcribe/onset_check.py)を、合成した音で確かめる"""
import numpy as np
import pytest

from piano_transcribe import onset_check as oc

TOL = 0.005  # 5ms


def tone(sr, pitch, n0, total, amp=0.3, tau=0.6):
    """倍音つきの減衰音(第1〜8倍音、倍音ごとに振幅を 0.7 倍、高い倍音ほど速く減衰)を、標本 n0 から鳴らした長さ total 秒の信号"""
    x = np.zeros(int(total * sr))
    t = np.arange(len(x) - n0) / sr
    f0 = oc.midi_hz(pitch)
    for h in range(1, 9):
        if f0 * h < sr / 2:
            x[n0:] += amp * 0.7 ** (h - 1) * np.sin(2 * np.pi * f0 * h * t + h) * np.exp(-t * np.sqrt(h) / tau)
    return x


def noise(sr, total, level=1e-3, seed=0):
    return np.random.default_rng(seed).normal(0, level, int(total * sr))


@pytest.mark.parametrize('sr', [44100, 16000])
@pytest.mark.parametrize('pitch', [45, 60, 72, 84, 96])
def test_single_note(sr, pitch):
    n0 = int(0.5 * sr) + 37  # 発音時刻は標本単位で決める
    true = n0 / sr
    x = (tone(sr, pitch, n0, 1.5) + noise(sr, 1.5)).astype(np.float32)
    for guess in (true - 0.04, true + 0.06):  # 今の時刻が前後にずれていても
        c = oc.candidates(x, sr, None, pitch, guess)
        assert c['model'] == guess
        assert c['kong_peak'] is None  # モデルの出力なし
        assert c['partial_flux'] is not None and abs(c['partial_flux'] - true) < TOL, c
        assert c['broadband_flux'] is not None and abs(c['broadband_flux'] - true) < TOL, c
        assert c['info']['partial_excluded'] == 0 and c['info']['partial_bands'] > 0


@pytest.mark.parametrize('sr', [44100, 16000])
def test_chord_not_dragged(sr):
    """C4・E4・G4 を少しずらして鳴らす。各音の partial_flux は自分の発音時刻に来て、ほかの音に引きずられない"""
    onsets = {60: 0.5, 64: 0.53, 67: 0.515}
    x = noise(sr, 1.5)
    for p, t0 in onsets.items():
        x += tone(sr, p, int(round(t0 * sr)), 1.5)
    x = x.astype(np.float32)
    for p, t0 in onsets.items():
        others = [q for q in onsets if q != p]
        for guess in (t0 - 0.03, t0 + 0.03):
            c = oc.candidates(x, sr, None, p, guess, others=others)
            assert c['partial_flux'] is not None and abs(c['partial_flux'] - t0) < TOL, (p, guess, c)
            assert c['info']['partial_excluded'] > 0  # 重なる倍音(C4 の第3倍音と G4 の第2倍音など)を除いた
            assert c['info']['others'] == sorted(others)
        # 全帯域の候補は、和音のどれかの発音の近く
        c = oc.candidates(x, sr, None, p, t0, others=others)
        assert min(abs(c['broadband_flux'] - v) for v in onsets.values()) < TOL


def test_excluded_bands():
    """1オクターブ下の音(C3)が鳴っていると、C4 の第1〜4倍音は C3 の第2・4・6・8倍音と重なるので除く。
    すべての倍音が重なれば(16kHz の録音の C7 と C6。C7 の倍音は第3倍音まで)、帯域がなくなって None"""
    sr = 16000
    x = (tone(sr, 48, int(0.5 * sr), 1.0) + tone(sr, 60, int(0.5 * sr), 1.0)).astype(np.float32)
    c = oc.candidates(x, sr, None, 60, 0.5, others=[48])
    assert c['info']['partial_excluded'] == 4 and c['info']['partial_harmonics'] == [5, 6, 7, 8]
    assert abs(c['partial_flux'] - 0.5) < TOL
    c = oc.candidates(x, sr, None, 96, 0.5, others=[84])
    assert c['partial_flux'] is None and c['info']['partial_bands'] == 0


@pytest.mark.parametrize('sr', [44100, 16000])
def test_noise_only(sr):
    for seed in range(5):
        x = noise(sr, 1.0, level=0.05, seed=seed).astype(np.float32)
        for pitch in (48, 72, 96):
            c = oc.candidates(x, sr, None, pitch, 0.5)
            assert c['partial_flux'] is None and c['broadband_flux'] is None, c


def test_kong_peak():
    out = {'reg_onset_output': np.zeros((200, 88), np.float32)}
    out['reg_onset_output'][51:54, 60 - 21] = [0.3, 0.9, 0.3]  # 0.52 秒に山
    c = oc.candidates(np.zeros(16000 * 2, np.float32), 16000, out, 60, 0.5)
    assert abs(c['kong_peak'] - 0.52) < 1e-6 and c['info']['kong_height'] == pytest.approx(0.9)
    c = oc.candidates(np.zeros(16000 * 2, np.float32), 16000, out, 62, 0.5)
    assert c['kong_peak'] is None  # その音高には山がない


def test_overlapping_pitches():
    notes = [dict(id='a', on=1.0, off=2.0, pitch=60), dict(id='b', on=1.1, off=1.5, pitch=64),
             dict(id='c', on=0.2, off=0.9, pitch=67), dict(id='d', on=0.2, off=0.8, pitch=69),
             dict(id='e', on=1.0, off=1.2, pitch=60)]
    # c は 0.9 まで鳴っていて 1.0 ± 0.15 と重なる。d は 0.8 で止まるので重ならない。同じ音高は除く
    assert oc.overlapping_pitches(notes, notes[0], 0.15) == [64, 67]


@pytest.mark.parametrize('sr', [44100, 16000])
def test_spectrogram(sr):
    n0 = int(0.3 * sr)
    x = (tone(sr, 69, n0, 1.0) + noise(sr, 1.0)).astype(np.float32)
    s = oc.spectrogram(x, sr, 0.1, 0.6, hop=0.002)
    img, f = s['image'], s['freqs']
    assert img.dtype == np.uint8 and img.shape == (len(f), 251)
    assert f[0] == pytest.approx(27.5) and f[-1] <= min(8000, sr / 2)
    assert np.allclose(np.diff(np.log2(f)), 1 / s['bins_per_octave'])
    k = int(np.argmin(np.abs(f - 440)))
    late, early = int((0.4 - 0.1) / 0.002), int((0.2 - 0.1) / 0.002)
    assert img[k, late] > 200 and img[k, early] < img[k, late] - 100  # 発音の後の 440Hz が明るい
    assert img[k, late] > img[int(np.argmin(np.abs(f - 600))), late] + 50
    # hop は 1〜5ms に収める。範囲外は空
    assert oc.spectrogram(x, sr, 0.1, 0.2, hop=0.05)['hop'] == 0.005
    assert oc.spectrogram(x, sr, 2.0, 3.0)['image'].shape[1] == 0
