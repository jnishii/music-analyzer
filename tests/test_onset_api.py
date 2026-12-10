"""採譜 GUI のサーバーの、発音時刻の確認の API(スペクトログラムと候補時刻)。
採譜モデルを使わず、偽の model.npz と短い合成音の録音で確かめる"""
import json
import os
import threading
import urllib.request
import wave
from http.server import ThreadingHTTPServer

import numpy as np
import pytest

from piano_transcribe.annotator import server

SR = 22050
ONSETS = {60: 0.5, 64: 0.53}  # 音高 -> 発音秒


def _write_wav(path, x, sr):
    with wave.open(path, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype('<i2').tobytes())


def _make_project(root, name='demo', duration=1.5):
    d = os.path.join(root, name)
    os.makedirs(d)
    x = np.random.default_rng(0).normal(0, 1e-3, int(duration * SR))
    t = np.arange(len(x)) / SR
    for p, t0 in ONSETS.items():
        f0 = 440 * 2 ** ((p - 69) / 12)
        on = t >= t0
        for h in range(1, 9):
            x[on] += 0.2 * 0.7 ** (h - 1) * np.sin(2 * np.pi * f0 * h * (t[on] - t0)) * np.exp(-(t[on] - t0) * np.sqrt(h) / 0.6)
    _write_wav(os.path.join(d, 'audio.wav'), x, SR)
    frames = int(duration * 100)
    out = {k: np.zeros((frames, 88), np.float16) for k in ('reg_onset_output', 'reg_offset_output',
                                                             'frame_output', 'velocity_output')}
    for p, t0 in ONSETS.items():
        n = int(round(t0 * 100))
        out['reg_onset_output'][n, p - 21] = 0.9
        out['frame_output'][n:n + 50, p - 21] = 0.8
        out['velocity_output'][n, p - 21] = 0.5
    notes = np.array([[t0, t0 + 0.5, p, 64] for p, t0 in ONSETS.items()])
    np.savez_compressed(os.path.join(d, 'model.npz'), notes=notes, pedal=np.zeros((0, 2)),
                        cand=np.zeros((0, 4)), duration=duration, **out)
    return name


@pytest.fixture
def base(tmp_path):
    """ポート 0 で立てたサーバーの URL"""
    store = server.Store(str(tmp_path))
    _make_project(str(tmp_path))
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), server.make_handler(store))
    th = threading.Thread(target=httpd.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True)
    th.start()
    yield f'http://127.0.0.1:{httpd.server_address[1]}'
    httpd.shutdown()
    httpd.server_close()


def test_spectrogram(base):
    with urllib.request.urlopen(f'{base}/api/projects/demo/spectrogram?start=0.3&end=0.8&hop=0.002') as r:
        body, h = r.read(), r.headers
    frames, bins = int(h['X-Frames']), int(h['X-Bins'])
    assert frames == 251 and len(body) == frames * bins
    assert float(h['X-Start']) == 0.3 and float(h['X-Hop']) == 0.002 and int(h['X-Sample-Rate']) == SR
    assert float(h['X-Fmin']) == pytest.approx(27.5) and float(h['X-Fmax']) <= 8000
    bpo = int(h['X-Bins-Per-Octave'])
    assert float(h['X-Fmin']) * 2 ** ((bins - 1) / bpo) == pytest.approx(float(h['X-Fmax']))
    img = np.frombuffer(body, np.uint8).reshape(bins, frames)
    k = int(round(np.log2(261.63 / 27.5) * bpo))  # C4 の段
    assert img[k, int((0.7 - 0.3) / 0.002)] > img[k, int((0.4 - 0.3) / 0.002)] + 100


def test_onset_candidates(base):
    notes = [dict(id='m0', on=0.51, off=1.0, pitch=60, vel=64), dict(id='m1', on=0.52, off=1.0, pitch=64, vel=64),
             dict(id='m2', on=1.3, off=1.4, pitch=72, vel=64)]
    req = urllib.request.Request(f'{base}/api/projects/demo/onset_candidates', method='POST',
                                 data=json.dumps(dict(notes=notes, ids=['m0', 'm1'])).encode(),
                                 headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req) as r:
        res = json.load(r)
    assert res['methods'] == ['model', 'kong_peak', 'partial_flux', 'broadband_flux'] and set(res['labels']) == set(res['methods'])
    assert set(res['notes']) == {'m0', 'm1'}
    for nid, p in (('m0', 60), ('m1', 64)):
        c = res['notes'][nid]
        assert c['model'] == next(n['on'] for n in notes if n['id'] == nid)
        assert abs(c['kong_peak'] - ONSETS[p]) < 0.011
        assert abs(c['partial_flux'] - ONSETS[p]) < 0.005
        assert c['broadband_flux'] is not None
        assert c['info']['others'] == [64 if p == 60 else 60]  # m2 は時刻が離れているので入らない
        assert c['info']['partial_excluded'] > 0


def test_missing_project(base):
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(f'{base}/api/projects/nothing/spectrogram?start=0&end=1')
    assert e.value.code == 404
