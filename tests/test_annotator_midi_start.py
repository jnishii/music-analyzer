"""既存の MIDI を出発点にするプロジェクト(T13、annotator/start.py と server.py)の検査

採譜モデルの代わりに偽の Transcriber を差し込む(torch・重みは要らない)。
"""
import hashlib
import os
import time
import wave
from http.server import ThreadingHTTPServer

import numpy as np
import pytest

from music_io import midi
from piano_transcribe import kong
from piano_transcribe.annotator import server, start

from test_annotator_server import Server
from serve_util import serve_in_thread  # noqa: E402

LAG = 0.045  # 合成のずれ(MIDI の時刻 - 録音の時刻)。PEDB の同時記録の MIDI と同じ向き


def model_notes(n=60, seed=0):
    """モデルの音符(録音の時刻)。間隔 70〜300ms、音高はばらばら"""
    rng = np.random.default_rng(seed)
    on = 0.3 + np.cumsum(rng.uniform(0.07, 0.3, n))
    p = rng.integers(40, 90, n)
    return np.stack([on, on + 0.25, p, rng.integers(30, 100, n)], axis=1).astype(float)


class FakeMain:
    """Transkun の代わり"""
    def __init__(self, notes, pedal):
        self.notes, self.pedal = notes, pedal

    def transcribe(self, x, sr, progress=None):
        return self.notes, self.pedal


class FakeTranscriber:
    def __init__(self, notes, pedal):
        self.notes, self.pedal = notes, pedal

    def transcribe(self, x, sr, keep_output=False):
        n = int(len(x) / sr * 100)
        out = {k: np.zeros((n, 88), np.float32) for k in kong.OUTPUT_KEYS}
        return self.notes, self.pedal, out


def write_wav(path, seconds, sr=16000):
    t = np.arange(int(sr * seconds)) / sr
    with wave.open(path, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((0.2 * np.sin(2 * np.pi * 440 * t) * 32767).astype('<i2').tobytes())


@pytest.fixture
def setup(tmp_path, monkeypatch):
    """録音(合成音)、MIDI(モデルの音を LAG だけ遅らせ、1音抜き・1音足したもの)、偽の採譜のサーバー"""
    monkeypatch.setattr(kong, 'events_from_output', lambda out, **kw: (np.zeros((0, 4)), np.zeros((0, 2))))
    mn = model_notes()
    pedal = np.array([[1.0, 2.0], [4.0, 5.5]])
    src = tmp_path / 'src'
    src.mkdir()
    wav = str(src / 'take.wav')
    write_wav(wav, mn[-1, 1] + 1)
    rng = np.random.default_rng(1)
    mid_notes = mn.copy()
    mid_notes[:, :2] += LAG + rng.normal(0, 0.002, (len(mn), 1))  # 少しばらつかせる
    mid_notes = np.vstack([np.delete(mid_notes, 10, axis=0), [[3.333, 3.6, 30, 50]]])
    mid = str(src / 'take.mid')
    midi.write_midi(mid, mid_notes.tolist(), (pedal + LAG).tolist())
    store = server.Store(str(tmp_path / 'projects'))
    store.transcriber, store.main = FakeTranscriber(mn, pedal), FakeMain(mn, pedal)
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), server.make_handler(store, extra_hosts=('127.0.0.1',)))
    serve_in_thread(httpd)
    yield dict(srv=Server(httpd, store.root), store=store, wav=wav, mid=mid, model=mn, pedal=pedal)
    httpd.shutdown()
    httpd.server_close()


def wait_ready(srv, name):
    for _ in range(200):
        st, body = srv.json('GET', f'/api/projects/{name}/status')
        if body['state'] in ('ready', 'error'):
            assert body['state'] == 'ready', body
            return
        time.sleep(0.05)
    raise AssertionError('採譜が終わらない')


def open_project(srv, wav, mid=None):
    st, body = srv.json('POST', '/api/open', dict(path=wav, midi=mid))
    assert st == 200, body
    wait_ready(srv, body['name'])
    return body['name']


def digest(path):
    return hashlib.sha1(open(path, 'rb').read()).hexdigest(), os.path.getmtime(path)


def test_出発点の音符がMIDIと一致し_ずれを推定して補正できる(setup):
    srv, mid = setup['srv'], setup['mid']
    before = digest(mid)
    name = open_project(srv, setup['wav'], mid)
    assert os.path.exists(os.path.join(srv.root, name, 'start.mid'))
    st, d = srv.json('GET', f'/api/projects/{name}')
    assert st == 200
    s = d['start']
    want = midi.read_midi_notes(mid)
    got = np.array([[n['on'], n['off'], n['pitch'], n['vel']] for n in s['notes']])
    assert got.shape == want.shape and np.allclose(got, want)
    assert all(n['id'] == f'i{k}' and n['src'] == 'start' for k, n in enumerate(s['notes']))
    assert np.allclose(s['pedal'], midi.read_midi_pedal(mid))
    assert s['path'] == os.path.abspath(mid) and s['applied_lag'] is None
    # ずれの推定: 合成のずれを数 ms 以内で当てる。対応の取れた音は MIDI の 59/61 音(1音抜き・1音足し)
    est = s['estimate']
    assert abs(est['lag'] - LAG) < 0.003, est
    assert est['n_matched'] == len(want) - 1 and est['matched_at_zero'] < 0.5
    # 候補: MIDI から抜いたモデルの音(m10)だけ
    assert [c['id'] for c in s['candidates']] == ['m10']
    # 補正する -> 音符とペダルが lag だけ早まる
    st, r = srv.json('POST', f'/api/projects/{name}/start_lag', dict(apply=True))
    assert st == 200 and r['applied_lag'] == est['lag']
    st, d = srv.json('GET', f'/api/projects/{name}')
    got2 = np.array([[n['on'], n['off']] for n in d['start']['notes']])
    assert np.allclose(got2, want[:, :2] - est['lag'])
    assert np.allclose(d['start']['pedal'], midi.read_midi_pedal(mid) - est['lag'])
    m = setup['model']
    resid = [np.min(np.abs(m[m[:, 2] == n['pitch'], 0] - n['on'])) for n in d['start']['notes'] if n['pitch'] != 30]
    assert np.median(resid) < 0.003
    assert d['start']['candidates'][0]['id'] == 'm10'
    # 入力の MIDI は変わらない
    assert digest(mid) == before


def test_修正の件数は出発点のMIDIと比べる(setup):
    srv = setup['srv']
    name = open_project(srv, setup['wav'], setup['mid'])
    srv.json('POST', f'/api/projects/{name}/start_lag', dict(apply=True))
    st, d = srv.json('GET', f'/api/projects/{name}')
    s = d['start']
    notes = s['notes'][1:] + [dict(s['candidates'][0], src='cand')]  # 1音消し、候補を1つ受け入れる
    st, r = srv.json('POST', f'/api/projects/{name}/save', dict(notes=notes, candidates=[], deleted=[s['notes'][0]],
                                                                pedal=s['pedal'], base_mtime=None))
    assert st == 200, r
    e = r['edits']
    assert e['base'] == 'start'
    assert (e['deleted'], e['moved'], e['added'], e['accepted_candidates'], e['rejected_candidates']) == (1, 0, 0, 1, 0)
    # 保存した後は補正を変えられない
    st, r = srv.json('POST', f'/api/projects/{name}/start_lag', dict(apply=False))
    assert st == 400


def test_補正しない(setup):
    srv = setup['srv']
    name = open_project(srv, setup['wav'], setup['mid'])
    st, r = srv.json('POST', f'/api/projects/{name}/start_lag', dict(apply=False))
    assert st == 200 and r['applied_lag'] == 0
    st, d = srv.json('GET', f'/api/projects/{name}')
    assert np.allclose([n['on'] for n in d['start']['notes']], midi.read_midi_notes(setup['mid'])[:, 0])


def test_同じ録音と同じMIDIなら開き直し_別のMIDIなら新しいプロジェクト(setup, tmp_path):
    srv = setup['srv']
    a = open_project(srv, setup['wav'], setup['mid'])
    assert open_project(srv, setup['wav'], setup['mid']) == a
    other = str(tmp_path / 'other.mid')
    midi.write_midi(other, setup['model'][:5].tolist())
    b = open_project(srv, setup['wav'], other)
    assert b != a
    st, d = srv.json('GET', f'/api/projects/{b}')
    assert len(d['start']['notes']) == 5


def test_読めないMIDIは400で_プロジェクトを作らない(setup, tmp_path):
    srv = setup['srv']
    bad = tmp_path / 'bad.mid'
    bad.write_bytes(b'not a midi')
    st, body = srv.json('POST', '/api/open', dict(path=setup['wav'], midi=str(bad)))
    assert st == 400 and 'MIDI' in body['error']
    assert os.listdir(srv.root) == []


def test_ずれの推定_負のずれと外れた音():
    m = model_notes(120, seed=3)
    rng = np.random.default_rng(4)
    s = m.copy()
    s[:, 0] += -0.08 + rng.normal(0, 0.003, len(m))
    s = np.vstack([s[::2], rng.uniform(0, 20, (30, 4)) * [1, 1, 0, 0] + [0, 0, 60, 50]])  # 半分抜いて、外れた音を足す
    est = start.estimate_lag(s, m)
    assert abs(est['lag'] + 0.08) < 0.003
    assert est['n_matched'] >= 55
    assert start.estimate_lag(s, np.zeros((0, 4)))['lag'] is None
